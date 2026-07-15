from rapidfuzz import process, fuzz

keys = ['BILLDATE', 'BILLREF', 'BILLPARTY', 'BILLCL', 'BILLDUE', 'BILLOVERDUE']

def match_field(f_name: str) -> str:
    f_lower = f_name.lower()
    # Hardcoded synonym map for common Tally XML fields
    synonyms = {
        "amount": ["BILLCL", "AMOUNT", "CLOSINGBALANCE", "CLOSINGVAL"],
        "date": ["BILLDATE", "DATE"],
        "due date": ["BILLDUE", "DUEDATE"],
        "bill": ["BILLREF", "VOUCHERNUMBER"],
        "party": ["BILLPARTY", "PARTYLEDGERNAME"]
    }
    
    # Check synonyms first
    for syn_key, mapped_tags in synonyms.items():
        if syn_key in f_lower:
            for tag in mapped_tags:
                if tag in keys:
                    return tag
                    
    match = process.extractOne(f_name, keys, scorer=fuzz.token_set_ratio)
    return match[0] if match and match[1] > 50 else f_name

print("Amount ->", match_field("Amount"))
print("Due Date ->", match_field("Due Date"))
print("Bill Number ->", match_field("Bill Number"))
