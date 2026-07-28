import asyncio
import sys
import os
sys.path.append(os.path.join(os.getcwd(), 'src'))
from agent import StdioServerParameters, stdio_client, ClientSession, MCPToolWrapper

async def main():
    server_params = StdioServerParameters(command='python', args=['src/mcp_server.py'])
    async with stdio_client(server_params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            t = next(x for x in tools.tools if x.name == 'get_bills_payable')
            wrap = MCPToolWrapper(t, s, asyncio.get_running_loop())
            res = wrap.forward({})
            
            print(f"Type: {type(res)}")
            if isinstance(res, list):
                print(f"List length: {len(res)}")
            elif isinstance(res, str):
                print(f"String length: {len(res)}")
                print(f"Content: {res[:500]}")

# Run in an executor to avoid the asyncio nested loop issues
import threading
def run_in_thread():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(main())
    loop.close()

t = threading.Thread(target=run_in_thread)
t.start()
t.join()
