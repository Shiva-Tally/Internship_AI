import sys
import os
import duckdb
import pandas as pd

# Add src to path
sys.path.append(os.path.abspath('src'))

from mcp_server import get_bills_receivable

def main():
    print("Fetching data...")
    result = get_bills_receivable()
    
    print("Generating report...")
    df = pd.DataFrame(result)
    
    sql_filter = "strptime(BILLDATE, '%d-%b-%y') >= strptime('1-Apr-24', '%d-%b-%y') AND strptime(BILLDATE, '%d-%b-%y') <= strptime('30-Apr-24', '%d-%b-%y')"
    
    query = f"SELECT * FROM df WHERE {sql_filter}"
    print(f"Executing: {query}")
    
    try:
        filtered_df = duckdb.query(query).to_df()
        print(f"Found {len(filtered_df)} rows")
        print(filtered_df.head(10))
    except Exception as e:
        print(f"DuckDB Error: {e}")

if __name__ == '__main__':
    main()
