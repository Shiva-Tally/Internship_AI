import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, startup

startup()
dsl = query_local_llm("Oldest 10 bills pending to pay above 1L")
print(json.dumps(dsl, indent=2))
