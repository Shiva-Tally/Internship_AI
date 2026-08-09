"""
Canonical orchestration components for the Tally Offline Edge agent.

This is the SINGLE SOURCE OF TRUTH for:
  - TallyRecords          (compact-repr list preventing LLM context overflow)
  - MCPToolWrapper        (MCP tool -> smolagents Tool bridge)
  - build_context()       (the prompt "Handcuffs")
  - make_report_tool()    (the DuckDB/PyArrow generate_analytical_report tool)
  - TallyAgentBackend     (thread-safe backend used by the terminal chat,
                           the Streamlit UI, and the regression suites)

Do NOT copy these into other files - import them. Copy drift between agent.py
and the regression scripts has caused real bugs before.
"""
import os
import sys
import asyncio
import logging
import threading
from typing import List, Dict, Optional

from smolagents import CodeAgent, OpenAIServerModel, tool
from smolagents.tools import Tool
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(ROOT)

from src import coa_cache

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "http://localhost:8000/v1"
DEFAULT_MCP_SCRIPT = os.path.join(ROOT, "src", "mcp_server.py")
MOCK_MCP_SCRIPT = os.path.join(ROOT, "scratch", "mock_tally_server.py")


class TallyRecords(list):
    """
    A list of Tally record dicts with a compact repr.

    smolagents echoes the value of a code step's last statement back into the
    LLM context ("Last output from code snippet"). If the raw bill array leaks
    there, a 1000+ bill dataset adds ~10k tokens and blows the context window.
    Overriding repr keeps the echo tiny while the object still behaves as a
    normal list for PyArrow/DuckDB.
    """
    def __repr__(self):
        if not self:
            return "[]"
        keys = list(self[0].keys())
        return (f"<TallyRecords: {len(self)} records, columns={keys}. "
                "Pass this variable straight into generate_analytical_report - do NOT print it.>")

    __str__ = __repr__


class MCPToolWrapper(Tool):
    """Dynamically wraps an MCP tool into a smolagents compatible Python Tool."""
    def __init__(self, mcp_tool_def, session, loop):
        self.name = mcp_tool_def.name
        self.description = mcp_tool_def.description
        self.session = session
        self._mcp_loop = loop

        self.inputs = {"arguments": {"type": "object", "description": "JSON arguments for the tool execution"}}
        self.output_type = "any"
        super().__init__()

    def forward(self, arguments: dict):
        # Dispatch the async MCP call thread-safely back to the MCP event loop.
        # NOTE: this MUST be called from a different thread than the loop's own,
        # otherwise fut.result() deadlocks the loop.
        import datetime
        future = asyncio.run_coroutine_threadsafe(
            self.session.call_tool(
                self.name,
                arguments=arguments,
                read_timeout_seconds=datetime.timedelta(seconds=120)
            ),
            self._mcp_loop
        )
        result = future.result()

        # Unpack MCP TextContent blocks so smolagents/DuckDB can consume native Python types
        import json
        import ast
        texts = [content.text for content in result.content if content.type == 'text']

        # Surface MCP tool failures (e.g. TallyPrime not running) as clean errors
        # instead of letting error strings masquerade as data records.
        if getattr(result, "isError", False):
            detail = texts[0] if texts else "unknown error"
            raise RuntimeError(
                f"Tally tool '{self.name}' failed: {detail} "
                "(Is TallyPrime running with its HTTP port enabled?)"
            )

        if not texts:
            return TallyRecords()

        parsed_data = []
        for text_chunk in texts:
            try:
                # FastMCP often serializes Python lists/dicts using str() which produces single quotes.
                parsed_data.append(ast.literal_eval(text_chunk))
            except Exception:
                try:
                    parsed_data.append(json.loads(text_chunk))
                except Exception:
                    parsed_data.append(text_chunk)

        # If FastMCP returned a single TextContent that was a list, unwrap it
        if len(parsed_data) == 1 and isinstance(parsed_data[0], list):
            return TallyRecords(parsed_data[0])
        return TallyRecords(parsed_data)


