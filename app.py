"""
Tally Offline Edge - Web Chat UI (Streamlit).

A business-user-friendly front-end over the exact same backend the terminal
client and regression suites use (src/orchestrator.py). 100% local:
  - LLM:   llama.cpp server on localhost:8000
  - Data:  TallyPrime on localhost:9000 via the FastMCP server
  - Math:  DuckDB + PyArrow in-memory SQL

Run with:  streamlit run app.py
"""
import os
import sys
import time

import httpx
import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.append(ROOT)

from src.orchestrator import TallyAgentBackend, DEFAULT_API_BASE

st.set_page_config(
    page_title="Tally Offline Edge AI",
    page_icon="📊",
    layout="centered",
    initial_sidebar_state="expanded",
)

EXAMPLE_QUERIES = [
    "What is my total outstanding payable amount?",
    "Show me receivables overdue beyond 30 days",
    "Show me all pending bills under 5000",
    "Show me the trial balance",
    "What is my total stock value?",
]


@st.cache_resource(show_spinner=False)
def get_backend(api_base: str, use_mock: bool) -> TallyAgentBackend:
    return TallyAgentBackend(api_base=api_base, use_mock_tally=use_mock)


def llm_server_online(api_base: str) -> bool:
    try:
        r = httpx.get(f"{api_base.rstrip('/')}/models", timeout=3.0)
        return r.status_code == 200
    except Exception:
        return False


def tally_online(port: int = 9000) -> bool:
    try:
        httpx.get(f"http://127.0.0.1:{port}", timeout=2.0)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("📊 Tally Offline Edge")
    st.caption("Private, on-premise AI for TallyPrime. No cloud. No API keys. Your data never leaves this machine.")

    st.divider()
    st.subheader("Connection")
    api_base = st.text_input("Local LLM endpoint", value=DEFAULT_API_BASE,
                             help="OpenAI-compatible endpoint of your local llama.cpp server.")
    use_mock = st.toggle("Demo mode (mock Tally data)", value=False,
                         help="Use deterministic fixture data instead of live TallyPrime on port 9000. "
                              "Useful for demos without a running Tally instance.")

    llm_ok = llm_server_online(api_base)
    st.markdown(f"{'🟢' if llm_ok else '🔴'} **LLM server** — {'online' if llm_ok else 'offline'}")
    if not llm_ok:
        st.warning("Start your local model first:\n\n`python -m llama_cpp.server --model tally-qwen-3b-custom.gguf --port 8000`")

    tally_ok = True
    if not use_mock:
        tally_ok = tally_online()
        st.markdown(f"{'🟢' if tally_ok else '🔴'} **TallyPrime (port 9000)** — {'online' if tally_ok else 'offline'}")
        if not tally_ok:
            st.warning("TallyPrime is not reachable on port 9000. Open your company in Tally "
                       "(with the HTTP gateway enabled) or switch on Demo mode above.")

    backend = None
    backend_error = None
    if llm_ok and (use_mock or tally_ok):
        try:
            with st.spinner("Connecting to Tally MCP server..."):
                backend = get_backend(api_base, use_mock)
            st.markdown(f"🟢 **MCP server** — {len(backend.tool_names)} tools "
                        f"({'mock data' if use_mock else 'live Tally, port 9000'})")
            st.markdown(f"{'🟢' if backend.ledgers else '🟡'} **Ledger cache** — {len(backend.ledgers):,} ledgers")
        except Exception as e:
            backend_error = str(e)
            st.markdown("🔴 **MCP server** — failed")
            st.error(backend_error)

    st.divider()
    st.subheader("Try asking")
    for q in EXAMPLE_QUERIES:
        if st.button(q, use_container_width=True, disabled=backend is None):
            st.session_state.pending_query = q

    st.divider()
    if st.button("🗑️ Clear conversation", use_container_width=True):
        st.session_state.messages = []
        st.rerun()


# ---------------------------------------------------------------- main chat
st.title("💬 Ask your books anything")
st.caption("Natural language → secure DuckDB SQL → exact answers from TallyPrime. "
           "Powered by a local 3B LLM and a 6-tool MCP server.")

if "messages" not in st.session_state:
    st.session_state.messages = []

for i, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("csv"):
            st.download_button(
                "⬇️ Download full report (CSV)",
                data=msg["csv"],
                file_name="analytical_report.csv",
                mime="text/csv",
                key=f"csv_{i}",
            )
        if msg.get("elapsed"):
            st.caption(f"Answered in {msg['elapsed']:.1f}s — fully offline")

prompt = st.chat_input(
    "e.g. What are my pending payables under 5000?",
    disabled=backend is None,
)
if not prompt and "pending_query" in st.session_state:
    prompt = st.session_state.pop("pending_query")

if prompt and backend is not None:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        placeholder = st.empty()
        placeholder.markdown("🧠 *Agent is thinking and writing DuckDB SQL...*")
        t0 = time.time()
        csv_bytes = None
        try:
            answer = backend.ask(prompt)
            csv_path = os.path.join(ROOT, "analytical_report.csv")
            if os.path.exists(csv_path) and os.path.getmtime(csv_path) >= t0:
                with open(csv_path, "rb") as f:
                    csv_bytes = f.read()
        except Exception as e:
            answer = f"⚠️ Something went wrong while answering: `{e}`"
        elapsed = time.time() - t0

        placeholder.markdown(answer)
        if csv_bytes:
            st.download_button(
                "⬇️ Download full report (CSV)",
                data=csv_bytes,
                file_name="analytical_report.csv",
                mime="text/csv",
                key=f"csv_new_{len(st.session_state.messages)}",
            )
        st.caption(f"Answered in {elapsed:.1f}s — fully offline")

    st.session_state.messages.append({
        "role": "assistant",
        "content": answer,
        "csv": csv_bytes,
        "elapsed": elapsed,
    })
elif prompt and backend is None:
    st.error("Backend is not connected yet. Check the sidebar status panel.")
