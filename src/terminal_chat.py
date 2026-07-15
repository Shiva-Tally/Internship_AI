import os
import sys

# Add current workspace directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.mcp_server import query_tally_natural_language, startup

def main():
    print("=" * 60)
    print("        TALLY OFFLINE AI ASSISTANT (TERMINAL MODE)        ")
    print("=" * 60)
    print("\nInitializing cache and loading embedded AI model...")
    
    # Initialize DB and load LLM directly
    startup()
    
    print("\nSystem is READY! (Type 'exit' or 'quit' to close)")
    print("-" * 60)
    
    while True:
        try:
            user_input = input("\nYou: ")
            if user_input.strip().lower() in ['exit', 'quit']:
                print("Goodbye!")
                break
                
            if not user_input.strip():
                continue
                
            if user_input.strip().startswith('/json '):
                actual_query = user_input.strip()[6:]
                print(f"\nTranslating '{actual_query}' to JSON DSL...")
                try:
                    from src.mcp_server import get_dynamic_coa_context, query_local_llm
                    import json
                    coa_context = get_dynamic_coa_context(actual_query)
                    dsl_query = query_local_llm(actual_query, coa_context=coa_context)
                    print("\n" + "=" * 40)
                    print("Generated JSON DSL:")
                    print("=" * 40)
                    print(json.dumps(dsl_query, indent=2))
                    print("-" * 60)
                except Exception as ex:
                    print(f"\nError generating JSON DSL: {ex}")
                continue
                
            print("\nThinking...")
            # Query the Tally MCP function directly in Python
            response = query_tally_natural_language(user_input, port=9000)
            
            print("\n" + "=" * 40)
            print("AI Response:")
            print("=" * 40)
            print(response)
            print("-" * 60)
            
        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except Exception as e:
            print(f"\nError: {e}")

if __name__ == "__main__":
    main()
