import os
import sys
import json
import random
import pandas as pd
from tqdm import tqdm

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import startup, query_local_llm

CSV_PATH = "combined_accounting_queries.csv"
OUTPUT_JSONL = "tally_sft_training_data_local.jsonl"
SAMPLE_SIZE_PER_CATEGORY = 6
TOTAL_TARGET = 500

def main():
    print("Initializing Local Tally LLM Engine...")
    startup()  # Loads the local Qwen-3B model into memory
    
    print(f"\nLoading dataset from {CSV_PATH}...")
    try:
        df = pd.read_csv(CSV_PATH)
    except Exception as e:
        print(f"Failed to load CSV: {e}")
        return
        
    print(f"Total rows found: {len(df)}")
    
    # 1. STRATIFIED SAMPLING
    # We want a diverse mix of categories so the AI learns the underlying patterns, not just one type of query
    print("Performing stratified sampling to extract the 'Golden 500'...")
    df_sample = df.groupby('Category', group_keys=False).apply(lambda x: x.sample(min(len(x), SAMPLE_SIZE_PER_CATEGORY)))
    
    # If we don't have enough, pad it randomly from the remaining pool
    if len(df_sample) < TOTAL_TARGET:
        remaining = df.drop(df_sample.index)
        needed = TOTAL_TARGET - len(df_sample)
        if needed > 0 and len(remaining) >= needed:
            pad_sample = remaining.sample(n=needed)
            df_sample = pd.concat([df_sample, pad_sample])
            
    df_sample = df_sample.sample(frac=1).reset_index(drop=True)  # Shuffle
    print(f"Extracted {len(df_sample)} highly diverse queries for SFT Training.")
    
    # Create or clear output file
    open(OUTPUT_JSONL, 'w').close()
    
    success_count = 0
    fail_count = 0
    
    print("\nStarting Local Inference Loop (This will take 30-45 minutes)...")
    for index, row in tqdm(df_sample.iterrows(), total=len(df_sample)):
        query_text = str(row.get("Query", ""))
        if not query_text or query_text == "nan":
            continue
            
        try:
            # 2. RUN THROUGH EXISTING PIPELINE (Self-Play)
            # This pushes the query through the local model AND the Python interceptors
            # to produce the perfect ground-truth JSON DSL.
            dsl = query_local_llm(query_text)
            
            # Clean up missing dates to strictly match schemas
            if "from_date" not in dsl: dsl["from_date"] = None
            if "to_date" not in dsl: dsl["to_date"] = None
            if "ledger_name" not in dsl: dsl["ledger_name"] = None
            
            # 3. FORMAT FOR QWEN-2.5 CHAT TEMPLATE
            sft_entry = {
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a TallyPrime JSON DSL translation engine. Output raw JSON only."
                    },
                    {
                        "role": "user",
                        "content": query_text
                    },
                    {
                        "role": "assistant",
                        "content": json.dumps(dsl) # Stringified JSON DSL
                    }
                ]
            }
            
            # 4. APPEND TO FILE
            with open(OUTPUT_JSONL, "a", encoding="utf-8") as f:
                f.write(json.dumps(sft_entry) + "\n")
                
            success_count += 1
            
        except Exception as e:
            fail_count += 1
            print(f"\n[FAILED] Row {index}: {query_text[:50]}... Error: {e}")
            
    print(f"\n======================================")
    print(f"DATASET GENERATION COMPLETE!")
    print(f"Successfully generated: {success_count} rows")
    print(f"Failed: {fail_count} rows")
    print(f"Saved to: {OUTPUT_JSONL}")
    print(f"======================================")

if __name__ == "__main__":
    main()
