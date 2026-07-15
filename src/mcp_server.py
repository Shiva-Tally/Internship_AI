import os
import json
import logging
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Tuple, Optional
import httpx
from mcp.server.fastmcp import FastMCP
from rapidfuzz import process, fuzz, utils

from src import coa_cache
from src import tally_connector
from src import guardrails

# Default local LLM settings for embedded execution
DEFAULT_MODEL_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "models",
    "qwen2.5-3b-instruct-q4_k_m.gguf"
)
LLM_INSTANCE = None

# Configure logging to stderr to prevent stdio corruption
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("mcp_server")

# Initialize FastMCP Server
mcp = FastMCP("TallyPrime Edge Offline Server")

def startup():
    """Initializes the SQLite database cache and loads the embedded Llama model on startup."""
    logger.info("Starting Tally Edge MCP Server...")
    coa_cache.init_db()
    logger.info("Local SQLite cache database initialized.")
    
    # Setup models directory
    models_dir = os.path.dirname(DEFAULT_MODEL_PATH)
    if not os.path.exists(models_dir):
        os.makedirs(models_dir, exist_ok=True)
        
    global LLM_INSTANCE
    logger.info(f"Checking for embedded GGUF model at {DEFAULT_MODEL_PATH}...")
    if os.path.exists(DEFAULT_MODEL_PATH):
        try:
            from llama_cpp import Llama
            LLM_INSTANCE = Llama(
                model_path=DEFAULT_MODEL_PATH,
                n_ctx=2048,
                n_threads=4,
                verbose=False
            )
            logger.info("Embedded Llama model loaded successfully.")
        except Exception as e:
            logger.error(f"Failed to load embedded Llama model at startup: {e}")
    else:
        logger.warning(
            f"Embedded GGUF model file not found at {DEFAULT_MODEL_PATH}.\n"
            "Model will load on-demand once the GGUF file is downloaded."
        )

# ==============================================================================
# Helper Functions
# ==============================================================================

def get_dynamic_coa_context(user_query: str, db_path: str = coa_cache.DEFAULT_DB_PATH) -> str:
    """
    Scans the user query and finds relevant ledgers, stock items, and groups from the local SQLite cache,
    returning a formatted string of candidates to inject into the LLM system prompt.
    """
    try:
        ledgers = coa_cache.get_all_ledgers(db_path)
        items = coa_cache.get_all_stock_items(db_path)
        groups = coa_cache.get_all_groups(db_path)
    except Exception as e:
        logger.warning(f"Could not read from SQLite cache to build context: {e}")
        return ""

    context_parts = []
    
    # Fuzzy match candidate ledgers
    if ledgers:
        ledger_matches = process.extract(
            user_query, ledgers, scorer=fuzz.token_set_ratio, processor=utils.default_process, limit=5
        )
        good_ledgers = [m[0] for m in ledger_matches if m[1] > 40.0]
        if good_ledgers:
            context_parts.append("Candidate Ledgers in Chart of Accounts:\n" + "\n".join(f"- {name}" for name in good_ledgers))

    # Fuzzy match candidate stock items
    if items:
        item_matches = process.extract(
            user_query, items, scorer=fuzz.token_set_ratio, processor=utils.default_process, limit=5
        )
        good_items = [m[0] for m in item_matches if m[1] > 40.0]
        if good_items:
            context_parts.append("Candidate Stock Items in Chart of Accounts:\n" + "\n".join(f"- {name}" for name in good_items))

    # Fuzzy match candidate groups
    if groups:
        group_matches = process.extract(
            user_query, groups, scorer=fuzz.token_set_ratio, processor=utils.default_process, limit=5
        )
        good_groups = [m[0] for m in group_matches if m[1] > 40.0]
        if good_groups:
            context_parts.append("Candidate Ledger Groups in Chart of Accounts:\n" + "\n".join(f"- {name}" for name in good_groups))

    return "\n\n".join(context_parts)

