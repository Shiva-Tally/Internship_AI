# Offline Edge MCP Server for TallyPrime — Complete Pipeline Flow

## Overview

This document explains the **full end-to-end pipeline** for how a user's natural-language question about financial data gets converted into a TallyPrime query, executed safely, and the response returned back to the user — all **completely offline, on a local Windows machine**.

---

## The Big Picture

```
User Query
    ↓
[LOCAL WINDOWS SERVICE - Fully Offline]
    ├─ MCP Server (coordinator)
    ├─ Local LLM (translates query to JSON DSL)
    ├─ Guardrail Layer (safety checks & fuzzy name resolution)
    └─ Tally Connector (XML compiler & bridge to TallyPrime)
    ↓
TallyPrime (local port 9000/9001)
    ↓
Response Data (Raw XML)
    ↓
[LOCAL WINDOWS SERVICE - Processes Response]
    ├─ Parse XML and format to Markdown table
    ├─ LLM rephrases table data to natural-language summary
    └─ Return summary + table to user
    ↓
User Gets Answer
```

---

## Detailed Request Flow (User Question → TallyPrime)

### Step 1: User Sends a Query

**Input:** A plain-English question from the user through any Model Context Protocol (MCP) client (such as Claude Desktop, Cursor, or custom script).

**Example:** "Show me HDFC bank transactions for last month."

**Where it goes:** The client connects to the MCP server over **stdio** (standard input/output subprocess). The MCP server is the single entry point.

---

### Step 2: MCP Server Receives Query & Performs Pre-Inference Grounding

**Responsibility:** The MCP server (`mcp_server.py`) acts as the orchestrator.

**What it does:**

1. **Pre-Inference CoA Context Extraction**:
   - The server queries the local SQLite cache (`db/coa_cache.db`) for all valid Ledgers, Groups, and Stock Items.
   - It performs a quick fuzzy keyword scan (using `rapidfuzz` with `token_set_ratio`) on the user's query to find the top 5 closest matches in the database.
   - **Example:** If the user asks about "HDFC bank", the cache might find `HDFC Bank A/c - 1234` and `HDFC Credit Card`.
2. **Builds the LLM Prompt**:
   - It injects these candidate names directly into the LLM system prompt under a `"Candidate Ledgers"` block. This ensures the LLM sees the exact spelling of Tally accounts without needing to guess or hallucinate them.
   - It provides instructions on the target reports and the expected JSON query DSL.

---

### Step 3: Local LLM Translates Query to JSON DSL

**What model runs here:** A quantized, locally resident LLM (e.g., `qwen2.5:3b`) running via local Ollama.

**Key constraint: Native JSON Output Mode**
- Instead of raw XML (which is verbose and highly prone to LLM syntax errors), the LLM is instructed to generate a lightweight **JSON DSL** representing the query parameters.
- We pass the `"format": "json"` parameter in the Ollama request payload. This forces the LLM to output a syntactically valid JSON object.

**Output JSON DSL:**
```json
{
  "report": "Ledger Vouchers",
  "ledger_name": "HDFC Bank",
  "from_date": "20260601",
  "to_date": "20260630"
}
```

---

### Step 4: Guardrail & Validation Layer

The guardrail layer (`guardrails.py`) acts as the primary security layer before any request hits TallyPrime.

#### 4.1 DSL Structure & Parameter Check
- Verifies that the required `report` property is present and valid.

#### 4.2 Read-Only Allow-List Enforcement
- The report must belong to the approved read-only allow-list:
  - `Ledger Vouchers`
  - `Trial Balance`
  - `Stock Summary`
  - `Day Book`
  - `Bills Receivable`
  - `Bills Payable`
  - `GST Summary`
  - `List of Accounts`
- Any modification request (like creating vouchers or altering accounts) is immediately blocked, raising a `SecurityValidationError`.

