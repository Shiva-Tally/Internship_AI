import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import format_xml_response_to_markdown, compile_dsl_to_tally, startup
from src.tally_connector import execute_read_only_report

startup()
dsl = {
  "report": "Bills Receivable",
  "filters": [
    {
      "field": "Amount",
      "operator": ">=",
      "value": "1L"
    }
  ],
  "sort_by": "Due Date",
  "sort_order": "Ascending",
  "limit": 10
}
report_name, static_vars = compile_dsl_to_tally(dsl)
raw_xml = execute_read_only_report(9000, report_name, static_vars)
md_report = format_xml_response_to_markdown(report_name, raw_xml, dsl)
with open("scratch/md_report_debug.md", "w", encoding="utf-8") as f:
    f.write(md_report)
print("Saved to scratch/md_report_debug.md")
