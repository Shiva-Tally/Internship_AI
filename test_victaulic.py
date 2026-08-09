import sys
sys.path.append('src')
from mcp_server import get_stock_item_monthly_summary
import json

res = get_stock_item_monthly_summary('2"X200mm Victaulic Groove at One End (PVC Clear Pipe)')
print(json.dumps(res, indent=2))
