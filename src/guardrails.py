import logging
from typing import List, Dict, Any, Tuple
from rapidfuzz import process, utils, fuzz
from src import coa_cache

logger = logging.getLogger("guardrails")

# Allowed read-only Tally reports
ALLOWED_REPORTS = {
    "Ledger Vouchers",
    "Trial Balance",
    "Stock Summary",
    "Day Book",
    "Bills Receivable",
    "Bills Payable",
    "GST Summary",
    "List of Accounts",
    "Ledger Outstandings",
    "Group Outstandings",
    "Sales Register",
    "Purchase Register",
    "Journal Register",
    "Payment Register",
    "Receipt Register",
    "Contra Register",
    "Debit Note Register",
    "Credit Note Register",
    "Dashboard"
}

class SecurityValidationError(Exception):
    """Raised when a query violates safety boundary rules."""
    pass

class EntityResolutionError(Exception):
    """Raised when a referenced entity (ledger/item) cannot be resolved or is ambiguous."""
    def __init__(self, message: str, suggestions: List[str] = None):
        super().__init__(message)
        self.suggestions = suggestions or []

def resolve_entity(name: str, choices: List[str], threshold: float = 75.0, ambiguity_margin: float = 5.0) -> str:
    """
    Performs fuzzy matching on a target name against a list of valid choices.
    Uses token_set_ratio to handle subsets (e.g. "HDFC bank" -> "HDFC Bank Account") 
    while preventing false positive matches on generic overlapping words (like "Account").
    Detects ambiguity when multiple choices are close matches and raises an EntityResolutionError.
    """
    if not name:
        raise ValueError("Entity name to resolve cannot be empty.")
    if not choices:
        raise EntityResolutionError(f"No entities cached in database to match '{name}' against.")
    
    name_clean = name.strip()
    
    # Check for exact case-insensitive match first to bypass fuzzy ambiguity
    name_lower = name_clean.lower()
    for choice in choices:
        if choice.strip().lower() == name_lower:
            logger.info(f"Resolved exact entity match: '{name}' -> '{choice}'")
            return choice

    # Extract top 2 matches to check for ambiguity/near-ties
    top_matches = process.extract(
        name_clean,
        choices,
        processor=utils.default_process,
        scorer=fuzz.token_set_ratio,
        limit=2
    )
    
    if not top_matches:
        raise EntityResolutionError(
            f"Could not resolve entity '{name}' to a valid name in Tally's Chart of Accounts."
        )
        
    # Filter matches that cross the threshold
    valid_matches = [m for m in top_matches if m[1] >= threshold]
    
    if not valid_matches:
        # None crossed the threshold, return top 3 general matches as suggestions
        all_suggestions = process.extract(
            name_clean,
            choices,
            processor=utils.default_process,
            scorer=fuzz.token_set_ratio,
            limit=3
        )
        suggestions = [m[0] for m in all_suggestions] if all_suggestions else []
        raise EntityResolutionError(
            f"Could not resolve entity '{name}' to a valid name in Tally's Chart of Accounts.",
            suggestions=suggestions
        )
        
    if len(valid_matches) == 1:
        matched_name, score, _ = valid_matches[0]
        logger.info(f"Resolved entity '{name}' -> '{matched_name}' with score {score:.1f}%")
        return matched_name
        
    # Both crossed the threshold, check if they are too close (ambiguous)
    first_match, first_score, _ = valid_matches[0]
    second_match, second_score, _ = valid_matches[1]
    
    # If the score gap is smaller than the ambiguity margin, we raise an ambiguity error
    if (first_score - second_score) < ambiguity_margin:
        suggestions = [first_match, second_match]
        logger.warning(f"Ambiguity detected between '{first_match}' ({first_score:.1f}%) and '{second_match}' ({second_score:.1f}%) for input '{name}'")
        raise EntityResolutionError(
            f"Ambiguous query. Multiple matches found for '{name}': '{first_match}' and '{second_match}'. Please clarify.",
            suggestions=suggestions
        )
        
    logger.info(f"Resolved entity '{name}' -> '{first_match}' with score {first_score:.1f}% (beat second best '{second_match}' with score {second_score:.1f}%)")
    return first_match

def validate_and_ground_query(query_dsl: Dict[str, Any], db_path: str = coa_cache.DEFAULT_DB_PATH) -> Dict[str, Any]:
    """
    Validates the query DSL structure against safety boundaries and resolves
    any ledger or stock item names using the local SQLite cache.
    """
    report = query_dsl.get("report")
    if not report:
        raise SecurityValidationError("Missing required query property: 'report'")
        
    if report not in ALLOWED_REPORTS:
        raise SecurityValidationError(
            f"Unauthorized report request: '{report}'. Only read-only data exports are allowed."
        )
        
    grounded_dsl = query_dsl.copy()
    
    # 1. Resolve Ledger Name if present
    if "ledger_name" in query_dsl and query_dsl["ledger_name"]:
        raw_ledger = query_dsl["ledger_name"]
        valid_ledgers = coa_cache.get_all_ledgers(db_path)
        resolved_ledger = resolve_entity(raw_ledger, valid_ledgers)
        grounded_dsl["ledger_name"] = resolved_ledger
        
    # 2. Resolve Stock Item if present
    if "item_name" in query_dsl and query_dsl["item_name"]:
        raw_item = query_dsl["item_name"]
        valid_items = coa_cache.get_all_stock_items(db_path)
        resolved_item = resolve_entity(raw_item, valid_items)
        grounded_dsl["item_name"] = resolved_item
        
    # 3. Resolve Group if present
    if "group_name" in query_dsl and query_dsl["group_name"]:
        raw_group = query_dsl["group_name"]
        valid_groups = coa_cache.get_all_groups(db_path)
        resolved_group = resolve_entity(raw_group, valid_groups)
        grounded_dsl["group_name"] = resolved_group
        
    return grounded_dsl
