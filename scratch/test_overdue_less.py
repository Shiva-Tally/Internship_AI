import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, startup

startup()
dsl1 = query_local_llm("What’s the total overdue payable beyond 30 days?")
dsl2 = query_local_llm("What’s the total overdue payable less than 30 days?")
print("Beyond 30:")
print(json.dumps(dsl1, indent=2))
print("Less than 30:")
print(json.dumps(dsl2, indent=2))
