"""
Offline proxy for the 390-query live regression suite.

Runs the REAL production pipeline (src/orchestrator.py: prompt handcuffs ->
smolagents CodeAgent -> MCP stdio -> XML parser -> DuckDB) against:
  - a stand-in LLM served by llama-server on --api-base (default localhost:8000)
  - the fixture-backed mock Tally MCP server (scratch/mock_tally_server.py)

Adds failure forensics on top of batch_regression_test.py: per-query
Answer_Type classification, generated code capture, and step errors.

Usage:
  python scratch/run_regression_proxy.py --n 30            # stratified subset
  python scratch/run_regression_proxy.py --all             # full 390
"""
import os
import sys
import time
import argparse
import logging
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from src.orchestrator import TallyAgentBackend

logging.basicConfig(level=logging.WARNING)


def extract_code_and_errors(agent):
    """Pulls generated code snippets and step errors out of smolagents memory (version tolerant)."""
    codes, errors = [], []
    try:
        for step in agent.memory.steps:
            code = getattr(step, "code_action", None)
            if not code:
                for tc in (getattr(step, "tool_calls", None) or []):
                    args = getattr(tc, "arguments", None)
                    if isinstance(args, str):
                        code = args
            if code:
                codes.append(str(code))
            err = getattr(step, "error", None)
            if err:
                errors.append(str(err))
    except Exception as e:
        errors.append(f"memory-introspection-failed: {e}")
    return "\n\n# --- next step ---\n\n".join(codes), " | ".join(errors)


def classify(answer: str) -> str:
    a = answer or ""
    if "Execution Error" in a:
        return "EXCEPTION"
    if "Analytical Report" in a or "Trial Balance Report" in a or "Stock Summary Report" in a or "Data Report" in a:
        return "REPORT"
    if "No pending bills found" in a:
        return "EMPTY"
    return "DERAILED"


def main(args):
    df = pd.read_excel(os.path.join(ROOT, "queries_analyzed.xlsx"))
    high_conf = df[df["Confidence"] == "95%"].copy()

    if not args.all:
        # Stratified sample: proportional per category, fixed seed
        frac = args.n / len(high_conf)
        sampled = high_conf.groupby("Category", group_keys=False).apply(
            lambda g: g.sample(n=max(1, round(len(g) * frac)), random_state=args.seed)
        )
        high_conf = df.loc[sampled.index.unique()]

    print(f"Running {len(high_conf)} queries against {args.api_base}")

    backend = TallyAgentBackend(
        api_base=args.api_base,
        use_mock_tally=True,
        max_steps=args.max_steps,
        temperature=0.0,
    )
    print(f"Mock MCP backend ready. Tools: {backend.tool_names}")
    print(f"Intent router active: {backend.router is not None}")

    records = []
    for i, (idx, row) in enumerate(high_conf.iterrows(), 1):
        user_input = str(row["Query"])
        category = str(row.get("Category", "General"))

        t0 = time.time()
        status = "SUCCESS"
        error_msg = ""
        try:
            actual_output = backend.ask(user_input)
        except Exception as e:
            status = "FAILED"
            error_msg = str(e)
            actual_output = f"Execution Error: {e}"
        seconds = round(time.time() - t0, 1)

        code, step_errors = extract_code_and_errors(backend.agent)
        answer_type = classify(actual_output)
        print(f"[{i}/{len(high_conf)}] {status}/{answer_type} ({seconds}s) :: {user_input[:70]}")

        records.append({
            "Index": idx,
            "Query": user_input,
            "Category": category,
            "Regression_Status": status,
            "Answer_Type": answer_type,
            "Seconds": seconds,
            "Actual_Output": actual_output[:3000],
            "Error_Details": error_msg[:1500],
            "Step_Errors": step_errors[:1500],
            "Generated_Code": code[:3000],
        })

        if i % 5 == 0:
            pd.DataFrame(records).to_excel(args.out, index=False)

    out_df = pd.DataFrame(records)
    out_df.to_excel(args.out, index=False)
    print("\n=== SUMMARY ===")
    print(out_df.groupby(["Category", "Answer_Type"]).size().unstack(fill_value=0))
    print(f"\nSaved to {args.out}")
    backend.shutdown()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=30, help="stratified subset size")
    p.add_argument("--all", action="store_true", help="run all 390 queries")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--api-base", default="http://127.0.0.1:8000/v1")
    p.add_argument("--out", default="scratch/regression_proxy_results.xlsx")
    p.add_argument("--max-steps", type=int, default=4)
    args = p.parse_args()
    main(args)
