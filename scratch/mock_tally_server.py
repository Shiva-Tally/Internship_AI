"""
Runs the REAL FastMCP server (src/mcp_server.py) with the Tally HTTP layer
swapped for deterministic XML fixtures (scratch/mock_tally_data.py).

Lets the full agent pipeline (MCP stdio -> XML parser -> DuckDB) run on
machines without a live TallyPrime instance.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scratch"))

from src import tally_connector
import mock_tally_data

tally_connector.execute_read_only_report = mock_tally_data.build_report

from src import mcp_server

if __name__ == "__main__":
    mcp_server.logger.info("Starting MOCK Tally Agentic API (fixture-backed MCP Server)...")
    mcp_server.mcp.run()
