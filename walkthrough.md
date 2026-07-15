# Walkthrough: Tally Offline AI Assistant Implementation

This walkthrough provides a comprehensive summary of the development, testing, and deep-dive debugging phases implemented for the **Tally Offline AI Assistant** project.

---

## 1. Architectural Foundations (What Was Built)

We built five core components under the `src/` directory to coordinate natural language translation, database caching, local guardrails, and communication with local TallyPrime:

1.  **[coa_cache.py](file:///C:/Users/Shivashish%20Kumar/Study/Internship_AI/src/coa_cache.py)**
    *   **Purpose**: Manages a local SQLite database (`db/coa_cache.db`) to store Chart of Accounts (COA) metadata (Ledgers, Groups, and Stock Items).
    *   **Highlights**: Uses transaction blocks and `contextlib.closing` to prevent file locks, ensuring fast, thread-safe cache reads.
2.  **[tally_connector.py](file:///C:/Users/Shivashish%20Kumar/Study/Internship_AI/src/tally_connector.py)**
    *   **Purpose**: Connects to the local TallyPrime instance (port 9000) over HTTP/XML.
    *   **Highlights**: Formulates standard Tally XML requests and parses the raw XML response into structured Python collections. Implements linear backoff retry logic to handle timeouts.
3.  **[guardrails.py](file:///C:/Users/Shivashish%20Kumar/Study/Internship_AI/src/guardrails.py)**
    *   **Purpose**: Enforces safety allow-lists on read-only reports and resolves user-entered entities.
    *   **Highlights**: Uses `rapidfuzz` (`fuzz.token_set_ratio`) to resolve fuzzy ledger names (e.g. "Aquatech" -> "Aquatech System"). Detects near-tie matches (within 5%) to throw a disambiguation error with spelling recommendations.
4.  **[mcp_server.py](file:///C:/Users/Shivashish%20Kumar/Study/Internship_AI/src/mcp_server.py)**
    *   **Purpose**: The central coordinator using `FastMCP` over stdio transport.
    *   **Highlights**: 
        *   **Pre-Inference Grounding**: Queries SQLite to match names *before* running the LLM, injecting matches directly into the model's system prompt.
        *   **Structured JSON Mode**: Enforces Ollama/Llama GGUF JSON mode for syntactically safe translation.
        *   **Dynamic Formatting**: Parses raw XML trees into Markdown tables, with auto-formatting of financial values.
5.  **[tray_runner.py](file:///C:/Users/Shivashish%20Kumar/Study/Internship_AI/src/tray_runner.py)**
    *   **Purpose**: Implements a Windows taskbar System Tray application using `pystray`.
    *   **Highlights**: Displays live connection status (Green = Connected, Red = Offline) by regularly pinging Tally's port, allowing manual COA cache synchronization from the menu.

---

## 2. Validation & Testing

A complete testing harness was created under `tests/test_tally_bridge.py` running on `pytest` to validate:
*   Cache SQLite reads and writes.
*   Security allow-listing on reports.
*   Fuzzy name resolution and suggestions for ambiguous names.
*   Credit/Debit signs parsing from Tally's ledger formats.

All 4 baseline tests pass successfully in `0.63s`.

---

## 3. Deep-Dive Debugging & Optimization (The Hard Problems)

Once the core foundation was built, testing against a real-world company dataset revealed several complex quirks in Tally's internal XML API. We solved these systematically:

### A. Tally's Internal XML Sign Convention
*   **The Problem**: Tally exports Debit (`Dr`) outstanding balances as **Negative** numbers and Credit (`Cr`) outstanding balances as **Positive** numbers in its raw `BillOutstanding` XML fields. 
*   **The Danger**: Because of this counter-intuitive design, standard LLM-generated filters (e.g. `Amount > 100000`) completely ignored all Debits (Receivables), returning empty datasets, or printed the wrong `Cr`/`Dr` suffixes.
*   **The Solution**: We simplified the LLM instructions to generate standard positive operators (e.g. `Amount > 100000`) and moved the accounting logic entirely into Python. 
    *   The engine now strictly validates report intent: `Bills Receivable` only processes negative numbers (Debits), and `Bills Payable` only processes positive numbers (Credits).
    *   We evaluate absolute amounts (`abs(r_val) > abs(val)`) in Python, making filtering 100% mathematically correct.

### B. Ledger-Specific Outstandings Routing
*   **The Problem**: Asking for `Bills Receivable` for a specific ledger name returned all bills for *all* parties because Tally's standard `Bills Receivable` XML report ignores the `<SVLEDGERNAME>` variable.
*   **The Discovery**: Tally's ledger-specific report is `Ledger Outstandings`. However, it behaves differently from other reports: it ignores `<SVLEDGERNAME>` and strictly requires a custom variable named `<LEDGERNAME>`.
*   **The Solution**: We added an auto-routing layer in `compile_dsl_to_tally`. If the user queries `Bills Receivable` or `Bills Payable` but a `ledger_name` is present, Python intercepts the request, redirects the report to `Ledger Outstandings`, and maps the ledger variable to `<LEDGERNAME>`.

### C. LLM Token Context Window Crashing
*   **The Problem**: When querying ledger outstandings with hundreds of matching bills, the generated Markdown table was over 5,000 tokens long. The local LLM had a strict `n_ctx=2048` limit, causing it to crash during the natural-language rephrasing phase.
*   **The Solution**: We truncated the table passed to the LLM to a maximum of 1,500 characters (plenty of context to understand the table structure) and explicitly passed `max_tokens` limits (`300` for translation, `100` for rephrasing) to limit the memory footprint.

### D. Selective Aggregates
*   **The Problem**: The Python engine printed count/value totals at the bottom of every bill list, which confused users when they just wanted to inspect a clean table (e.g. "Oldest 10 bills").
*   **The Solution**: We added an `aggregate` boolean flag in the DSL schema. The totals now only compute and display at the bottom of the table if the user explicitly asks aggregate questions (e.g. "how many", "total value", "sum").

---

## 4. Current State

The system is fully stable, robust, and capable of translating complex outstanding bills, party filters, and values offline on your machine.
