import html
import time
import logging
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional
import httpx

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("tally_connector")

class TallyConnectionError(Exception):
    """Raised when communication with local TallyPrime fails."""
    pass

class TallyServerError(Exception):
    """Raised when Tally returns an internal error page or XML error."""
    pass

def query_tally(port: int, xml_payload: str, timeout_seconds: float = 120.0, retries: int = 1) -> str:
    """
    Sends an HTTP POST query to local TallyPrime on 127.0.0.1:port.
    Implements a bounded retry mechanism with backoff.
    """
    url = f"http://127.0.0.1:{port}"
    headers = {
        "Content-Type": "application/xml",
        "Accept": "application/xml",
        "Connection": "close"
    }
    
    # Clean payload string
    payload_bytes = xml_payload.strip().encode("utf-8")
    
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                response = client.post(url, content=payload_bytes, headers=headers)
                
                if response.status_code != 200:
                    raise TallyServerError(f"Tally returned HTTP Status {response.status_code}")
                
                response_text = response.text
                if "tallyerror" in response_text.lower():
                    raise TallyServerError(f"Tally returned an internal error response: {response_text}")
                
                return response_text
                
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            if attempt == retries:
                raise TallyConnectionError(
                    f"Unable to connect to TallyPrime on port {port}. "
                    "Ensure TallyPrime is running and its local port is enabled."
                ) from e
            time.sleep(1.0 * (attempt + 1))  # Simple linear backoff
            
        except httpx.ReadTimeout as e:
            if attempt == retries:
                raise TallyConnectionError(f"TallyPrime request timed out after {timeout_seconds}s.") from e
            time.sleep(1.5 * (attempt + 1))
            
        except Exception as e:
            raise TallyServerError(f"Unexpected error communicating with TallyPrime: {str(e)}") from e

def clean_tally_text(text: Optional[str]) -> str:
    """Helper to unescape HTML entities and strip whitespace/strange control chars from Tally."""
    if not text:
        return ""
    # Strip some common binary control characters Tally inserts
    cleaned = text.replace("&#4;", "").replace("&#13;", "").strip()
    return html.unescape(cleaned)

import re

def sanitize_xml(xml_str: str) -> str:
    """Removes invalid XML control characters and their entity references."""
    if not xml_str:
        return ""
    # Remove raw control chars (except tab, newline, cr)
    xml_str = re.sub(r'[\x00-\x08\x0b-\x0c\x0e-\x1f]', '', xml_str)
    # Remove entities like &#4; or &#x0B;
    xml_str = re.sub(r'&#(x[0-8B-Fb-f]|x1[0-9A-Fa-f]|[0-8]|1[1-2]|1[4-9]|2[0-9]|3[0-1]);', '', xml_str)
    return xml_str

def parse_listofaccounts(xml_data: str, account_type: str) -> List[Dict[str, Any]]:
    """
    Parses Tally's List of Accounts response.
    Supports LEDGER, STOCKITEM, and GROUP tags.
    """
    results = []
    try:
        clean_xml = sanitize_xml(xml_data)
        root = ET.fromstring(clean_xml)
        
        # Tally wraps accounts in nested TALLYMESSAGE elements
        # We search for the specific tag we care about (case insensitive)
        target_tag = account_type.upper()  # LEDGER, STOCKITEM, or GROUP
        
        for elem in root.iter():
            tag = elem.tag.upper()
            if tag == target_tag:
                # Resolve name
                name = elem.attrib.get("NAME") or elem.attrib.get("name")
                if not name:
                    # Look for child NAME node
                    name_node = elem.find("NAME")
                    if name_node is not None:
                        name = name_node.text
                
                if name:
                    name = clean_tally_text(name)
                    
                    # Resolve parent/group
                    parent = ""
                    parent_node = elem.find("PARENT")
                    if parent_node is not None:
                        parent = clean_tally_text(parent_node.text)
                    
                    # Resolve closing balance (if ledger)
                    closing_balance = None
                    if target_tag == "LEDGER":
                        cb_node = elem.find("CLOSINGBALANCE")
                        if cb_node is not None and cb_node.text:
                            try:
                                # Tally balances often have " Dr" or " Cr" suffixes
                                val_str = cb_node.text.strip()
                                is_credit = "cr" in val_str.lower()
                                num_part = "".join([c for c in val_str if c.isdigit() or c == "." or c == "-"])
                                val = float(num_part)
                                if is_credit:
                                    val = -val
                                closing_balance = val
                            except ValueError:
                                pass
                    
                    # Extract ALTERID for Delta Syncing
                    alter_id = 0
                    alter_node = elem.find("ALTERID")
                    if alter_node is not None and alter_node.text:
                        try:
                            alter_id = int(alter_node.text.strip())
                        except ValueError:
                            pass
                    
                    results.append({
                        "name": name,
                        "parent_group": parent,
                        "closing_balance": closing_balance,
                        "alter_id": alter_id
                    })
    except ET.ParseError as e:
        logger.error(f"Failed to parse XML response from Tally: {e}")
        # Return what we have or empty list
    return results