def build_context(user_input: str, ledgers: List[str], router=None) -> str:
    """
    Builds the prompt "Handcuffs" appended to every user query.
    This is the production prompt - the regression suites test this exact text.
    """
    import pandas as pd

    # RAG Grounding Layer: check local cache for exact ledger names to prevent LLM hallucinations
    matched = [l for l in ledgers if l.lower() in user_input.lower()]
    context = f"\n[RAG Note: The exact Ledger Names exist in the database: {', '.join(matched)}. ALWAYS use these exact names when calling tools.]" if matched else ""
    context += "\n[DATASET Note: The TallyPrime dataset spans from 1st April 2024 to 1st Jan 2026. If the user mentions a date without a year (like '28th June'), you MUST append '-24' to the string! (e.g. '28-Jun-24', NEVER '28-Jun')]"

    # Intent Routing Layer: match against curated CSV
    if router:
        match = router.get_closest_category(user_input)
        if match:
            context += f"\n[ROUTING Note: The user's query maps closely to Tally Report Category: '{match['category']}'. "
            if pd.notna(match.get('report_source')):
                context += f"Relevant Tally Navigation: '{match['report_source']}']"
            else:
                context += "]"
            context += "\n(Note: A Tally Category like 'Sales Bills Pending' is a REPORT TYPE, not a person or party name. DO NOT use it as a ledger_name!)"

    context += "\nCRITICAL RULE: Our LLM is small, so you MUST use this exact code structure to process data (do not deviate):"
    context += "\n```python"
    context += "\n# 1. Fetch data. YOU MUST CHOOSE EXACTLY ONE OF THESE 5 OPTIONS AND COPY IT EXACTLY:"
    context += "\n# Option A (For general payable bills):"
    context += "\n# result = get_bills_payable(arguments={})"
    context += "\n# Option B (For general receivable/sales bills):"
    context += "\n# result = get_bills_receivable(arguments={})"
    context += "\n# Option C (For a specific Person/Company):"
    context += "\n# result = get_ledger_outstandings(arguments={'ledger_name': 'Company Name'})"
    context += "\n# Option D (ONLY if the user explicitly asks for the Trial Balance or Debit/Credit account summary. NEVER for payables, receivables, outstandings, or bills):"
    context += "\n# result = get_trial_balance(arguments={})"
    context += "\n# Option E (ONLY if the user asks about Stock / Inventory / Items / Quantity. NEVER for bills):"
    context += "\n# result = get_stock_summary(arguments={})"
    context += "\n# FATAL WARNING: Do NOT put filters, amount, or dates inside arguments. ALWAYS use Option A, B, C, D, or E exactly as written."
    context += "\nresult = CHOOSE_YOUR_TOOL_HERE"
    context += "\n# 2. Generate Report. YOU MUST CHOOSE EXACTLY ONE OF THESE 2 OPTIONS AND COPY IT EXACTLY:"
    context += "\n# Option X (If user asks 'What is', 'What are', or 'total' -> they only want the final number):"
    context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"YOUR_SQL_FILTER_HERE\", show_table=False, limit=None)"
    context += "\n# Option Y (If user asks 'Show me', 'List', 'Which' -> they want the full table of bills):"
    context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"YOUR_SQL_FILTER_HERE\", show_table=True, limit=None)"
    context += "\n# Option Z (If user asks for 'oldest', 'top', or 'first' -> they only want 1 record. Do NOT use age filters for 'oldest'!):"
    context += "\n# report = generate_analytical_report(tally_data=result, sql_filter=\"YOUR_SQL_FILTER_HERE\", show_table=True, limit=1)"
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


