import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import format_xml_response_to_markdown, compile_dsl_to_tally, startup
from src.tally_connector import execute_read_only_report

startup()
dsl = {
  "report": "Bills Receivable",
  "ledger_name": "Aquatech System",
  "from_date": "20240401",
  "to_date": "20260331"
}
report_name, static_vars = compile_dsl_to_tally(dsl)
print("Requesting:", report_name, "with", static_vars)
raw_xml = execute_read_only_report(9000, report_name, static_vars)
print("Response XML Length:", len(raw_xml))
if len(raw_xml) > 100:
    print(raw_xml[:500])
