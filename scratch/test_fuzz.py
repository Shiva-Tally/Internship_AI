from rapidfuzz import process, fuzz
print(fuzz.token_set_ratio("Overdue Days", "BILLOVERDUE"))
print(fuzz.token_set_ratio("Due Date", "BILLDUE"))
