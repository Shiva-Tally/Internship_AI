import os
import sys
import logging
from typing import List, Dict, Any, Optional, Set
import xml.etree.ElementTree as ET

# Add current workspace directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import tally_connector
from mcp.server.fastmcp import FastMCP

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

# Initialize the FastMCP server
mcp = FastMCP("Tally Agentic API", dependencies=["requests"])

def parse_tally_report_to_json(xml_str: str, start_tags: Optional[Set[str]] = None) -> List[Dict[str, str]]:
    """
    Parses a Tally read-only XML report into a flat list of dictionaries.
    Uses leaf-node grouping to convert complex Tally XML into JSON arrays.
    
    start_tags: leaf tags that mark the beginning of a new record. Defaults to
    the bill/voucher tags used by the outstandings reports.
    """
    try:
        clean_xml = tally_connector.sanitize_xml(xml_str)
        root = ET.fromstring(clean_xml)
    except ET.ParseError as e:
        logger.error(f"XML Parse Error: {e}")
        return []

    # Flatten logic
    leaves = []
    for elem in root.iter():
        # Only capture leaves that have text
        if len(list(elem)) == 0 and elem.text and elem.text.strip():
            leaves.append((elem.tag, elem.text.strip()))
            
    if not leaves:
        return []
        
    # Group flat leaves into records robustly
    records = []
    current = {}
    
    # Tally dumps sibling tags without parent wrappers. 
    # We identify the start of a new record based on known starting tags.
    if start_tags is None:
        start_tags = {'BILLDATE', 'DSPVCHLEDACCOUNT', 'DSPVCHDATE'}
    
    for tag, val in leaves:
        # If we hit a start tag that we already have, it means a new row has started!
        if tag in start_tags and tag in current:
            records.append(current)
            current = {}
            
        # Prevent premature flushing from repeating sub-tags (like multiple BILLVCHDATEs).
        # We only store the first instance of a sub-tag for a given bill.
        if tag not in current:
            current[tag] = val
            
    if current:
        records.append(current)
        
    return records

def remap_record_keys(records: List[Dict[str, str]], key_map: Dict[str, str]) -> List[Dict[str, str]]:
    """
    Renames Tally's cryptic display tags (e.g. DSPCLDRAMTA) to stable, LLM-friendly
    column names. Every output record contains every mapped key (missing values
    become "") so PyArrow/DuckDB always sees a uniform schema.
    """
    return [
        {friendly: rec.get(raw, "") for raw, friendly in key_map.items()}
        for rec in records
    ]

@mcp.tool()
def get_bills_receivable(port: int = 9000, company_name: str = "Modi Chemplast Materials Pvt Ltd") -> List[Dict[str, str]]:
    """
    Fetches all pending Bills Receivable (money owed to the company).
    Returns a JSON array of bills.
    """
    static_vars = {"EXPLODEFLAG": "Yes", "SVCOMPANY": company_name}
    xml_res = tally_connector.execute_read_only_report(port, "Bills Receivable", static_vars)
    return parse_tally_report_to_json(xml_res)

@mcp.tool()
def get_bills_payable(port: int = 9000, company_name: str = "Modi Chemplast Materials Pvt Ltd") -> List[Dict[str, str]]:
    """
    Fetches all pending Bills Payable (money the company owes).
    Returns a JSON array of bills.
    """
    static_vars = {"EXPLODEFLAG": "Yes", "SVCOMPANY": company_name}
    xml_res = tally_connector.execute_read_only_report(port, "Bills Payable", static_vars)
    
    records = parse_tally_report_to_json(xml_res)
    with open("mcp_debug_bills_payable_len.txt", "w", encoding="utf-8") as f:
        f.write(f"XML length: {len(xml_res)}, Records count: {len(records)}\n")
        
    return records

@mcp.tool()
def get_ledger_outstandings(ledger_name: str, port: int = 9000, company_name: str = "Modi Chemplast Materials Pvt Ltd") -> List[Dict[str, str]]:
    """
    Fetches pending outstandings (bills) for a SPECIFIC Ledger/Party name.
    ledger_name is REQUIRED (must match a valid ledger in Tally).
    Returns a JSON array of bills.
    """
    static_vars = {"LEDGERNAME": ledger_name, "SVCOMPANY": company_name}
    xml_res = tally_connector.execute_read_only_report(port, "Ledger Outstandings", static_vars)
    return parse_tally_report_to_json(xml_res)

