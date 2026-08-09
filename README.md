# Internship_AI — Offline Edge MCP Server for TallyPrime NLP Queries

100% on-premise AI assistant for TallyPrime: a local 3B LLM writes DuckDB SQL,
a FastMCP server bridges Tally's XML gateway (port 9000), and PyArrow/DuckDB
compute exact answers in memory. No cloud, no API keys, no data leaving the machine.

## Setup

```bash
pip install -r requirements.txt
python src/download_model.py        # fetches the 2.1 GB local model (gitignored)
```

Start the local LLM server (OpenAI-compatible endpoint on port 8000):

```bash
python -m llama_cpp.server --model models/qwen2.5-3b-instruct-q4_k_m.gguf --port 8000
```

## Run

| What | Command | Needs Tally? |
| :--- | :--- | :--- |
| **Web Chat UI** (business users) | `streamlit run app.py` | Yes (or use the "Demo mode" toggle) |
| Terminal chat (developers) | `python src/agent.py` | Yes |
| MCP server standalone | `python src/mcp_server.py` | Yes |

## Regression testing (390 high-confidence queries)

```bash
# Full live run against TallyPrime on port 9000 (checkpoints + resume):
python scratch/batch_regression_test.py

# No Tally available? Same suite against deterministic mock fixtures:
python scratch/batch_regression_test.py --mock

# Deep failure forensics (Answer_Type, generated code, step errors) on a subset:
python scratch/run_regression_proxy.py --n 30
python scratch/run_regression_proxy.py --all
```

## Architecture

Single source of truth for the agent pipeline is `src/orchestrator.py`
(prompt handcuffs, MCP tool bridge, DuckDB report tool, thread-safe backend).
The terminal client, Streamlit UI, and both regression suites all import it —
do not copy its logic into other files.

Core docs: `chat.md` (project history), `v2_architecture_master_presentation.md`
(component flow), `.cursorrules` (engineering rules).
