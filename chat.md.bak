# Tally Prime Local AI Agent - Project Context Document

> **Purpose:** This document serves as the absolute "brain dump" and context file for transitioning this project to another AI model (e.g., Claude 3.5 Sonnet on Cursor). It contains the complete architectural state, engineering decisions, and codebase details from the start of the project to now.

---

## 1. Project Objective & Tech Stack
**Goal**: Build a privacy-first, local AI assistant capable of answering complex natural language queries about financial data stored in Tally Prime ERP, with 97%+ accuracy, $0 API costs, and sub-second latency.

**Tech Stack**:
* **Language**: Python 3.10+
* **Framework**: Hugging Face `smolagents` (specifically `CodeAgent` for local sandbox execution).
* **LLM**: `tally-qwen-3b-custom.gguf` (Local 3B parameter model running on `llama_cpp.server` at `http://localhost:8000/v1`).
* **Data Protocol**: FastMCP (Model Context Protocol).
* **Analytical Engine**: DuckDB + PyArrow (In-memory columnar SQL processing).

---

## 2. Core Architecture (The 4 Layers)

Our system uses a **Decoupled Agentic Architecture**. Instead of passing raw ERP data into an LLM context window (which causes token overflow and hallucinated math), the LLM acts strictly as a **Code Orchestrator**. It writes a 3-line Python script that fetches data via FastMCP and processes it using DuckDB.

### Layer 1: Input Grounding (`src/coa_cache.py` & `src/intent_router.py`)
* **`coa_cache.py`**: A RAG grounding layer backed by a local SQLite DB (`coa_cache.db`). It intercepts user spelling mistakes (e.g., typing *"aquatech"*) and injects a prompt note: `[RAG Note: The exact Ledger Name exists in database: Aquatech System]`. This prevents LLM hallucination.
* **`intent_router.py`**: A semantic router that maps user queries to curated Tally categories and injects routing hints (e.g., `[ROUTING Note: Maps to 'Ledger Outstandings']`).

### Layer 2: The Orchestrator (`src/agent.py`)
* We use `smolagents.CodeAgent`. The system prompt "handcuffs" the small 3B model by forcing it to copy-paste pre-validated templates rather than generating open-ended code.
* The LLM generates a secure Python execution block containing DuckDB SQL filters.

### Layer 3: The Protocol Bridge (`src/mcp_server.py` & `src/tally_connector.py`)
* **`tally_connector.py`**: Sends HTTP POST requests containing XML `<ENVELOPE>` payloads to Tally Prime running locally on Port 9000.
* **`mcp_server.py`**: Implements FastMCP tools (`get_bills_payable`, `get_bills_receivable`, `get_ledger_outstandings`). It includes a custom **leaf-node XML parser** that flattens Tally's messy, repeating sibling XML tags into clean JSON dictionaries.

### Layer 4: Analytical Engine (DuckDB in `agent.py`)
* Inside `agent.py`, the `generate_analytical_report()` function receives the JSON array and registers it instantly into memory using **PyArrow** (`pa.Table.from_pylist`).
* DuckDB executes the LLM's SQL filter (e.g. `ABS(CAST(BILLCL AS FLOAT)) < 5000`) in sub-milliseconds.
* DuckDB dumps the full dataset to `bills_payable_report.csv` and returns only a natural language string and Markdown table summary via Python's `tabulate` library.

---

## 3. Major Engineering Solutions (Do Not Change These!)

If a new model takes over, it must respect these hard-won engineering fixes:

1. **The "On Account" Safeguard (DuckDB)**
   * Tally stores unadjusted balances as floating rows named `"On Account"` with future dates.
   * Standard SQL date filters hide these rows, causing incorrect total balances.
   * **Fix**: In `agent.py`, we automatically intercept the SQL string: `sql_filter = f"({sql_filter}) OR BILLREF = 'On Account'"`.

2. **Negative Amount Wrapping**
   * Tally stores credit/payables as negative numbers (`BILLCL`).
   * **Fix**: We force the LLM prompt to always wrap filters in `ABS()`: `ABS(CAST(BILLCL AS FLOAT)) > 5000`.

3. **Missing Year Date Fix**
   * Users ask for *"pending bills in June"*. The LLM assumes the current year.
   * **Fix**: We inject a prompt note: `[DATASET Note: Dataset spans from April 2024 to Jan 2026. You MUST append '-24'...]`

4. **DuckDB `strptime()` Parsing**
   * The LLM is strictly instructed to format SQL dates like this: `strptime(BILLDATE, '%d-%b-%y') = strptime('1-Oct-24', '%d-%b-%y')`. Single-digit days MUST not have leading zeros (`1-Apr`, not `01-Apr`).

---

## 4. The System Prompt "Handcuffs" (Crucial Context)

The prompt injected into `agent.py` looks exactly like this. The LLM MUST choose one Option from Step 1 and one Option from Step 2:

```python
# 1. Fetch data. YOU MUST CHOOSE EXACTLY ONE OF THESE 3 OPTIONS:
# Option A: result = get_bills_payable(arguments={})
# Option B: result = get_bills_receivable(arguments={})
# Option C: result = get_ledger_outstandings(arguments={'ledger_name': 'Company Name'})

result = CHOOSE_YOUR_TOOL_HERE

# 2. Generate Report. YOU MUST CHOOSE EXACTLY ONE OF THESE 2 OPTIONS:
# Option X (If user only wants the final number):
# report = generate_analytical_report(tally_data=result, sql_filter="YOUR_SQL_FILTER_HERE", show_table=False, limit=None)
# Option Y (If user wants the full table of bills):
# report = generate_analytical_report(tally_data=result, sql_filter="YOUR_SQL_FILTER_HERE", show_table=True, limit=None)

report = CHOOSE_YOUR_OPTION_X_OR_Y_HERE
final_answer(report)
```

---

## 5. Current State of the Project (Where we left off)

1. **Codebase Status**: All core logic (`agent.py`, `mcp_server.py`, `intent_router.py`) is fully functional. The code is committed and pushed to the `Shivashish_branch` branch in the `Shiva-Tally/Internship_AI` repository.
2. **QA & Regression Testing**: 
   * We analyzed a spreadsheet of 496 test queries (`queries.xlsx`) and extracted **390 high-confidence queries** that our pipeline supports natively.
   * We built a script `scratch/batch_regression_test.py` to run these 390 queries against the local LLM server automatically.
   * The results are being actively saved to `regression_results_95.xlsx` in the workspace.
3. **Next Steps for the new AI**:
   * Help the user analyze the output of `regression_results_95.xlsx`.
   * Address any edge cases where the LLM might have failed to format the SQL string correctly.
   * Help the user open a Pull Request from `Shivashish_branch` to the `main` branch.