def fetch_ledgers_from_tally(port: int, last_alter_id: int = 0) -> List[Dict[str, Any]]:
    """Fetches all Ledgers from running TallyPrime, optionally using Delta Syncing."""
    alter_tag = f"<SVFROMALTERID>{last_alter_id}</SVFROMALTERID>" if last_alter_id > 0 else ""
    payload = f"""
    <ENVELOPE>
      <HEADER>
        <TALLYREQUEST>Export Data</TALLYREQUEST>
      </HEADER>
      <BODY>
        <EXPORTDATA>
          <REQUESTDESC>
            <REPORTNAME>List of Accounts</REPORTNAME>
            <STATICVARIABLES>
              <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
              <ACCOUNTTYPE>Ledgers</ACCOUNTTYPE>
              {alter_tag}
            </STATICVARIABLES>
          </REQUESTDESC>
        </EXPORTDATA>
      </BODY>
    </ENVELOPE>
    """
    xml_res = query_tally(port, payload, timeout_seconds=600.0)
    return parse_listofaccounts(xml_res, "LEDGER")

def fetch_stock_items_from_tally(port: int, last_alter_id: int = 0) -> List[Dict[str, Any]]:
    """Fetches all Stock Items from running TallyPrime."""
    alter_tag = f"<SVFROMALTERID>{last_alter_id}</SVFROMALTERID>" if last_alter_id > 0 else ""
    payload = f"""
    <ENVELOPE>
      <HEADER>
        <TALLYREQUEST>Export Data</TALLYREQUEST>
      </HEADER>
      <BODY>
        <EXPORTDATA>
          <REQUESTDESC>
            <REPORTNAME>List of Accounts</REPORTNAME>
            <STATICVARIABLES>
              <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
              <ACCOUNTTYPE>Stock Items</ACCOUNTTYPE>
              {alter_tag}
            </STATICVARIABLES>
          </REQUESTDESC>
        </EXPORTDATA>
      </BODY>
    </ENVELOPE>
    """
    xml_res = query_tally(port, payload, timeout_seconds=600.0)
    return parse_listofaccounts(xml_res, "STOCKITEM")

def fetch_groups_from_tally(port: int, last_alter_id: int = 0) -> List[Dict[str, Any]]:
    """Fetches all Ledger Groups from running TallyPrime."""
    alter_tag = f"<SVFROMALTERID>{last_alter_id}</SVFROMALTERID>" if last_alter_id > 0 else ""
    payload = f"""
    <ENVELOPE>
      <HEADER>
        <TALLYREQUEST>Export Data</TALLYREQUEST>
      </HEADER>
      <BODY>
        <EXPORTDATA>
          <REQUESTDESC>
            <REPORTNAME>List of Accounts</REPORTNAME>
            <STATICVARIABLES>
              <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
              <ACCOUNTTYPE>Groups</ACCOUNTTYPE>
              {alter_tag}
            </STATICVARIABLES>
          </REQUESTDESC>
        </EXPORTDATA>
      </BODY>
    </ENVELOPE>
    """
    xml_res = query_tally(port, payload, timeout_seconds=600.0)
    return parse_listofaccounts(xml_res, "GROUP")

def execute_read_only_report(port: int, report_name: str, static_vars: Dict[str, str]) -> str:
    """
    Generates and executes a generic read-only report query envelope.
    Returns the raw XML response from Tally.
    """
    var_elements = []
    for key, value in static_vars.items():
        var_elements.append(f"<{key}>{html.escape(str(value))}</{key}>")
    
    vars_block = "\n".join(var_elements)
    
    payload = f"""
    <ENVELOPE>
      <HEADER>
        <TALLYREQUEST>Export Data</TALLYREQUEST>
      </HEADER>
      <BODY>
        <EXPORTDATA>
          <REQUESTDESC>
            <REPORTNAME>{report_name}</REPORTNAME>
            <STATICVARIABLES>
              <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
              {vars_block}
            </STATICVARIABLES>
          </REQUESTDESC>
        </EXPORTDATA>
      </BODY>
    </ENVELOPE>
    """
    return query_tally(port, payload)
