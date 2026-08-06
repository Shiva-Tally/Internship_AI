# Cursor AI Master Initialization Prompt

**Instructions:** Copy everything below the line and paste it into a new Cursor "Composer" chat (Ctrl+I or Cmd+I). Notice that the `@` symbols will automatically attach the correct files into Cursor's brain!

---

Hi Claude, I need your expert help to finish my software engineering internship project. 

### 🏷️ Project Title
**Offline Edge MCP Server for TallyPrime NLP Queries**

### 🧠 Explanation of the Title
This title perfectly encapsulates our three core engineering pillars:
1. **Offline Edge**: The entire system—from the 3B LLM (`tally-qwen-3b-custom.gguf`) to the DuckDB analytical engine—runs 100% locally on the user's hardware. Zero cloud APIs, zero internet dependency, and 100% enterprise data privacy.
2. **MCP Server**: We built a custom FastMCP (Model Context Protocol) server (`mcp_server.py`) that acts as the bridge. It translates standard tool calls into raw HTTP XML requests to TallyPrime (Port 9000), flattening Tally's messy, nested XML into clean JSON arrays on the fly.
3. **NLP Queries**: Users ask natural language financial questions (e.g., "What are my pending payables under 5000?"). Our `smolagents.CodeAgent` acts as the NLP orchestrator. Instead of hallucinating math or crashing from token limits, it writes an executable Python script that passes DuckDB SQL filters directly into our PyArrow memory buffer to calculate exact results.

### 📋 Core Requirements & Deadlines
1. **Strict 14-Day Deadline**: We are 14 days away from the final live presentation demo. No massive architectural rewrites are allowed.
2. **100% On-Premise**: All execution must remain local. No cloud APIs.
3. **Strict Scope (6 Tools Max)**: We currently have 4 MCP tools working perfectly (`get_bills_payable`, `get_bills_receivable`, `get_ledger_outstandings`, `get_group_outstandings`). We are going to add exactly 2 more tools: `get_trial_balance` and `get_stock_summary`. After that, we freeze the architecture.
4. **100% Accuracy Goal**: We have a live regression test suite (`batch_regression_test.py`) with 390 high-confidence queries. Once the 6 tools are built, our sole mission is refining the "Prompt Handcuffs" in `agent.py` until all 390 queries pass with 100% accuracy.
5. **Productization**: We need to show this as a finished **Product** in 14 days. Right now it runs in the terminal. After we hit 100% regression accuracy, we need your help wrapping this backend into a sleek web-based Chat UI (like Streamlit or Gradio) so business users can interact with it during the live demo.

### 🛑 CRITICAL RECENT FIXES (DO NOT REVERT)
1. **Dependency Pinning**: The `mcp` library released v2.0.0 which removes `mcp.server.fastmcp`. We MUST keep `mcp>=1.0,<2` pinned in `requirements.txt`. Do not upgrade to MCP v2.
2. **NO JSON DSL**: An external agent recently proposed translating natural language into a "JSON DSL". **IGNORE THIS.** We DO NOT use JSON DSLs. Our architecture strictly uses `smolagents.CodeAgent` to write executable Python scripts. Do not attempt to rewrite `agent.py` into a standard JSON tool-calling loop.

### 📚 Knowledge Base Verification
Before we write any code, please review the following files:
* Please read `@chat.md` to understand the A-Z project history, tech stack, and engineering decisions.
* Please read `@v2_architecture_master_presentation.md` for the component flow diagram.
* Please read `@agent.py` to see how the Prompt "Handcuffs" force the LLM to generate secure DuckDB SQL.
* Please confirm you have read `@.cursorrules` and understand the strict rules regarding the DuckDB `On Account` safeguard, negative amounts, and PyArrow memory limits.

If you understand the architecture, the 6-tool scope, and the 14-day deadline, please reply with "Acknowledged" and let's begin implementing `get_trial_balance` in `mcp_server.py`.
