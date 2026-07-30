"""
Offline proxy for the 390-query live regression suite.

Runs the REAL pipeline (prompt handcuffs -> smolagents CodeAgent -> MCP stdio
-> XML parser -> DuckDB) against:
  - a stand-in LLM served by llama-server on --api-base (default localhost:8000)
  - the fixture-backed mock Tally MCP server (scratch/mock_tally_server.py)

The prompt handcuffs below are copied verbatim from scratch/batch_regression_test.py
so failures found here reflect the production prompt.

Usage:
  python scratch/run_regression_proxy.py --n 30            # stratified subset
  python scratch/run_regression_proxy.py --all             # full 390
"""
import os
import sys
import time
import asyncio
import argparse
import logging
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from src import coa_cache

from smolagents import CodeAgent, OpenAIServerModel, tool
from smolagents.tools import Tool
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

logging.basicConfig(level=logging.WARNING)


def build_context(user_input: str, ledgers, router) -> str:
    """Verbatim copy of the prompt handcuffs from scratch/batch_regression_test.py."""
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
    return context


class TallyRecords(list):
    """Compact-repr list: stops smolagents echoing raw Tally arrays into LLM context."""
    def __repr__(self):
        if not self:
            return "[]"
        keys = list(self[0].keys())
        return (f"<TallyRecords: {len(self)} records, columns={keys}. "
                "Pass this variable straight into generate_analytical_report - do NOT print it.>")

    __str__ = __repr__


def make_report_tool():
    """Verbatim copy of the schema-aware generate_analytical_report from batch_regression_test.py."""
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
        if sql_filter:
            sql_filter = re.sub(r'(?i)\bORDER\s+BY\b.*$', '', sql_filter).strip()
            if "'" not in sql_filter:
                sql_filter = re.sub(r'(?i)\s+\b(ASC|DESC)\b', '', sql_filter).strip()
            sql_filter = re.sub(r'\bCAST\(', 'TRY_CAST(', sql_filter)
            sql_filter = re.sub(
                r'(?<!CAST\()\b(BILLCL|BILLOVERDUE|CLOSINGDR|CLOSINGCR|CLOSINGVALUE|CLOSINGQTY)\b',
                r'TRY_CAST(\1 AS FLOAT)',
                sql_filter,
            )
        arrow_table = pa.Table.from_pylist(tally_data)
        duckdb.register('arrow_table', arrow_table)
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
            PREVIEW_ROWS = 50
            preview_rel = duckdb.query(query)
            preview_rows = preview_rel.fetchmany(PREVIEW_ROWS)
            rep += f"\n**Preview (top {len(preview_rows)} of {total_count} records - full data in CSV):**\n" + tabulate(preview_rows, headers=preview_rel.columns, tablefmt='github')
        return rep

    return generate_analytical_report


def extract_code_and_errors(agent):
    """Pulls generated code snippets and step errors out of smolagents memory (version tolerant)."""
    codes, errors = [], []
    try:
        for step in agent.memory.steps:
            code = getattr(step, "code_action", None)
            if not code:
                for tc in (getattr(step, "tool_calls", None) or []):
                    args = getattr(tc, "arguments", None)
                    if isinstance(args, str):
                        code = args
            if code:
                codes.append(str(code))
            err = getattr(step, "error", None)
            if err:
                errors.append(str(err))
    except Exception as e:
        errors.append(f"memory-introspection-failed: {e}")
    return "\n\n# --- next step ---\n\n".join(codes), " | ".join(errors)


def classify(answer: str) -> str:
    a = answer or ""
    if "Execution Error" in a:
        return "EXCEPTION"
    if "Analytical Report" in a or "Trial Balance Report" in a or "Stock Summary Report" in a:
        return "REPORT"
    if "No pending bills found" in a:
        return "EMPTY"
    return "DERAILED"


