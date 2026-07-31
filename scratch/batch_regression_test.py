"""
Live 390-query regression suite.

Runs every 95%-confidence query from queries_analyzed.xlsx through the REAL
production pipeline (src/orchestrator.py: prompt handcuffs -> smolagents
CodeAgent -> FastMCP -> DuckDB) against:
  - the local LLM server on localhost:8000 (llama_cpp.server or llama-server)
  - live TallyPrime on port 9000 (default), or the fixture-backed mock Tally
    (--mock) when Tally is unavailable.

Results are checkpointed to regression_results_95.xlsx every 10 queries and
successful queries are skipped on re-runs (resume capability).
"""
import os
import sys
import time
import argparse
import logging
import pandas as pd

# Reconfigure stdout to UTF-8 to prevent Windows charmap encoding errors (e.g. Rupee symbol)
sys.stdout.reconfigure(encoding='utf-8')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.append(ROOT)
sys.path.append(os.path.join(ROOT, 'src'))

from src.orchestrator import TallyAgentBackend

logging.basicConfig(level=logging.WARNING)


def run_batch_regression(args):
    excel_path = "queries_analyzed.xlsx"
    df = pd.read_excel(excel_path)
    high_conf = df[df["Confidence"] == "95%"].copy()

    print(f"Loaded {len(high_conf)} queries for live regression testing.")

    backend = TallyAgentBackend(
        api_base=args.api_base,
        use_mock_tally=args.mock,
        max_steps=args.max_steps,
    )
    print(f"Backend ready. Tools: {backend.tool_names}")
    print(f"Intent router active: {backend.router is not None}")

    output_excel_path = args.out

    # Resume capability: load already completed SUCCESSFUL queries if Excel exists
    output_records = []
    completed_queries = set()
    if os.path.exists(output_excel_path):
        try:
            prev_df = pd.read_excel(output_excel_path)
            success_df = prev_df[prev_df["Regression_Status"] == "SUCCESS"]
            output_records = success_df.to_dict('records')
            completed_queries = set(success_df["Query"].astype(str).tolist())
            print(f"Resuming from checkpoint! {len(completed_queries)} SUCCESSFUL queries cached.")
        except Exception as e:
            print(f"Could not load checkpoint: {e}")

    total_q = len(high_conf)
    print(f"Beginning execution of {total_q} queries...\n")

    for idx, row in high_conf.iterrows():
        user_input = str(row["Query"])
        category = str(row.get("Category", "General"))

        if user_input in completed_queries:
            continue

        print(f"[{len(output_records)+1}/{total_q}] Testing Query: '{user_input}'...")

        status = "SUCCESS"
        actual_output = ""
        error_msg = ""
        t0 = time.time()

        try:
            actual_output = backend.ask(user_input)
        except Exception as e:
            status = "FAILED"
            error_msg = str(e)
            actual_output = f"Execution Error: {e}"

        output_records.append({
            "Index": idx,
            "Query": user_input,
            "Category": category,
            "Regression_Status": status,
            "Seconds": round(time.time() - t0, 1),
            "Actual_Output": actual_output,
            "Error_Details": error_msg
        })

        # Save progress every 10 queries
        if len(output_records) % 10 == 0:
            pd.DataFrame(output_records).to_excel(output_excel_path, index=False)
            print(f" Saved progress: {len(output_records)} / {total_q} queries completed.")

    # Save final results
    res_df = pd.DataFrame(output_records)
    res_df.to_excel(output_excel_path, index=False)
    print(f"\nLive Regression Testing Completed! Saved to '{output_excel_path}'.")
    backend.shutdown()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--api-base", default="http://localhost:8000/v1", help="local LLM OpenAI-compatible endpoint")
    p.add_argument("--mock", action="store_true", help="use the fixture-backed mock Tally instead of live TallyPrime")
    p.add_argument("--max-steps", type=int, default=6)
    p.add_argument("--out", default="regression_results_95.xlsx")
    args = p.parse_args()
    run_batch_regression(args)
