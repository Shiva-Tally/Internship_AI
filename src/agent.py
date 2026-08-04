"""
Terminal chat client for the Tally Offline Edge agent.

All orchestration logic (prompt handcuffs, MCP tool bridging, the DuckDB
generate_analytical_report tool, agent assembly) lives in src/orchestrator.py -
the single source of truth shared with the Streamlit UI (app.py) and the
regression suites. This file is only the terminal front-end.

Architecture (unchanged): smolagents.CodeAgent writes a Python script that
fetches data via FastMCP and filters it with DuckDB SQL over PyArrow buffers.
"""
import os
import sys
import logging

# Add current workspace directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Re-exported for backwards compatibility (test_mcp.py and older scripts import these from here)
from mcp import ClientSession, StdioServerParameters  # noqa: F401
from mcp.client.stdio import stdio_client  # noqa: F401
from src.orchestrator import (  # noqa: F401
    MCPToolWrapper,
    TallyRecords,
    TallyAgentBackend,
    build_context,
    make_report_tool,
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


def main():
    # The user must run `python -m llama_cpp.server --model tally-qwen.gguf` (or
    # llama-server) to expose the local OpenAI-compatible endpoint on port 8000.
    logger.info("Initializing Orchestrator LLM Connection (Looking for localhost:8000)...")
    logger.info("Spawning MCP Server as STDIO subprocess...")
    try:
        backend = TallyAgentBackend()
    except Exception as e:
        logger.error(f"Failed to start Orchestrator Agent: {e}")
        logger.error("Did you remember to start the LLM server? Run: python -m llama_cpp.server --model path/to/model.gguf")
        return

    print("\n" + "=" * 60)
    print("  V2 ORCHESTRATOR AGENT READY (Code Interpreter Enabled)")
    print(f"  Tools: {', '.join(backend.tool_names)}")
    print("=" * 60)

    while True:
        try:
            user_input = input("\nYou: ")
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.strip().lower() in ['exit', 'quit']:
            break
        if not user_input.strip():
            continue

        try:
            print("\nAgent is thinking and writing code...")
            response = backend.ask(user_input)
            print(f"\n========================================")
            print(response)
            print(f"========================================")
        except Exception as e:
            print(f"Error: {e}")

    backend.shutdown()
    print("\nGoodbye!")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nGoodbye!")