def check_llm_loaded():
    """Ensures the embedded Llama model is loaded, attempting on-demand load if necessary."""
    global LLM_INSTANCE
    if LLM_INSTANCE is not None:
        return
        
    if not os.path.exists(DEFAULT_MODEL_PATH):
        raise RuntimeError(
            f"Embedded GGUF model file is missing at target path: '{DEFAULT_MODEL_PATH}'.\n"
            "Please download 'qwen2.5-3b-instruct-q4_k_m.gguf' from HuggingFace (e.g. Qwen/Qwen2.5-3B-Instruct-GGUF) "
            "and save it in the 'models/' directory of the project."
        )
        
    try:
        logger.info(f"Loading embedded Llama model on-demand from {DEFAULT_MODEL_PATH}...")
        from llama_cpp import Llama
        LLM_INSTANCE = Llama(
            model_path=DEFAULT_MODEL_PATH,
            n_ctx=2048,
            n_threads=4,
            verbose=False
        )
        logger.info("Embedded Llama model loaded successfully.")
    except Exception as e:
        raise RuntimeError(f"Failed to initialize embedded Llama model: {str(e)}")

def query_local_llm(user_query: str, coa_context: str = "") -> Dict[str, Any]:
    """
    Queries the embedded Llama model to translate the user query into a JSON DSL.
    """
    check_llm_loaded()
    
    system_prompt = (
        "You are an expert Tally ERP Query Translator. "
        "Your task is to translate a user's natural language question into a single, clean JSON query DSL object.\n\n"
        "Allowed values for 'report':\n"
        "- 'Ledger Vouchers' (for transaction details, cash flow, voucher listings, and closing balance of a specific ledger)\n"
        "- 'Trial Balance' (for trial balance summaries)\n"
        "- 'Stock Summary' (for inventory, stock items, stock-in-hand)\n"
        "- 'Day Book' (for all daily transactions)\n"
        "- 'Historical Receipts' (for past collections from customers. Do NOT use this for pending/due bills)\n"
        "- 'Bills Receivable' (all outstanding debts owed to us by customers, pending to receive/collect)\n"
        "- 'Bills Payable' (for outstanding bills we owe to vendors, pending to pay or payments we need to make to parties)\n"
        "- 'GST Summary' (for tax listings)\n"
        "- 'List of Accounts' (to list ledgers, items, or groups)\n"
        "- 'Ledger Outstandings' (Use THIS report ONLY when a SPECIFIC PERSON, COMPANY, or LEDGER NAME is explicitly provided in the query)\n"
        "- 'Group Outstandings' (outstanding bills for a ledger group)\n"
        "- 'Sales Register' (monthly summary of sales vouchers)\n"
        "- 'Purchase Register' (monthly summary of purchase vouchers)\n"
        "- 'Journal Register' (monthly summary of journal entries)\n"
        "- 'Historical Payments' (historical monthly summary of payments ALREADY MADE. Do NOT use this for pending/need to pay queries)\n"
        "- 'Historical Receipts' (historical monthly summary of receipts ALREADY COLLECTED. Do NOT use this for pending queries)\n"
        "- 'Contra Register' (monthly summary of bank deposits/withdrawals)\n"
        "- 'Debit Note Register' (purchase returns)\n"
        "- 'Credit Note Register' (sales returns)\n"
        "- 'Dashboard' (for general dashboard summary/financial ratios)\n\n"
        "Allowed properties in JSON:\n"
        "- 'report': (string, required) one of the values above.\n"
        "- 'ledger_name': (string, optional) name of the specific account/ledger mentioned. Do NOT extract generic words like 'Payable', 'Receivable', 'Vendor', or 'Customer' as ledger names.\n"
        "- 'item_name': (string, optional) name of the specific stock item mentioned.\n"
        "- 'group_name': (string, optional) name of the ledger group mentioned.\n"
        "- 'from_date': (string, optional, format YYYYMMDD) start of date range.\n"
        "- 'to_date': (string, optional, format YYYYMMDD) end of date range.\n"
        "- 'filters': (list of objects, optional) for conditions like 'amount > 1L'. Each object must have 'field' (e.g. 'Amount', 'Date'), 'operator' ('>', '<', '>=', '<=', '=='), and 'value' (numeric or string).\n"
        "- 'sort_by': (string, optional) field to sort by (e.g., 'Amount', 'Due Date').\n"
        "- 'sort_order': (string, optional) 'Ascending' or 'Descending'.\n"
        "- 'limit': (integer, optional) max number of results to return (e.g., 10). Do NOT output a limit if the user is asking for a total count or total value of all items.\n"
        "- 'aggregate': (boolean, optional) set to true ONLY if the user explicitly asks for the total count, total value, or sum of the bills.\n\n"
    )
    
    if coa_context:
        system_prompt += f"Here is the relevant Chart of Accounts context from the connected company database. Use these exact names if they match the user's intent:\n{coa_context}\n\n"
        
    system_prompt += (
        "Do not generate 'from_date' or 'to_date' unless the user explicitly mentions a date or date range. "
        "By default, Tally will use its current active financial period automatically.\n"
        "IMPORTANT RULES for 'filters' and 'sort_order':\n"
        "1. Do NOT generate relative date filters (like 'today' or 'CURRENT_DATE') because Tally's active dataset may be from past years. Ignore 'today' in user queries regarding filters.\n"
        "2. If the user specifies dates like 'till [date]', 'from [date] to [date]', or a month/year, you MUST set 'from_date' and 'to_date' (format YYYYMMDD). For 'till [date]', leave 'from_date' out if a start date is not mentioned, and set only 'to_date'. For months, use valid end dates (e.g. Feb ends on 28 or 29, NOT 31).\n"
        "3. When the user asks for 'Oldest', sort_order MUST be 'Ascending'. For 'Newest', 'Latest', or 'Recent', use 'Descending'. If the user asks for 'Top X' or 'Highest', sort_by MUST be 'Amount' and sort_order MUST be 'Descending'.\n"
        "4. Output simple filters. For example, if user asks for Amount > 1L, just output operator '>' and value '100000'. Do NOT try to use negative numbers for debits or credits, the Python engine will handle accounting signs natively.\n"
        "5. ONLY use 'Due Date' field filters if the user explicitly asks for bills 'due in/on' a certain period. Otherwise, always use from_date and to_date for general date boundaries.\n"
        "6. If the user asks for 'this week' or 'this month' but does NOT provide a reference date, you CANNOT generate a date filter because you do not know the Tally dataset's active period. In this case, simply DO NOT generate any date filters. Let it default to all pending bills.\n"
        "7. If the user asks for bills 'overdue beyond X days', 'less than X days', or 'older than', generate a filter on the 'Overdue Days' field. Use the correct mathematical operator ('>' for beyond/older, '<' for less than). Do NOT use the 'Due Date' field for numerical day comparisons.\n\n"
        "Respond ONLY with a single JSON object. Do not include markdown formatting like ```json or any explanation."
    )
    
    try:
        # Run inference using llama-cpp-python chat completion
        response = LLM_INSTANCE.create_chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_query}
            ],
            temperature=0.0,
            max_tokens=300,
            response_format={
                "type": "json_object"
            }
        )
        
        response_text = response["choices"][0]["message"]["content"].strip()
        
        # Clean up any potential markdown wrapper just in case
        if response_text.startswith("```"):
            response_text = response_text.split("\n", 1)[1]
        if response_text.endswith("```"):
            response_text = response_text.rsplit("\n", 1)[0]
            
        dsl = json.loads(response_text.strip())
        
        # Sanitize LLM hallucinating generic words as ledger names
        ledger_name = dsl.get("ledger_name", "")
        if ledger_name:
            generic_words = [
                "payable", "payables", "receivable", "receivables", 
                "vendor", "vendors", "customer", "customers", 
                "party", "parties", "bill", "bills", "payment", "payments",
                "bills payable", "bills receivable", "account payable", "accounts payable"
            ]
            if ledger_name.lower().strip() in generic_words:
                original_ledger = ledger_name.lower()
                del dsl["ledger_name"]
                # Map back to global report if LLM falsely chose a ledger-specific report
                if dsl.get("report") in ["Ledger Outstandings", "Ledger Vouchers"]:
                    if "payable" in original_ledger or "vendor" in original_ledger or "payment" in original_ledger:
                        dsl["report"] = "Bills Payable"
                    else:
                        dsl["report"] = "Bills Receivable"
                        
        # Enforce semantic overrides that small LLMs struggle with
        query_lower = user_query.lower()
        if dsl.get("report") == "Bills Receivable" and ("payment" in query_lower or "payable" in query_lower or "pay" in query_lower):
            dsl["report"] = "Bills Payable"
            
        if "top" in query_lower or "highest" in query_lower or "largest" in query_lower:
            dsl["sort_by"] = "Amount"
            dsl["sort_order"] = "Descending"
            
        if "till" in query_lower or "until" in query_lower or "up to" in query_lower:
            if dsl.get("from_date") and not dsl.get("to_date"):
                dsl["to_date"] = dsl["from_date"]
                del dsl["from_date"]
            
        return dsl
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse LLM response as JSON. Raw text: '{response_text}'")
        raise RuntimeError(
            f"The local LLM did not generate a valid JSON DSL query. Raw output was: {response_text}"
        ) from e
    except Exception as e:
        logger.error(f"Failed running embedded LLM completion: {e}")
        raise RuntimeError(f"Error executing local LLM query: {str(e)}")