@mcp.tool()
def get_group_outstandings(group_name: str, port: int = 9000, company_name: str = "Modi Chemplast Materials Pvt Ltd") -> List[Dict[str, str]]:
    """
    Fetches pending outstandings (bills) for a SPECIFIC Ledger Group (e.g. 'Sundry Debtors').
    group_name is REQUIRED.
    Returns a JSON array of bills.
    """
    static_vars = {"GROUPNAME": group_name, "SVCOMPANY": company_name}
    xml_res = tally_connector.execute_read_only_report(port, "Group Outstandings", static_vars)
    return parse_tally_report_to_json(xml_res)

@mcp.tool()
def get_trial_balance(port: int = 9000, company_name: str = "Modi Chemplast Materials Pvt Ltd", from_date: str = "", to_date: str = "") -> List[Dict[str, str]]:
    """
    Fetches the Trial Balance (closing Debit/Credit per account group) for a period.
    from_date/to_date are OPTIONAL Tally-format date strings (e.g. '1-Apr-24');
    when omitted, Tally uses the company's current period.
    Returns a JSON array of rows with keys: ACCOUNTNAME, CLOSINGDR, CLOSINGCR.
    """
    static_vars = {"SVCOMPANY": company_name}
    if from_date:
        static_vars["SVFROMDATE"] = from_date
    if to_date:
        static_vars["SVTODATE"] = to_date
    xml_res = tally_connector.execute_read_only_report(port, "Trial Balance", static_vars)
    
    # Trial Balance rows all start with the account name display tag.
    records = parse_tally_report_to_json(xml_res, start_tags={"DSPDISPNAME"})
    key_map = {
        "DSPDISPNAME": "ACCOUNTNAME",
        "DSPCLDRAMTA": "CLOSINGDR",
        "DSPCLCRAMTA": "CLOSINGCR",
    }
    return remap_record_keys(records, key_map)

@mcp.tool()
def get_stock_summary(port: int = 9000, company_name: str = "Modi Chemplast Materials Pvt Ltd", to_date: str = "") -> List[Dict[str, str]]:
    """
    Fetches the Stock Summary (closing Quantity/Rate/Value per stock item or group).
    to_date is an OPTIONAL Tally-format 'as of' date string (e.g. '31-Mar-25');
    when omitted, Tally uses the company's current period.
    Returns a JSON array of rows with keys: STOCKITEM, CLOSINGQTY (numeric string),
    CLOSINGUNIT, CLOSINGRATE, CLOSINGVALUE.
    """
    static_vars = {"SVCOMPANY": company_name}
    if to_date:
        static_vars["SVTODATE"] = to_date
    xml_res = tally_connector.execute_read_only_report(port, "Stock Summary", static_vars)
    
    # Stock Summary rows all start with the item name display tag.
    records = parse_tally_report_to_json(xml_res, start_tags={"DSPDISPNAME"})
    key_map = {
        "DSPDISPNAME": "STOCKITEM",
        "DSPCLQTY": "CLOSINGQTY",
        "DSPCLRATE": "CLOSINGRATE",
        "DSPCLAMTA": "CLOSINGVALUE",
    }
    rows = remap_record_keys(records, key_map)
    
    # Tally emits quantity as '120 kg'. Split into a castable number and a unit
    # so DuckDB filters like TRY_CAST(CLOSINGQTY AS FLOAT) work.
    for row in rows:
        qty = row.get("CLOSINGQTY", "")
        num, _, unit = qty.partition(" ")
        try:
            float(num)
            row["CLOSINGQTY"] = num
            row["CLOSINGUNIT"] = unit
        except ValueError:
            row["CLOSINGUNIT"] = ""
    return rows

if __name__ == "__main__":
    logger.info("Starting Tally Agentic API (MCP Server)...")
    mcp.run()
