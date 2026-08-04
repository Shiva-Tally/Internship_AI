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
                        
                context += "\nCODE STRUCTURE (DO NOT DEVIATE):\n```python"
                context += "\n# 1. Fetch data. Choose ONE:"
                context += "\n# result = get_bills_payable(arguments={})"
                context += "\n# result = get_bills_receivable(arguments={})"
                context += "\n# result = get_ledger_outstandings(arguments={'ledger_name': 'Party Name'})"
                context += "\n# result = get_trial_balance(arguments={})"
                context += "\n# result = get_stock_summary(arguments={})"
                context += "\n# ALL filters (dates, amounts) MUST go in sql_filter below. NEVER in arguments={}!"
                context += "\nresult = CHOOSE_TOOL_HERE"
                context += "\n# 2. Generate Report. Choose ONE:"
                context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"...\", show_table=False, limit=None) # Use if asked for 'total' only"
                context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"...\", show_table=True, limit=None) # Use if asked for 'list/show'"
                context += "\n# Filter Examples (DuckDB syntax ONLY):"
                context += "\n# - Date: \"strptime(BILLDATE, '%d-%b-%y') = strptime('28-Jun-24', '%d-%b-%y')\" (Must use -24 for year, single digit for day < 10)"
                context += "\n# - Range: \"strptime(BILLDATE, '%d-%b-%y') >= strptime('1-Apr-24', '%d-%b-%y') AND strptime(BILLDATE, '%d-%b-%y') <= strptime('30-Apr-24', '%d-%b-%y')\""
                context += "\n# - Amount: \"ABS(TRY_CAST(BILLCL AS FLOAT)) > 5000\""
                context += "\n# - Age: \"TRY_CAST(BILLOVERDUE AS INT) > 30\""
                context += "\nreport = CHOOSE_OPTION_HERE"
                context += "\nfinal_answer(report)"
                context += "\n```"
                context += "\nCRITICAL RULES:"
                context += "\n1. Write Step 1, Step 2, and final_answer() in ONE block. NEVER print(result)."
                context += "\n2. sql_filter is ONLY a WHERE clause. NO ORDER BY/DESC! Use limit=N for 'top N'."
                context += "\n3. SCHEMA: Bills (BILLDATE, BILLREF, BILLPARTY, BILLCL, BILLOVERDUE). Trial Bal (ACCOUNTNAME, CLOSINGDR, CLOSINGCR). Stock (STOCKITEM, CLOSINGQTY, CLOSINGRATE, CLOSINGVALUE)."
                context += "\n4. Use TRY_CAST(col AS FLOAT) for amounts. ALWAYS wrap BILLCL in ABS()."
                context += "\n5. NEVER compare BILLDATE to string. Use strptime(BILLDATE, '%d-%b-%y') = strptime('1-Oct-24', '%d-%b-%y'). Use single =."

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