def make_report_tool():
    """Builds the canonical schema-aware DuckDB analytical report tool."""
    @tool
    def generate_analytical_report(tally_data: List[Dict[str, str]], sql_filter: str = "", show_table: bool = True, limit: int = None) -> str:
        """
        Generates an analytical report and optionally shows a table preview.
        Use this to format the raw tally_data into a Markdown report using DuckDB sql_filter.

        Args:
            tally_data: The list of dicts from the MCP server.
            sql_filter: Optional DuckDB SQL WHERE clause (e.g. "strptime(BILLDATE, '%d-%b-%y') >= strptime('1-Apr-24', '%d-%b-%y')").
            show_table: Whether to return the preview table in the final output. Set to False if user only wants total amounts.
            limit: Optional integer to limit the number of records returned (e.g. for "top 2", limit=2).
        """
        import re
        import duckdb
        import pyarrow as pa
        from tabulate import tabulate

        if not tally_data:
            return "No pending bills found."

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
            # Bills Schema
            base_query = "SELECT BILLDATE as Date, BILLDUE as 'Due Date', BILLREF as 'Bill Name', BILLCL as Amount, BILLOVERDUE as Age FROM arrow_table"
            if sql_filter:
                sql_filter = f"({sql_filter}) OR BILLREF = 'On Account'"
                base_query += f" WHERE {sql_filter}"
            query = base_query + " ORDER BY TRY_CAST(BILLOVERDUE AS INT) DESC NULLS LAST"
            if limit:
                query += f" LIMIT {limit}"

            if sql_filter:
                total_out = duckdb.query(f'SELECT SUM(TRY_CAST(BILLCL AS FLOAT)) FROM arrow_table WHERE {sql_filter}').fetchone()[0] or 0.0
                total_count = duckdb.query(f'SELECT COUNT(*) FROM arrow_table WHERE {sql_filter}').fetchone()[0]
            else:
                total_out = duckdb.query('SELECT SUM(TRY_CAST(BILLCL AS FLOAT)) FROM arrow_table').fetchone()[0] or 0.0
                total_count = duckdb.query('SELECT COUNT(*) FROM arrow_table').fetchone()[0]

            report = f"### Analytical Report (Port 9000)\n"
            report += f"**Total Outstanding:** Rs. {total_out:,.2f} (across {total_count} bills)\n"

        elif 'CLOSINGDR' in keys:
            # Trial Balance Schema (empty strings mean zero -> TRY_CAST)
            base_query = "SELECT ACCOUNTNAME as Account, CLOSINGDR as 'Debit', CLOSINGCR as 'Credit' FROM arrow_table"
            if sql_filter:
                base_query += f" WHERE {sql_filter}"
            query = base_query + " ORDER BY COALESCE(TRY_CAST(CLOSINGDR AS FLOAT), TRY_CAST(CLOSINGCR AS FLOAT)) DESC NULLS LAST"
            if limit:
                query += f" LIMIT {limit}"

            where = f" WHERE {sql_filter}" if sql_filter else ""
            total_dr = duckdb.query(f'SELECT SUM(TRY_CAST(CLOSINGDR AS FLOAT)) FROM arrow_table{where}').fetchone()[0] or 0.0
            total_cr = duckdb.query(f'SELECT SUM(TRY_CAST(CLOSINGCR AS FLOAT)) FROM arrow_table{where}').fetchone()[0] or 0.0
            total_count = duckdb.query(f'SELECT COUNT(*) FROM arrow_table{where}').fetchone()[0]

            report = f"### Trial Balance Report (Port 9000)\n"
            report += f"**Total Debit:** Rs. {total_dr:,.2f} | **Total Credit:** Rs. {total_cr:,.2f} (across {total_count} accounts)\n"

        elif 'CLOSINGVALUE' in keys:
            # Stock Summary Schema (empty strings mean zero -> TRY_CAST)
            base_query = "SELECT STOCKITEM as Item, CLOSINGQTY as Qty, CLOSINGUNIT as Unit, CLOSINGRATE as Rate, CLOSINGVALUE as Value FROM arrow_table"
            if sql_filter:
                base_query += f" WHERE {sql_filter}"
            query = base_query + " ORDER BY ABS(TRY_CAST(CLOSINGVALUE AS FLOAT)) DESC NULLS LAST"
            if limit:
                query += f" LIMIT {limit}"

            if sql_filter:
                total_out = duckdb.query(f'SELECT SUM(TRY_CAST(CLOSINGVALUE AS FLOAT)) FROM arrow_table WHERE {sql_filter}').fetchone()[0] or 0.0
                total_count = duckdb.query(f'SELECT COUNT(*) FROM arrow_table WHERE {sql_filter}').fetchone()[0]
            else:
                total_out = duckdb.query('SELECT SUM(TRY_CAST(CLOSINGVALUE AS FLOAT)) FROM arrow_table').fetchone()[0] or 0.0
                total_count = duckdb.query('SELECT COUNT(*) FROM arrow_table').fetchone()[0]

            report = f"### Stock Summary Report (Port 9000)\n"
            report += f"**Total Stock Value:** Rs. {total_out:,.2f} (across {total_count} items)\n"

        else:
            # Unknown schema fallback: never crash with an undefined query
            base_query = "SELECT * FROM arrow_table"
            if sql_filter:
                base_query += f" WHERE {sql_filter}"
            query = base_query
            if limit:
                query += f" LIMIT {limit}"
            total_count = duckdb.query(f"SELECT COUNT(*) FROM ({base_query})").fetchone()[0]
            report = f"### Data Report (Port 9000)\n"
            report += f"**Total Records:** {total_count}\n"

        final_rel = duckdb.query(query)

        # Export full data to CSV so the user can see every record
        csv_path = "analytical_report.csv"
        final_rel.to_csv(csv_path)

        report += f"**Full Report Saved To:** `{csv_path}`\n\n"

        if show_table:
            # Cap the preview: a full 1000+ row table would flood the LLM
            # context if the report string re-enters a reasoning step.
            PREVIEW_ROWS = 50
            preview_rel = duckdb.query(query)
            preview_rows = preview_rel.fetchmany(PREVIEW_ROWS)
            report += f"**Preview (top {len(preview_rows)} of {total_count} records - full data in CSV):**\n"
            report += tabulate(preview_rows, headers=preview_rel.columns, tablefmt='github')

        return report

    return generate_analytical_report


