import os
import sys
import asyncio
import logging
import pandas as pd

# Reconfigure stdout to UTF-8 to prevent Windows charmap encoding errors (e.g. Rupee symbol)
sys.stdout.reconfigure(encoding='utf-8')

sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), 'src'))
from src import coa_cache
from src import tally_connector
from src.mcp_server import parse_tally_report_to_json

from smolagents import CodeAgent, OpenAIServerModel, tool
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
try:
    from mcp_wrapper import MCPToolWrapper
except ImportError:
    MCPToolWrapper = None

logging.basicConfig(level=logging.WARNING)


class TallyRecords(list):
    """
    A list of Tally record dicts with a compact repr.
    Prevents smolagents from echoing the raw bill array back into the LLM
    context (which overflows the context window on 1000+ bill datasets).
    """
    def __repr__(self):
        if not self:
            return "[]"
        keys = list(self[0].keys())
        return (f"<TallyRecords: {len(self)} records, columns={keys}. "
                "Pass this variable straight into generate_analytical_report - do NOT print it.>")

    __str__ = __repr__


async def run_batch_regression():
    excel_path = "queries_analyzed.xlsx"
    df = pd.read_excel(excel_path)
    high_conf = df[df["Confidence"] == "95%"].copy()
    
    print(f"Loaded {len(high_conf)} queries for live regression testing.")
    
    # 1. Setup Local LLM Connection
    model = OpenAIServerModel(
        model_id="openai/local-model",
        api_base="http://localhost:8000/v1",
        api_key="sk-local",
        flatten_messages_as_text=True
    )
    
    # 2. Connect to FastMCP Server via STDIO
    mcp_script_path = os.path.join(os.getcwd(), "src", "mcp_server.py")
    server_params = StdioServerParameters(command="python", args=[mcp_script_path])
    
    output_records = []
    output_excel_path = "regression_results_95.xlsx"
    
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            mcp_tools = await session.list_tools()
            
            current_loop = asyncio.get_running_loop()
            
            # Custom MCP Tool Wrapper
            class CustomMCPWrapper:
                def __init__(self, t_def):
                    self.name = t_def.name
                    self.description = t_def.description
                    self.inputs = {"arguments": {"type": "object", "description": "JSON arguments"}}
                    self.output_type = "any"
                    
                def forward(self, arguments: dict):
                    import datetime
                    fut = asyncio.run_coroutine_threadsafe(
                        session.call_tool(self.name, arguments=arguments, read_timeout_seconds=datetime.timedelta(seconds=120)),
                        current_loop
                    )
                    res = fut.result()
                    texts = [c.text for c in res.content if c.type == 'text']
                    if not texts: return []
                    import ast, json
                    parsed = []
                    for chunk in texts:
                        try: parsed.append(ast.literal_eval(chunk))
                        except:
                            try: parsed.append(json.loads(chunk))
                            except: parsed.append(chunk)
                    if len(parsed) == 1 and isinstance(parsed[0], list): return TallyRecords(parsed[0])
                    return TallyRecords(parsed)

            # Register tools
            from smolagents.tools import Tool
            agent_tools = []
            for t_def in mcp_tools.tools:
                w = CustomMCPWrapper(t_def)
                # Create smolagents Tool wrapper dynamically
                class DynamTool(Tool):
                    def __init__(self, wrapper):
                        self.name = wrapper.name
                        self.description = wrapper.description
                        self.inputs = wrapper.inputs
                        self.output_type = wrapper.output_type
                        self.wrapper = wrapper
                        super().__init__()
                    def forward(self, arguments: dict):
                        return self.wrapper.forward(arguments)
                agent_tools.append(DynamTool(w))

            @tool
            def generate_analytical_report(tally_data: list, sql_filter: str = "", show_table: bool = True, limit: int = None) -> str:
                """
                Generates an analytical report and optionally shows a table preview.

                Args:
                    tally_data: The list of data dicts from Tally MCP.
                    sql_filter: DuckDB SQL filter string.
                    show_table: Whether to display preview table.
                    limit: Optional max records limit.
                """
                import re
                import duckdb, pyarrow as pa
                from tabulate import tabulate
                if not tally_data: return "No pending bills found."
                # Deterministic sanitizer: small LLMs sometimes emit sorting syntax
                # inside the WHERE filter, or plain CAST that crashes on '' values.
                if sql_filter:
                    sql_filter = re.sub(r'(?i)\bORDER\s+BY\b.*$', '', sql_filter).strip()
                    if "'" not in sql_filter:
                        sql_filter = re.sub(r'(?i)\s+\b(ASC|DESC)\b', '', sql_filter).strip()
                    sql_filter = re.sub(r'\bCAST\(', 'TRY_CAST(', sql_filter)
                    # Auto-wrap bare numeric columns so comparisons like
                    # "CLOSINGVALUE > 0" don't hit VARCHAR binder errors.
                    sql_filter = re.sub(
                        r'(?<!CAST\()\b(BILLCL|BILLOVERDUE|CLOSINGDR|CLOSINGCR|CLOSINGVALUE|CLOSINGQTY)\b',
                        r'TRY_CAST(\1 AS FLOAT)',
                        sql_filter,
                    )
                arrow_table = pa.Table.from_pylist(tally_data)
                duckdb.register('arrow_table', arrow_table)
                # Detect schema from the unified Arrow column set (NOT tally_data[0]:
                # bill records are not guaranteed to share identical keys).
                keys = set(arrow_table.column_names)
                
                if 'BILLCL' in keys:
                    base_query = "SELECT BILLDATE as Date, BILLDUE as 'Due Date', BILLREF as 'Bill Name', BILLCL as Amount, BILLOVERDUE as Age FROM arrow_table"
                    if sql_filter:
                        sql_filter = f"({sql_filter}) OR BILLREF = 'On Account'"
                        base_query += f" WHERE {sql_filter}"
                    query = base_query + " ORDER BY TRY_CAST(BILLOVERDUE AS INT) DESC NULLS LAST"
                    if limit: query += f" LIMIT {limit}"
                    
                    if sql_filter:
                        total_out = duckdb.query(f'SELECT SUM(TRY_CAST(BILLCL AS FLOAT)) FROM arrow_table WHERE {sql_filter}').fetchone()[0] or 0.0
                        total_count = duckdb.query(f'SELECT COUNT(*) FROM arrow_table WHERE {sql_filter}').fetchone()[0]
                    else:
                        total_out = duckdb.query('SELECT SUM(TRY_CAST(BILLCL AS FLOAT)) FROM arrow_table').fetchone()[0] or 0.0
                        total_count = duckdb.query('SELECT COUNT(*) FROM arrow_table').fetchone()[0]
                        
                    rep = f"### Analytical Report (Port 9000)\n**Total Outstanding:** Rs. {total_out:,.2f} (across {total_count} bills)\n"
                    
                elif 'CLOSINGDR' in keys:
                    # Trial Balance Schema (empty strings mean zero -> TRY_CAST)
                    base_query = "SELECT ACCOUNTNAME as Account, CLOSINGDR as 'Debit', CLOSINGCR as 'Credit' FROM arrow_table"
                    if sql_filter:
                        base_query += f" WHERE {sql_filter}"
                    query = base_query + " ORDER BY COALESCE(TRY_CAST(CLOSINGDR AS FLOAT), TRY_CAST(CLOSINGCR AS FLOAT)) DESC NULLS LAST"
                    if limit: query += f" LIMIT {limit}"
                    
                    where = f" WHERE {sql_filter}" if sql_filter else ""
                    total_dr = duckdb.query(f'SELECT SUM(TRY_CAST(CLOSINGDR AS FLOAT)) FROM arrow_table{where}').fetchone()[0] or 0.0
                    total_cr = duckdb.query(f'SELECT SUM(TRY_CAST(CLOSINGCR AS FLOAT)) FROM arrow_table{where}').fetchone()[0] or 0.0
                    total_count = duckdb.query(f'SELECT COUNT(*) FROM arrow_table{where}').fetchone()[0]
                        
                    rep = f"### Trial Balance Report (Port 9000)\n**Total Debit:** Rs. {total_dr:,.2f} | **Total Credit:** Rs. {total_cr:,.2f} (across {total_count} accounts)\n"
                    
                elif 'CLOSINGVALUE' in keys:
                    # Stock Summary Schema (empty strings mean zero -> TRY_CAST)
                    base_query = "SELECT STOCKITEM as Item, CLOSINGQTY as Qty, CLOSINGUNIT as Unit, CLOSINGRATE as Rate, CLOSINGVALUE as Value FROM arrow_table"
                    if sql_filter:
                        base_query += f" WHERE {sql_filter}"
                    query = base_query + " ORDER BY ABS(TRY_CAST(CLOSINGVALUE AS FLOAT)) DESC NULLS LAST"
                    if limit: query += f" LIMIT {limit}"
                    
                    if sql_filter:
                        total_out = duckdb.query(f'SELECT SUM(TRY_CAST(CLOSINGVALUE AS FLOAT)) FROM arrow_table WHERE {sql_filter}').fetchone()[0] or 0.0
                        total_count = duckdb.query(f'SELECT COUNT(*) FROM arrow_table WHERE {sql_filter}').fetchone()[0]
                    else:
                        total_out = duckdb.query('SELECT SUM(TRY_CAST(CLOSINGVALUE AS FLOAT)) FROM arrow_table').fetchone()[0] or 0.0
                        total_count = duckdb.query('SELECT COUNT(*) FROM arrow_table').fetchone()[0]
                        
                    rep = f"### Stock Summary Report (Port 9000)\n**Total Stock Value:** Rs. {total_out:,.2f} (across {total_count} items)\n"
                
                else:
                    # Unknown schema fallback: never crash with an undefined query
                    base_query = "SELECT * FROM arrow_table"
                    if sql_filter:
                        base_query += f" WHERE {sql_filter}"
                    query = base_query
                    if limit: query += f" LIMIT {limit}"
                    total_count = duckdb.query(f"SELECT COUNT(*) FROM ({base_query})").fetchone()[0]
                    rep = f"### Data Report (Port 9000)\n**Total Records:** {total_count}\n"
                
                final_rel = duckdb.query(query)
                final_rel.to_csv("analytical_report.csv")
                
                if show_table:
                    # Cap the preview: a full 1000+ row table would flood the LLM
                    # context if the report string re-enters a reasoning step.
                    PREVIEW_ROWS = 50
                    preview_rel = duckdb.query(query)
                    preview_rows = preview_rel.fetchmany(PREVIEW_ROWS)
                    rep += f"\n**Preview (top {len(preview_rows)} of {total_count} records - full data in CSV):**\n" + tabulate(preview_rows, headers=preview_rel.columns, tablefmt='github')
                return rep

            agent_tools.append(generate_analytical_report)
            
            agent = CodeAgent(
                tools=agent_tools,
                model=model,
                additional_authorized_imports=["duckdb", "pyarrow", "tabulate", "json", "datetime", "time"],
                max_print_outputs_length=1500,
                executor_kwargs={"timeout_seconds": 120}
            )

            # Intent router
            router = None
            try:
                from intent_router import IntentRouter
                router = IntentRouter()
            except: pass
            
            # Resume capability: load already completed SUCCESSFUL queries if Excel exists
            output_records = []
            completed_queries = set()
            if os.path.exists(output_excel_path):
                try:
                    prev_df = pd.read_excel(output_excel_path)
                    # Keep successful queries
                    success_df = prev_df[prev_df["Regression_Status"] == "SUCCESS"]
                    output_records = success_df.to_dict('records')
                    completed_queries = set(success_df["Query"].astype(str).tolist())
                    print(f"Resuming from checkpoint! {len(completed_queries)} SUCCESSFUL queries cached.")
                except Exception as e:
                    print(f"Could not load checkpoint: {e}")

            # Iterate through all 95% queries
            total_q = len(high_conf)
            print(f"Beginning execution of {total_q} queries...\n")
            
            for idx, row in high_conf.iterrows():
                user_input = str(row["Query"])
                category = str(row.get("Category", "General"))
                
                if user_input in completed_queries:
                    continue
                    
                print(f"[{len(output_records)+1}/{total_q}] Testing Query: '{user_input}'...")
                
                # Context prompt construction
                ledgers = coa_cache.get_all_ledgers()
                matched = [l for l in ledgers if l.lower() in user_input.lower()]
                context = f"\n[RAG Note: The exact Ledger Names exist in the database: {', '.join(matched)}. ALWAYS use these exact names when calling tools.]" if matched else ""
                context += "\n[DATASET Note: The TallyPrime dataset spans from 1st April 2024 to 1st Jan 2026. If the user mentions a date without a year (like '28th June'), you MUST append '-24' to the string! (e.g. '28-Jun-24', NEVER '28-Jun')]"
                if router:
                    m_cat = router.get_closest_category(user_input)
                    if m_cat:
                        context += f"\n[ROUTING Note: The user's query maps closely to Tally Report Category: '{m_cat['category']}']"
                        
                context += "\nCRITICAL RULE: Our LLM is small, so you MUST use this exact code structure to process data (do not deviate):"
                context += "\n```python"
                context += "\n# 1. Fetch data. YOU MUST CHOOSE EXACTLY ONE OF THESE 5 OPTIONS AND COPY IT EXACTLY:"
                context += "\n# Option A (For general payable bills):"
                context += "\n# result = get_bills_payable(arguments={})"
                context += "\n# Option B (For general receivable/sales bills):"
                context += "\n# result = get_bills_receivable(arguments={})"
                context += "\n# Option C (For a specific Person/Company):"
                context += "\n# result = get_ledger_outstandings(arguments={'ledger_name': 'Company Name'})"
                context += "\n# Option D (For Trial Balance / Account balances):"
                context += "\n# result = get_trial_balance(arguments={})"
                context += "\n# Option E (For Stock Summary / Inventory):"
                context += "\n# result = get_stock_summary(arguments={})"
                context += "\n# FATAL WARNING: Do NOT put filters, amount, or dates inside arguments. ALWAYS use Option A, B, C, D, or E exactly as written."
                context += "\nresult = CHOOSE_YOUR_TOOL_HERE"
                context += "\n# 2. Generate Report. YOU MUST CHOOSE EXACTLY ONE OF THESE 2 OPTIONS AND COPY IT EXACTLY:"
                context += "\n# Option X (If user asks 'What is', 'What are', or 'total' -> they only want the final number):"
                context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"YOUR_SQL_FILTER_HERE\", show_table=False, limit=None)"
                context += "\n# Option Y (If user asks 'Show me', 'List', 'Which' -> they want the full table of bills):"
                context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"YOUR_SQL_FILTER_HERE\", show_table=True, limit=None)"
                context += "\n# You MUST put ALL your date and amount filters inside the DuckDB YOUR_SQL_FILTER_HERE string! Use BILLCL for amount (e.g. ABS(CAST(BILLCL AS FLOAT)) > 5000)!"
                context += "\n# CRITICAL: If you put filters in arguments={}, they will be IGNORED! You MUST put them in sql_filter!"
                context += "\n# - If the user asks for exactly one date (e.g. 'on 28th June'): sql_filter=\"strptime(BILLDATE, '%d-%b-%y') = strptime('28-Jun-24', '%d-%b-%y')\""
                context += "\n# - If the user asks for 'as of', 'till', or 'before': sql_filter=\"strptime(BILLDATE, '%d-%b-%y') <= strptime('1-Jun-24', '%d-%b-%y')\""
                context += "\n# - If the user asks for 'between' dates: sql_filter=\"strptime(BILLDATE, '%d-%b-%y') >= strptime('1-Apr-24', '%d-%b-%y') AND strptime(BILLDATE, '%d-%b-%y') <= strptime('30-Apr-24', '%d-%b-%y')\""
                context += "\n# - If the user asks for an amount (e.g. less than 5000): sql_filter=\"ABS(CAST(BILLCL AS FLOAT)) < 5000\""
                context += "\n# - If the user asks about overdue days/age (e.g. overdue beyond 30 days): sql_filter=\"TRY_CAST(BILLOVERDUE AS INT) > 30\". BILLOVERDUE is ALREADY the number of days overdue - NEVER compute date differences yourself!"
                context += "\n# CRITICAL: DO NOT call strptime() in Python! It is a DuckDB function that goes inside the sql_filter=\"\" string!"
                context += "\n# Return the report IMMEDIATELY using final_answer()."
                context += "\n# If the user asks for 'top 2' or a specific number of bills, replace limit=None with limit=N (e.g., limit=2)."
                context += "\nreport = CHOOSE_YOUR_OPTION_X_OR_Y_HERE"
                context += "\nfinal_answer(report)"
                context += "\n```"
                # Keep these trailing rules IDENTICAL to src/agent.py so the suite
                # tests the exact production prompt.
                context += "\nEnsure you pass the correct arguments. Never inject JSON directly into SQL."
                context += "\nCRITICAL: Write Step 1, Step 2, AND final_answer(report) together in ONE single code block. NEVER stop after Step 1. NEVER print(result) - the raw data is huge and printing it will crash the system."
                context += "\nSORTING RULE: sql_filter is ONLY a WHERE condition. NEVER put ORDER BY, ASC, or DESC inside sql_filter! Results are ALREADY sorted (bills by overdue age, stock by value). For 'top N' or 'highest/oldest N', just set limit=N."
                context += "\nSCHEMA HINT (Options A/B/C - bills): Keys are: BILLDATE, BILLREF, BILLPARTY, BILLCL, BILLDUE, BILLOVERDUE. NEVER use CLOSINGDR, CLOSINGCR, or CLOSINGVALUE with Options A/B/C."
                context += "\nSCHEMA HINT (Option D - trial balance): Keys are ONLY: ACCOUNTNAME, CLOSINGDR, CLOSINGCR (empty string = zero). Amount filter example: sql_filter=\"TRY_CAST(CLOSINGDR AS FLOAT) > 10000\". NEVER use BILLDATE, BILLCL, or strptime() with Option D!"
                context += "\nSCHEMA HINT (Option E - stock): Keys are ONLY: STOCKITEM, CLOSINGQTY, CLOSINGUNIT, CLOSINGRATE, CLOSINGVALUE. Value filter example: sql_filter=\"TRY_CAST(CLOSINGVALUE AS FLOAT) > 5000\". Quantity filter example: sql_filter=\"TRY_CAST(CLOSINGQTY AS FLOAT) < 100\". NEVER use BILLDATE, BILLCL, or strptime() with Option E!"
                context += "\nDATE FORMAT RULE: For days 1-9, you MUST use exactly ONE digit. Example for 1st April: '1-Apr-24'. Example for 1st Oct: '1-Oct-24'."
                context += "\nCRITICAL SQL RULE: Tally amounts (BILLCL) can be NEGATIVE. You MUST ALWAYS wrap CAST(BILLCL AS FLOAT) in ABS() when comparing amounts! (e.g. ABS(CAST(BILLCL AS FLOAT)) > X)."
                context += "\nCRITICAL SQL RULE 2: NEVER compare BILLDATE directly to a string! ALWAYS use strptime(BILLDATE, '%d-%b-%y') for the left side of the comparison! Example: strptime(BILLDATE, '%d-%b-%y') = strptime('1-Oct-24', '%d-%b-%y'). Use exactly ONE equals sign (=), NEVER ==. Do NOT start the string with 'AND' unless joining multiple conditions!"
                context += "\nOUTPUT FORMAT RULE: The generate_analytical_report tool already formats the output perfectly. DO NOT try to parse the CSV or rewrite the table yourself. Just pass the output into final_answer()."

                status = "SUCCESS"
                actual_output = ""
                error_msg = ""
                
                try:
                    # Run the agent in a worker thread: the MCP tool wrapper blocks on
                    # run_coroutine_threadsafe(...).result(), which deadlocks the event
                    # loop if agent.run executes on the loop thread itself.
                    res = await asyncio.to_thread(agent.run, user_input + context)
                    actual_output = str(res)
                except Exception as e:
                    status = "FAILED"
                    error_msg = str(e)
                    actual_output = f"Execution Error: {e}"
                    
                output_records.append({
                    "Index": idx,
                    "Query": user_input,
                    "Category": category,
                    "Regression_Status": status,
                    "Actual_Output": actual_output,
                    "Error_Details": error_msg
                })
                
                # Save progress every 10 queries
                if len(output_records) % 10 == 0:
                    pd.DataFrame(output_records).to_excel(output_excel_path, index=False)
                    print(f" Saved progress: {len(output_records)} / {total_q} queries completed.")

    # Save final results
    res_df = pd.DataFrame(output_records)
    res_df.to_excel(output_excel_path, index=False)
    print(f"\nLive Regression Testing Completed! Saved to '{output_excel_path}'.")

if __name__ == "__main__":
    asyncio.run(run_batch_regression())
