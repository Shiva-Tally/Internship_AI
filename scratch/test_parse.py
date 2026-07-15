import json

def parse_val(v):
    if not isinstance(v, str): return v
    v_clean = v.replace(",", "").upper()
    if v_clean.endswith("L") or v_clean.endswith("LAKH") or v_clean.endswith("LAKHS"):
        try: return float(v_clean.replace("LAKHS", "").replace("LAKH", "").replace("L", "").strip()) * 100000
        except ValueError: pass
    if v_clean.endswith("CR") or v_clean.endswith("CRORE") or v_clean.endswith("CRORES"):
        try: return float(v_clean.replace("CRORES", "").replace("CRORE", "").replace("CR", "").strip()) * 10000000
        except ValueError: pass
        
    try: return float(v_clean)
    except ValueError: return v

print(parse_val("1L"))
print(parse_val("1.5 LAKH"))
print(parse_val("2cr"))
print(parse_val("100,000"))
print(parse_val("CURRENT_DATE"))
