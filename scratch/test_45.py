import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, startup, get_dynamic_coa_context

startup()
coa_context = get_dynamic_coa_context("What’s the total overdue payable less than 45 days till 26th Nov 2025?")
dsl = query_local_llm("What’s the total overdue payable less than 45 days till 26th Nov 2025?", coa_context)
print(json.dumps(dsl, indent=2))