class TallyAgentBackend:
    """
    Thread-safe agent backend.

    Owns a dedicated thread running the MCP asyncio event loop (stdio subprocess
    + session), and a smolagents CodeAgent whose tool calls dispatch back into
    that loop. ask() may be called from any OTHER thread (terminal loop,
    Streamlit script thread, regression driver).
    """
    def __init__(self,
                 api_base: str = DEFAULT_API_BASE,
                 model_id: str = "openai/local-model",
                 mcp_script: Optional[str] = None,
                 use_mock_tally: bool = False,
                 max_steps: int = 6,
                 temperature: Optional[float] = None):
        self.api_base = api_base
        self.model_id = model_id
        self.mcp_script = mcp_script or (MOCK_MCP_SCRIPT if use_mock_tally else DEFAULT_MCP_SCRIPT)
        self.max_steps = max_steps
        self.temperature = temperature
        self.agent = None
        self.tool_names: List[str] = []
        self._error: Optional[BaseException] = None
        self._ready = threading.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop: Optional[asyncio.Event] = None

        # RAG grounding + intent routing loaded once
        try:
            self.ledgers = coa_cache.get_all_ledgers()
        except Exception as e:
            logger.warning(f"Could not load ledger cache: {e}")
            self.ledgers = []
        self.router = None
        try:
            from src.intent_router import IntentRouter
            router = IntentRouter()
            if router.df is not None:
                self.router = router
        except Exception as e:
            logger.warning(f"Intent router unavailable: {e}")

        self._thread = threading.Thread(target=self._loop_main, daemon=True, name="tally-mcp-loop")
        self._thread.start()
        if not self._ready.wait(timeout=180):
            raise RuntimeError("Timed out initializing the MCP backend.")
        if self._error:
            raise RuntimeError(f"Failed to initialize the MCP backend: {self._error}")

    def _loop_main(self):
        try:
            asyncio.run(self._serve())
        except BaseException as e:
            self._error = e
            self._ready.set()

    async def _serve(self):
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()

        server_params = StdioServerParameters(command=sys.executable, args=[self.mcp_script])
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                mcp_tools = await session.list_tools()
                logger.info(f"Discovered {len(mcp_tools.tools)} tools from MCP Server.")

                agent_tools = [MCPToolWrapper(t, session, self._loop) for t in mcp_tools.tools]
                agent_tools.append(make_report_tool())
                self.tool_names = [t.name for t in mcp_tools.tools]

                model_kwargs = dict(
                    model_id=self.model_id,
                    api_base=self.api_base,
                    api_key="sk-local",  # Dummy key for local llama.cpp server
                    flatten_messages_as_text=True,
                )
                if self.temperature is not None:
                    model_kwargs["temperature"] = self.temperature
                model = OpenAIServerModel(**model_kwargs)

                agent_kwargs = dict(
                    tools=agent_tools,
                    model=model,
                    additional_authorized_imports=["duckdb", "pyarrow", "tabulate", "json", "datetime", "time"],
                    max_print_outputs_length=1500,
                    max_steps=self.max_steps,
                )
                try:
                    self.agent = CodeAgent(**agent_kwargs, executor_kwargs={"timeout_seconds": 120})
                except TypeError:
                    self.agent = CodeAgent(**agent_kwargs)

                self._ready.set()
                await self._stop.wait()

    def ask(self, user_input: str) -> str:
        """Runs one query through the full pipeline. Blocking; call from a non-loop thread."""
        if threading.current_thread() is self._thread:
            raise RuntimeError("ask() must not be called from the MCP loop thread.")
        context = build_context(user_input, self.ledgers, self.router)
        return str(self.agent.run(user_input + context))

    def shutdown(self):
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(timeout=10)
