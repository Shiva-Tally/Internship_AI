# Internship_AI — Tally Offline Edge MCP Server

Offline MCP server that translates natural-language questions into read-only TallyPrime
reports. Pipeline: NL query -> local LLM (Qwen2.5-3B GGUF via `llama-cpp-python`) -> JSON DSL
-> guardrails validation + fuzzy grounding against a SQLite Chart-of-Accounts cache
-> Tally XML over HTTP (port 9000) -> Markdown. See `pipeline_overview.md` and `walkthrough.md`.

## Cursor Cloud specific instructions

### Environment
- Python 3.12. Dependencies live in a project-local virtualenv at `.venv` (the startup update
  script creates it and installs `requirements.txt`). Activate with `. .venv/bin/activate` or
  call binaries directly, e.g. `.venv/bin/python`.
- `llama-cpp-python==0.2.90` compiles from source (needs `cmake`/`gcc`, both preinstalled). The
  first build takes a couple of minutes; afterwards it is cached in `.venv` and reinstalls are
  instant. It was built with `CMAKE_ARGS="-DGGML_NATIVE=OFF"` for portability.
- `mcp` MUST stay on the 1.x line (`mcp>=1.0,<2`). `mcp` 2.0.0 removed `mcp.server.fastmcp`,
  which `src/mcp_server.py` imports, so 2.x breaks the server. `requirements.txt` is pinned and
  the update script re-asserts this.

### LLM model (required for LLM features, ~2.1 GB, git-ignored)
- The GGUF model lives at `models/qwen2.5-3b-instruct-q4_k_m.gguf` and is NOT committed
  (git-ignored, >100 MB). It is downloaded once with `python src/download_model.py` and persists
  in the VM snapshot, so it is intentionally NOT part of the startup update script (that script
  re-downloads unconditionally and is slow/brittle). If the file is missing, re-run
  `python src/download_model.py`.
- Without the model, the server still boots and tests still pass, but any LLM translation tool
  (`query_tally_natural_language`, `terminal_chat.py`) raises a "model not loaded" error.

### What can and cannot run here
- TallyPrime is Windows-only software that the connector reaches over `http://127.0.0.1:9000`.
  There is no Tally instance on Linux, so the final "execute against live Tally" step of
  `query_tally_natural_language` cannot be exercised end-to-end here. Everything upstream is
  fully runnable offline: LLM NL->DSL translation, guardrails allow-listing, and fuzzy entity
  grounding against the pre-populated `db/coa_cache.db` (ships with 3499 ledgers / 10988 items).
- `src/tray_runner.py` is a Windows system-tray app (`pystray`) needing a display; it is not
  meant to run in this headless environment.

### Common commands (from repo root, venv active)
- Tests: `python -m pytest tests/` (4 tests, no model/Tally needed).
- MCP server (stdio transport): `python src/mcp_server.py`.
- Interactive terminal chat: `python src/terminal_chat.py` (needs the model; `/json <query>`
  prints just the translated DSL).
