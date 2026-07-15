import os
import sys
import json
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import query_local_llm, startup

startup()
dsl = query_local_llm("Identify the top 5 parties to whom the payment is pending for feb 2025")
print(json.dumps(dsl, indent=2))
