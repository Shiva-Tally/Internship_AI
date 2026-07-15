import httpx
import sys

port = 9000
url = f"http://127.0.0.1:{port}"

# Simple ping payload
ping_payload = "<ENVELOPE><HEADER><TALLYREQUEST>Export Data</TALLYREQUEST></HEADER><BODY><EXPORTDATA><REQUESTDESC><REPORTNAME>List of Accounts</REPORTNAME><STATICVARIABLES><SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT><ACCOUNTTYPE>Groups</ACCOUNTTYPE></STATICVARIABLES></REQUESTDESC></EXPORTDATA></BODY></ENVELOPE>"

print("Diagnosing Tally connection...")
print(f"Sending POST to {url}...")

try:
    response = httpx.post(url, content=ping_payload.encode("utf-8"), timeout=5.0)
    print(f"HTTP Status Code: {response.status_code}")
    print("Response headers:")
    for k, v in response.headers.items():
        print(f"  {k}: {v}")
    
    body = response.text
    print("\nResponse Body (first 500 chars):")
    print(body[:500])
    
    if "tallyerror" in body.lower():
        print("\n[WARNING] Tally returned an internal error!")
except httpx.ConnectError as e:
    print(f"\n[ERROR] Connection error: Could not connect to {url}. Is Tally running and is the port correct?")
    print(e)
except httpx.TimeoutException as e:
    print(f"\n[ERROR] Timeout error: Tally did not respond within timeout.")
    print(e)
except Exception as e:
    print(f"\n[ERROR] Unexpected error:")
    print(e)
