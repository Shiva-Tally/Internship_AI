import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import apply_dsl_operations

records = [
    {"BILLREF": "MCPMPL/116/16-17", "BILLCL": "602155.00"},
    {"BILLREF": "767/16-17", "BILLCL": "14642.00"},
    {"BILLREF": "MODI/20-21/270", "BILLCL": "1.00"}
]
dsl = {
  "filters": [
    {"field": "Amount", "operator": ">", "value": "1L"}
  ]
}

print(apply_dsl_operations(records, dsl))