async def run(args):
    df = pd.read_excel(os.path.join(ROOT, "queries_analyzed.xlsx"))
    high_conf = df[df["Confidence"] == "95%"].copy()

    if not args.all:
        # Stratified sample: proportional per category, fixed seed
        high_conf = (
            high_conf.groupby("Category", group_keys=False)
            .apply(lambda g: g.sample(n=max(1, round(len(g) / len(df[df['Confidence'] == '95%']) * args.n)), random_state=args.seed), include_groups=False)
            if hasattr(pd.core.groupby.GroupBy, "apply") else high_conf.sample(n=args.n, random_state=args.seed)
        )
        # groupby drops the Category column with include_groups=False on new pandas; re-merge
        high_conf = df.loc[high_conf.index]

    print(f"Running {len(high_conf)} queries against {args.api_base}")

    model = OpenAIServerModel(
        model_id="openai/local-model",
        api_base=args.api_base,
        api_key="sk-local",
        flatten_messages_as_text=True,
        temperature=0.0,
    )

    mcp_script = os.path.join(ROOT, "scratch", "mock_tally_server.py")
    server_params = StdioServerParameters(command=sys.executable, args=[mcp_script])

    records = []
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            mcp_tools = await session.list_tools()
            print(f"Mock MCP server exposes {len(mcp_tools.tools)} tools: {[t.name for t in mcp_tools.tools]}")

            current_loop = asyncio.get_running_loop()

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
                        current_loop,
                    )
                    res = fut.result()
                    texts = [c.text for c in res.content if c.type == 'text']
                    if not texts: return []
                    import ast, json
                    parsed = []
                    for chunk in texts:
                        try: parsed.append(ast.literal_eval(chunk))
                        except Exception:
                            try: parsed.append(json.loads(chunk))
                            except Exception: parsed.append(chunk)
                    if len(parsed) == 1 and isinstance(parsed[0], list): return TallyRecords(parsed[0])
                    return TallyRecords(parsed)

            agent_tools = []
            for t_def in mcp_tools.tools:
                w = CustomMCPWrapper(t_def)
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

            agent_tools.append(make_report_tool())

            agent_kwargs = dict(
                tools=agent_tools,
                model=model,
                additional_authorized_imports=["duckdb", "pyarrow", "tabulate", "json", "datetime", "time"],
                max_print_outputs_length=1500,
                max_steps=args.max_steps,
                verbosity_level=0,
            )
            try:
                agent = CodeAgent(**agent_kwargs, executor_kwargs={"timeout_seconds": 120})
            except TypeError:
                agent = CodeAgent(**agent_kwargs)

            router = None
            try:
                from intent_router import IntentRouter
                router = IntentRouter()
                if router.df is None:
                    router = None
            except Exception:
                pass
            print(f"Intent router active: {router is not None}")

            ledgers = coa_cache.get_all_ledgers()

            for i, (idx, row) in enumerate(high_conf.iterrows(), 1):
                user_input = str(row["Query"])
                category = str(row.get("Category", "General"))
                context = build_context(user_input, ledgers, router)

                t0 = time.time()
                status = "SUCCESS"
                error_msg = ""
                try:
                    # Run the agent in a worker thread: the MCP tool wrapper blocks on
                    # run_coroutine_threadsafe(...).result(), which would deadlock the
                    # event loop if agent.run executed on the loop thread itself.
                    res = await asyncio.to_thread(agent.run, user_input + context)
                    actual_output = str(res)
                except Exception as e:
                    status = "FAILED"
                    error_msg = str(e)
                    actual_output = f"Execution Error: {e}"
                seconds = round(time.time() - t0, 1)

                code, step_errors = extract_code_and_errors(agent)
                answer_type = classify(actual_output)
                print(f"[{i}/{len(high_conf)}] {status}/{answer_type} ({seconds}s) :: {user_input[:70]}")

                records.append({
                    "Index": idx,
                    "Query": user_input,
                    "Category": category,
                    "Regression_Status": status,
                    "Answer_Type": answer_type,
                    "Seconds": seconds,
                    "Actual_Output": actual_output[:3000],
                    "Error_Details": error_msg[:1500],
                    "Step_Errors": step_errors[:1500],
                    "Generated_Code": code[:3000],
                })

                if i % 5 == 0:
                    pd.DataFrame(records).to_excel(args.out, index=False)

    out_df = pd.DataFrame(records)
    out_df.to_excel(args.out, index=False)
    print("\n=== SUMMARY ===")
    print(out_df.groupby(["Category", "Answer_Type"]).size().unstack(fill_value=0))
    print(f"\nSaved to {args.out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=30, help="stratified subset size")
    p.add_argument("--all", action="store_true", help="run all 390 queries")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--api-base", default="http://127.0.0.1:8000/v1")
    p.add_argument("--out", default="scratch/regression_proxy_results.xlsx")
    p.add_argument("--max-steps", type=int, default=4)
    args = p.parse_args()
    asyncio.run(run(args))
