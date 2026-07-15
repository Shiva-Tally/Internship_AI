import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, startup

startup()
dsl = query_local_llm("List the parties to whom I need to make the payment this week")
print(json.dumps(dsl, indent=2))
