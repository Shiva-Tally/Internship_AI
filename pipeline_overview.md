# TallyPrime Natural Language Query Pipeline

This document provides a pipeline overview of how a user's natural language query is translated, validated, executed against TallyPrime, and returned as a formatted response.

## End-to-End Flow Diagram

The diagram below illustrates the sequence of steps and data transformations:

```mermaid
sequenceDiagram
    autonumber
    actor User as User / LLM Client
    participant Server as MCP Server (mcp_server.py)
    participant LLM as Local LLM (Ollama: qwen2.5:3b)
    participant Guard as Guardrails (guardrails.py)
    participant Cache as SQLite Cache (coa_cache.sqlite)
    participant Conn as Tally Connector (tally_connector.py)
    participant Tally as TallyPrime Instance

    User->>Server: 1. Natural Language Query<br/>"What is the balance of HDFC Bank?"
    
    rect rgb(240, 248, 255)
        Note over Server,LLM: Translation Phase
        Server->>LLM: 2. Send query with instructions
        LLM->>Server: 3. Return JSON DSL<br/>{"report": "Ledger Vouchers", "ledger_name": "HDFC Bank"}
    end

    rect rgb(255, 240, 245)
        Note over Server,Guard: Validation & Grounding Phase
        Server->>Guard: 4. Pass raw DSL for validation
        Guard->>Guard: 5. Verify report is in Allow-list
        Guard->>Cache: 6. Fetch all valid ledger names
        Cache-->>Guard: 7. Return list of ledger names
        Guard->>Guard: 8. Fuzzy match "HDFC Bank" to exact name<br/>e.g., "HDFC Bank A/c - 4321"
        Guard-->>Server: 9. Return grounded DSL
    end

    rect rgb(240, 255, 240)
        Note over Server,Tally: Tally Execution Phase
        Server->>Conn: 10. Pass grounded DSL
        Conn->>Conn: 11. Compile DSL into Tally XML Request
        Conn->>Tally: 12. Send XML Request via HTTP (Port 9000)
        Tally-->>Conn: 13. Return raw XML Data
        Conn-->>Server: 14. Parse XML and extract structured rows
    end

    Server->>Server: 15. Convert structured rows to Markdown Table
    Server-->>User: 16. Display final Markdown Table & Balance
```

---

## Detailed Step-by-Step Walkthrough

### 1. Input Phase (User Query)
The user enters a question in the client interface (e.g., Claude Desktop, Cursor, or custom script).
* **Example:** *"Get the ledger details for my rent expenses last month."*

### 2. DSL Translation (Local LLM via Ollama)
To avoid hardcoding query parsing patterns, the MCP server passes the query to a local Ollama instance running `qwen2.5:3b` with a system prompt instructing it to outputs a strict **JSON DSL**.
* **Input to LLM:** *"Get the ledger details for my rent expenses last month."*
* **Output from LLM:**
  ```json
  {
    "report": "Ledger Vouchers",
    "ledger_name": "rent expenses",
    "start_date": "2026-06-01",
    "end_date": "2026-06-30"
  }
  ```

### 3. Guardrails & Grounding (SQLite Cache)
Before the request goes to Tally, we pass the DSL through `guardrails.py`:
1. **Access Control**: It checks if the requested `report` (e.g., `"Ledger Vouchers"`) is allowed. If a user asks to modify a voucher, it blocks the query immediately.
2. **Entity Resolution**: Tally is highly sensitive and requires the exact ledger name (e.g., `"Rent Expenses A/c"`). We fetch the list of all ledgers from the **SQLite Cache** and run fuzzy matching:
   * `"rent expenses"` (User query) $\rightarrow$ matches $\rightarrow$ `"Rent Expenses A/c"` (Exact Tally name).
3. **Grounded DSL**: The DSL is updated with the exact name.

### 4. Tally Execution (tally_connector.py)
The grounded DSL is compiled into a Tally XML payload.
* **XML Payload Compiled:**
  ```xml
  <ENVELOPE>
    <HEADER>
      <VERSION>1</VERSION>
      <TALLYREQUEST>Export Data</TALLYREQUEST>
      <TYPE>Collection</TYPE>
      <ID>LedgerVouchersCollection</ID>
    </HEADER>
    <BODY>
      <!-- Collection definitions selecting Ledger: "Rent Expenses A/c" -->
      ...
    </BODY>
  </ENVELOPE>
  ```
* The payload is sent via HTTP POST to the running TallyPrime instance. Tally processes it and returns raw XML response.

### 5. Format & Return
The connector extracts transaction details from the XML and returns them to the MCP server. The server converts this data into a beautiful **Markdown Table** (which renders natively in the LLM chat window) and passes it back to the client.
