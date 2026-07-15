import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, startup

startup()
dsl = query_local_llm("For Aquatech system, how many overdue bills are available till date and what is the total value of it")
print(json.dumps(dsl, indent=2))
