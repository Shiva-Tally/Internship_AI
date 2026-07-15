import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.guardrails import resolve_entity
from src.mcp_server import compile_dsl_to_tally
from src.tally_connector import execute_read_only_report

ledgers = ["Aquatech System", "Grauer & Weil (I) Ltd", "Porter (Transport)"]
resolved = resolve_entity("Aquatech", ledgers)
print("Resolved to:", resolved)

dsl = {
  "report": "Ledger Outstandings",
  "ledger_name": resolved
}
report, static_vars = compile_dsl_to_tally(dsl)
print("Static Vars:", static_vars)

xml = execute_read_only_report(9000, report, static_vars)
if "Grauer" in xml:
    print("WARNING: OTHER PARTIES INCLUDED!")
else:
    print("SUCCESS: Only Aquatech bills included.")
