import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, compile_dsl_to_tally, startup

startup()
dsl = query_local_llm("What’s the total overdue payable beyond 30 days?")
report, mapped_dsl = compile_dsl_to_tally(dsl)
print(json.dumps(dsl, indent=2))
