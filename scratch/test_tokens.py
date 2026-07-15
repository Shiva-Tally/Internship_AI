import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.mcp_server import LLM_INSTANCE, check_llm_loaded

check_llm_loaded()
long_text = "A" * 1500
user_content = f"Report Data (Markdown Table):\n{long_text}"
try:
    response = LLM_INSTANCE.create_chat_completion(
        messages=[
            {"role": "system", "content": "Keep it exactly one sentence."},
            {"role": "user", "content": user_content}
        ]
    )
    print("Success")
except Exception as e:
    print(f"Error: {e}")