def rephrase_with_local_llm(user_query: str, report_name: str, report_data_md: str) -> str:
    """
    Uses the embedded Llama model to summarize/rephrase the raw markdown report data into a natural-language answer.
    """
    try:
        check_llm_loaded()
    except Exception as e:
        logger.warning(f"Could not load LLM to rephrase: {e}")
        return ""
        
    system_prompt = (
        "You are a helpful assistant for TallyPrime financial reports. "
        "Your task is to provide a brief 1-sentence conversational introduction to the report data based on the user's question.\n\n"
        "Rules:\n"
        "- Do NOT list or summarize the individual items, bills, or numbers yourself. The raw data table will be printed right below your intro.\n"
        "- Just provide a professional introduction directly related to the user's query (e.g. 'Here are the filtered pending bills:'). Do NOT blindly copy this example.\n"
        "- Keep it to exactly one sentence."
    )
    
    user_content = (
        f"User Question: {user_query}\n"
        f"Report Type: {report_name}\n"
        f"Report Data (Markdown Table):\n{report_data_md[:1500]}"
    )
    if len(report_data_md) > 1500:
        user_content += "\n... (truncated)"
    
    try:
        response = LLM_INSTANCE.create_chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ],
            temperature=0.3,
            max_tokens=100
        )
        return response["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.warning(f"Failed to get natural language summary from embedded LLM: {e}")
        
    return ""

def compile_dsl_to_tally(dsl: Dict[str, Any]) -> Tuple[str, Dict[str, str]]:
    """Translates the validated high-level JSON DSL into Tally-specific variables."""
    report = dsl.get("report", "")
    
    # Internal mappings for reports renamed to bypass LLM keyword hallucinations
    if report == "Historical Payments":
        report = "Payment Register"
        dsl["report"] = report
    elif report == "Historical Receipts":
        report = "Receipt Register"
        dsl["report"] = report
        
    # Auto-route ledger-specific bill queries to Ledger Outstandings to ensure native Tally filtering
    if dsl.get("ledger_name") and report in ["Bills Receivable", "Bills Payable"]:
        report = "Ledger Outstandings"
        dsl["report"] = report
        
    static_vars = {}
    
    # Map from_date and to_date if present
    if "from_date" in dsl and dsl["from_date"]:
        static_vars["SVFROMDATE"] = dsl["from_date"]
    if "to_date" in dsl and dsl["to_date"]:
        static_vars["SVTODATE"] = dsl["to_date"]
        
    # Map ledger, item, group generically
    if "ledger_name" in dsl and dsl["ledger_name"]:
        if report == "Ledger Outstandings":
            static_vars["LEDGERNAME"] = dsl["ledger_name"]
        else:
            static_vars["SVLEDGERNAME"] = dsl["ledger_name"]
            
    if "item_name" in dsl and dsl["item_name"]:
        static_vars["SVSTOCKITEMNAME"] = dsl["item_name"]
    if "group_name" in dsl and dsl["group_name"]:
        static_vars["SVGROUPNAME"] = dsl["group_name"]
            
    return report, static_vars

def apply_dsl_operations(records: List[Dict[str, str]], dsl: Dict[str, Any]) -> List[Dict[str, str]]:
    if not records: return records
    keys = list(records[0].keys())
    
    def match_field(f_name: str) -> str:
        f_lower = f_name.lower().replace(" ", "")
        if "overdue" in f_lower: return "BILLOVERDUE"
        if "due" in f_lower and "date" in f_lower: return "BILLDUE"
        if "amount" in f_lower or "value" in f_lower: return "BILLCL"
        
        synonyms = {
            "due date": ["BILLDUE", "DUEDATE"],
            "bill": ["BILLREF", "VOUCHERNUMBER"],
            "party": ["BILLPARTY", "PARTYLEDGERNAME"],
            "amount": ["BILLCL", "AMOUNT", "CLOSINGBALANCE", "CLOSINGVAL"],
            "date": ["BILLDATE", "DATE"]
        }
        f_lower_spaces = f_name.lower()
        for syn_key, mapped_tags in synonyms.items():
            if syn_key in f_lower_spaces:
                for tag in mapped_tags:
                    if tag in keys: return tag

        tally_keys = ["BILLDATE", "BILLREF", "BILLPARTY", "BILLCL", "BILLDUE", "BILLOVERDUE", "AMOUNT", "CLOSINGBALANCE"]
        match = process.extractOne(f_name, tally_keys, scorer=fuzz.token_set_ratio)
        return match[0] if match and match[1] > 50 else f_name

    import re
    from datetime import datetime
    
    def parse_val(v):
        if not isinstance(v, str): return v
        v_clean = v.replace(",", "").upper()
        
        # Check if it's a Tally date (e.g., 1-Apr-24)
        date_match = re.match(r"^(\d{1,2})-([A-Z]{3})-(\d{2}|\d{4})$", v_clean)
        if date_match:
            try:
                dt = datetime.strptime(v_clean, "%d-%b-%y" if len(date_match.group(3)) == 2 else "%d-%b-%Y")
                return dt.strftime("%Y-%m-%d")
            except ValueError: pass
            
        # Check if it's an LLM date (YYYYMMDD or YYYY-MM-DD)
        if re.match(r"^\d{8}$", v_clean):
            try:
                return datetime.strptime(v_clean, "%Y%m%d").strftime("%Y-%m-%d")
            except ValueError: pass
        if re.match(r"^\d{4}-\d{2}-\d{2}$", v_clean):
            return v_clean
            
        if v_clean.endswith("L") or v_clean.endswith("LAKH") or v_clean.endswith("LAKHS"):
            try: return float(v_clean.replace("LAKHS", "").replace("LAKH", "").replace("L", "").strip()) * 100000
            except ValueError: pass
        if v_clean.endswith("CR") or v_clean.endswith("CRORE") or v_clean.endswith("CRORES"):
            try: return float(v_clean.replace("CRORES", "").replace("CRORE", "").replace("CR", "").strip()) * 10000000
            except ValueError: pass
        try: return float(v_clean)
        except ValueError: return v
        
    filters = dsl.get("filters", [])
    if filters:
        for f in filters:
            val_raw = str(f.get("value", "")).upper()
            if "CURRENT_DATE" in val_raw or "TODAY" in val_raw:
                continue  # Ignore dynamic date filters to support old datasets
                
            field = match_field(f.get("field", ""))
            op = f.get("operator", "==")
            val = parse_val(f.get("value", ""))
            
            filtered = []
            report_intent = dsl.get("report", "")
            for r in records:
                r_val = parse_val(r.get(field, ""))
                try:
                    # Specialized logic for Bill Amounts to handle Tally's Debit/Credit signs
                    if field in ("BILLCL", "AMOUNT", "CLOSINGBALANCE") and isinstance(r_val, float) and isinstance(val, float):
                        # Bills Receivable should only process Debits (Negative in Tally XML)
                        if report_intent == "Bills Receivable" and r_val > 0:
                            continue
                        # Bills Payable should only process Credits (Positive in Tally XML)
                        elif report_intent == "Bills Payable" and r_val < 0:
                            continue
                        
                        # Compare using natural absolute amounts (e.g. 150000 > 100000)
                        r_abs = abs(r_val)
                        v_abs = abs(val)
                        if op == ">" and not (r_abs > v_abs): continue
                        elif op == "<" and not (r_abs < v_abs): continue
                        elif op == ">=" and not (r_abs >= v_abs): continue
                        elif op == "<=" and not (r_abs <= v_abs): continue
                        elif op == "==" and not (r_abs == v_abs): continue
                        filtered.append(r)
                    else:
                        # Standard fallback for non-amounts
                        if op == ">" and r_val > val: filtered.append(r)
                        elif op == "<" and r_val < val: filtered.append(r)
                        elif op == ">=" and r_val >= val: filtered.append(r)
                        elif op == "<=" and r_val <= val: filtered.append(r)
                        elif op == "==" and r_val == val: filtered.append(r)
                except TypeError:
                    pass
            records = filtered

    sort_by = dsl.get("sort_by")
    if sort_by:
        field = match_field(sort_by)
        desc = dsl.get("sort_order", "Ascending").lower() == "descending"
        records.sort(key=lambda x: parse_val(x.get(field, "")), reverse=desc)
        
    limit = dsl.get("limit")
    if limit and isinstance(limit, int):
        records = records[:limit]
        
    return records

def format_xml_response_to_markdown(report_name: str, xml_data: str, dsl: Dict[str, Any]) -> str:
    """Parses raw Tally XML responses and formats them into clean Markdown reports."""
    try:
        root = ET.fromstring(xml_data)
    except ET.ParseError:
        return f"### Error\nFailed to parse Tally XML response. Raw data:\n```xml\n{xml_data[:500]}...\n```"
    
    md_output = []
    md_output.append(f"# Tally Report: {report_name}\n")
    
    # Generic flattener for basic XML structures
    def extract_leaf_nodes(element, indent=0) -> List[Tuple[str, str]]:
        leaves = []
        for child in element:
            if len(child) == 0:
                if child.text and child.text.strip():
                    leaves.append((child.tag, child.text.strip()))
            else:
                leaves.extend(extract_leaf_nodes(child, indent + 1))
        return leaves
    
    # Specific formats for common reports
    if report_name == "Ledger Vouchers":
        md_output.append("| Date | Voucher Type | Voucher No. | Particulars | Amount |")
        md_output.append("| :--- | :--- | :--- | :--- | :--- |")
        vouchers_found = False
        for voucher in root.findall(".//VOUCHER"):
            vouchers_found = True
            vdate = voucher.find(".//DATE")
            vtype = voucher.find(".//VOUCHERTYPENAME")
            vnum = voucher.find(".//VOUCHERNUMBER")
            vpart = voucher.find(".//PARTYLEDGERNAME")
            vamt = voucher.find(".//AMOUNT")
            
            date_str = vdate.text.strip() if vdate is not None and vdate.text else ""
            type_str = vtype.text.strip() if vtype is not None and vtype.text else ""
            num_str = vnum.text.strip() if vnum is not None and vnum.text else ""
            part_str = vpart.text.strip() if vpart is not None and vpart.text else ""
            amt_str = vamt.text.strip() if vamt is not None and vamt.text else "0.00"
            
            md_output.append(f"| {date_str} | {type_str} | {num_str} | {part_str} | {amt_str} |")
        
        if not vouchers_found:
            md_output.append("| *No transactions found for this period* | | | | |")
            
        # Extract closing balance if available
        closing_bal = root.find(".//CLOSINGBALANCE")
        if closing_bal is not None and closing_bal.text:
            md_output.append(f"\n**Closing Balance:** {closing_bal.text.strip()}")
            
    elif report_name == "Stock Summary":
        md_output.append("| Stock Item | Parent Group | Quantity | Rate | Value |")
        md_output.append("| :--- | :--- | :--- | :--- | :--- |")
        items_found = False
        # In Tally XML stock summary, items are usually represented by elements with quantity/value
        for elem in root.iter():
            if elem.tag.upper() in ("STOCKITEM", "DSPSTKINFO"):
                items_found = True
                name = elem.attrib.get("NAME") or elem.attrib.get("name")
                if not name:
                    name_node = elem.find("NAME")
                    name = name_node.text.strip() if name_node is not None and name_node.text else "Unknown"
                
                parent = ""
                parent_node = elem.find("PARENT")
                if parent_node is not None and parent_node.text:
                    parent = parent_node.text.strip()
                    
                qty = elem.find(".//OUTWARDQTY") or elem.find(".//CLOSINGQTY")
                rate = elem.find(".//OUTWARDRATE") or elem.find(".//CLOSINGRATE")
                val = elem.find(".//OUTWARDVALUE") or elem.find(".//CLOSINGVAL")
                
                qty_str = qty.text.strip() if qty is not None and qty.text else "0"
                rate_str = rate.text.strip() if rate is not None and rate.text else "0"
                val_str = val.text.strip() if val is not None and val.text else "0"
                
                md_output.append(f"| {name} | {parent} | {qty_str} | {rate_str} | {val_str} |")
        if not items_found:
            md_output.append("| *No inventory summary details found* | | | | |")
            
    else:
        # Fallback recursive formatter for custom/unhandled reports
        leaves = extract_leaf_nodes(root)
        if not leaves:
            md_output.append("*No displayable data found in XML response.*")
            return "\n".join(md_output)
            
        # Group flat leaves into records
        records = []
        current = {}
        for tag, val in leaves:
            if tag in current:
                records.append(current)
                current = {}
            current[tag] = val
        if current: records.append(current)
        
        records = apply_dsl_operations(records, dsl)
        
        md_output.append("### Results\n")
        if records:
            # Map headers for readability
            header_map = {
                "BILLDATE": "Date", "BILLREF": "Bill No.", "BILLPARTY": "Party", 
                "BILLCL": "Amount", "BILLDUE": "Due Date", "BILLOVERDUE": "Overdue Days",
                "CLOSINGBALANCE": "Closing Balance", "OUTWARDQTY": "Qty", "CLOSINGQTY": "Qty"
            }
            def format_val(k, v):
                if k in ("BILLCL", "Amount", "CLOSINGBALANCE", "Value") and str(v).replace(".", "").replace("-", "").isdigit():
                    num = float(v)
                    return f"₹ {abs(num):,.2f} {'Dr' if num < 0 else 'Cr'}"
                return str(v)
                
            keys = list(records[0].keys())
            if not dsl.get("aggregate", False):
                headers = [header_map.get(k, k) for k in keys]
                md_output.append("| " + " | ".join(headers) + " |")
                md_output.append("| " + " | ".join(["---"] * len(keys)) + " |")
                for r in records:
                    md_output.append("| " + " | ".join([format_val(k, r.get(k, "")) for k in keys]) + " |")
                
            if "BILLCL" in keys and dsl.get("aggregate", False):
                total_val = sum([float(str(r.get("BILLCL", 0)).replace(",", "")) for r in records if str(r.get("BILLCL", 0)).replace(".", "").replace("-", "").replace(",", "").isdigit()])
                md_output.append(f"**Total Bills:** {len(records)}")
                md_output.append(f"**Total Amount:** {format_val('BILLCL', total_val)}\n")
        else:
            md_output.append("*No data matched the requested filters.*")
            
    return "\n".join(md_output)

# ==============================================================================
# MCP Tools Exposed
# ==============================================================================

@mcp.tool()
def sync_coa(port: int = 9000) -> str:
    """
    Downloads the latest Chart of Accounts (Ledgers, Groups, Stock Items) from TallyPrime
    and updates the local SQLite cache database.
    """
    try:
        logger.info(f"Syncing Chart of Accounts from TallyPrime on port {port}...")
        
        # 1. Fetch data from Tally
        ledgers = tally_connector.fetch_ledgers_from_tally(port)
        items = tally_connector.fetch_stock_items_from_tally(port)
        groups = tally_connector.fetch_groups_from_tally(port)
        
        # 2. Update SQLite cache
        coa_cache.update_ledgers(ledgers)
        coa_cache.update_stock_items(items)
        coa_cache.update_groups(groups)
        
        # 3. Save sync metadata
        # Assuming we can grab company name from metadata or default
        company_name = "Default Company"
        coa_cache.update_sync_metadata(company_name, len(ledgers), len(items))
        
        status_msg = (
            f"Sync Complete!\n"
            f"Successfully synchronized with TallyPrime on port {port}.\n"
            f"- Ledgers cached: {len(ledgers)}\n"
            f"- Stock Items cached: {len(items)}\n"
            f"- Ledger Groups cached: {len(groups)}"
        )
        logger.info(status_msg)
        return status_msg
        
    except tally_connector.TallyConnectionError as e:
        return f"Sync Failed: {str(e)}"
    except Exception as e:
        logger.error(f"Error during synchronization: {e}")
        return f"Sync Failed due to internal error: {str(e)}"

@mcp.tool()
def get_sync_info() -> str:
    """Gets the status of the local SQLite cache and last synchronization time."""
    try:
        ledgers = coa_cache.get_all_ledgers()
        items = coa_cache.get_all_stock_items()
        groups = coa_cache.get_all_groups()
        
        metadata = coa_cache.get_sync_status("Default Company")
        last_sync = metadata.get("last_sync_timestamp", "Never")
        
        return (
            f"### Local Chart of Accounts Cache Status\n"
            f"- **Last Synchronized:** {last_sync}\n"
            f"- **Total Cached Ledgers:** {len(ledgers)}\n"
            f"- **Total Cached Stock Items:** {len(items)}\n"
            f"- **Total Cached Ledger Groups:** {len(groups)}\n\n"
            f"*Tip: If the counts are zero, run the 'sync_coa' tool first to initialize.*"
        )
    except Exception as e:
        return f"Error retrieving cache info: {str(e)}"

@mcp.tool()
def query_tally_natural_language(query: str, port: int = 9000, model: Optional[str] = None) -> str:
    """
    Translates a plain-English question into a Tally report query using a local LLM,
    runs the query through guardrails and fuzzy name-resolution, executes it
    against TallyPrime, and returns a formatted markdown report.
    """
    try:
        # 1. Get dynamic Chart of Accounts context from SQLite cache
        logger.info("Retrieving dynamic Chart of Accounts context for pre-inference grounding...")
        coa_context = get_dynamic_coa_context(query)
        
        # 2. Translate NL to JSON DSL using local LLM (with dynamic context injected)
        logger.info("Translating query using embedded Llama model...")
        dsl_query = query_local_llm(query, coa_context=coa_context)
        logger.info(f"Generated JSON DSL: {json.dumps(dsl_query)}")
        
        # 3. Pass through Guardrails & Fuzzy Entity Matcher (post-inference grounding & validation)
        logger.info("Validating and grounding query DSL against cache...")
        grounded_dsl = guardrails.validate_and_ground_query(dsl_query)
        logger.info(f"Grounded JSON DSL: {json.dumps(grounded_dsl)}")
        
        # 4. Compile DSL to Tally report vars
        report_name, static_vars = compile_dsl_to_tally(grounded_dsl)
        
        # 5. Execute query against Tally
        logger.info(f"Executing report '{report_name}' on Tally port {port}...")
        raw_xml = tally_connector.execute_read_only_report(port, report_name, static_vars)
        
        # 6. Format XML response into Markdown
        logger.info("Formatting XML response...")
        md_report = format_xml_response_to_markdown(report_name, raw_xml, grounded_dsl)
        
        # 7. Summarize report data using local LLM
        logger.info("Generating conversational summary of report data...")
        summary = rephrase_with_local_llm(query, report_name, md_report)
        if summary:
            return f"{summary}\n\n{md_report}"
        return md_report
        
    except RuntimeError as e:
        # User-facing configuration errors (Ollama not running, model not pulled)
        return f"### Environment Configuration Error\n{str(e)}"
    except guardrails.SecurityValidationError as e:
        return f"### Security Policy Validation Blocked\n{str(e)}"
    except guardrails.EntityResolutionError as e:
        suggestions_str = ", ".join([f"'{s}'" for s in e.suggestions])
        return (
            f"### Entity Resolution Failed\n"
            f"{str(e)}\n"
            f"Did you mean one of these? {suggestions_str}"
        )
    except tally_connector.TallyConnectionError as e:
        return f"### Tally Connection Failed\n{str(e)}"
    except Exception as e:
        logger.exception("Unexpected error executing query")
        return f"### System Error\nAn unexpected error occurred during execution: {str(e)}"

if __name__ == "__main__":
    mcp.run()