#### 4.3 Entity-Existence & Ambiguity Validation
- The raw names in the JSON DSL are matched against the local SQLite cache.
- **Ambiguity Detection (Near-Tie Check)**:
  - We extract the top two closest matches from the cache.
  - If the score gap between the first and second matches is very narrow (e.g., `< 5%` margin), we treat it as ambiguous.
  - **Example**: If the user query is "HDFC balance" and the cache has `HDFC Savings A/c` and `HDFC Credit Card` both matching at 100%, the system raises an `EntityResolutionError` and returns these two options back to the client: *"Ambiguous query. Multiple matches found for 'HDFC': 'HDFC Savings A/c' and 'HDFC Credit Card'. Please clarify."*
- If the match is clear and unique, the DSL is updated (grounded) with the exact Tally name (e.g., `"HDFC Bank A/c - 1234"`).

---

### Step 5: Tally Connector Executes Request

If the guardrail validation passes, the grounded DSL goes to `tally_connector.py`.

1. **Compilation**:
   - The connector compiles the grounded JSON parameters into Tally's exact XML `ENVELOPE` format.
2. **Execution**:
   - It makes an HTTP POST request to the local Tally port (default `9000`).
3. **Resilience & Retry**:
   - It implements a bounded timeout (15s) and linear backoff retry (up to 2 retries) to handle transient database locks or network issues.

---

## Detailed Response Flow (TallyPrime → User)

### Step 6: TallyPrime Processes & Returns Raw XML
- TallyPrime executes the query against the live database and returns the transaction/summary data in XML format.

### Step 7: Connector Parses & Normalizes
- The XML is parsed using Python's standard `xml.etree.ElementTree`.
- It unescapes Tally's HTML entities, cleans up control characters, and normalizes date/amount formats.
- It returns a clean Markdown table representation of the data.

---

### Step 8: LLM Rephrasing & Summary Pass

Instead of returning a dry Markdown table, we perform an automated summarization pass:
1. The original query and the generated Markdown table are sent to the local LLM.
2. The LLM is instructed to write a conversational 1-3 sentence summary explaining the table (e.g., *"Your HDFC Bank account has a current balance of ₹50,000, with 3 outbound payments and 1 inbound receipt this month."*).
3. The LLM is strictly forbidden from fabricating data or numbers not present in the table.

---

### Step 9: Return to User

The final output returned by the MCP tool to the user contains:
1. A conversational **Summary** of the data.
2. The detailed, structured **Markdown Table**.

---

## The Three Critical Safety Layers

| Layer | Where | What It Protects Against | How It Works |
|---|---|---|---|
| **Layer 1: Native JSON Mode** | LLM Inference | Syntax errors, parsing crashes | Enforces strict JSON output via Ollama API |
| **Layer 2: Allow-List Validation** | Guardrails (Logical) | Unauthorized data modifications / writes | Restricts requests to 8 read-only reports |
| **Layer 3: Near-Tie Ambiguity Check** | Guardrails (Data) | Incorrect entity resolution / guessing | Rejects matching if top two choices are $<5\%$ apart |

---

## Hardware Tiers & Latencies

All models run fully offline with no external telemetry:

| Tier | Target Hardware | Model | Memory Usage | Average Latency |
|---|---|---|---|---|
| **Minimum** | 8 GB RAM, CPU-only | Qwen 2.5:3B (INT4) | ~2.5 GB | 5–8 seconds |
| **Recommended** | 16 GB+ RAM | Qwen 2.5:7B (INT4) | ~5.0 GB | 2–4 seconds |
| **Enhanced** | 16 GB+ RAM + GPU | Qwen 2.5:7B (FP16/INT8) | ~8.0 GB | <2 seconds |

---

## Summary

This architecture guarantees that the local integration is **safe by design, not by hope**. The generative power of the LLM is channeled safely through schema constraints, allow-lists, database grounding, and ambiguity checks, producing a highly reliable, production-grade offline assistant.
