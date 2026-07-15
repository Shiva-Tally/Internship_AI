import os
import sys
import pytest
import sqlite3

# Add src folder to python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import coa_cache
from src import guardrails
from src import tally_connector

TEST_DB_PATH = "test_coa_cache.db"

@pytest.fixture(autouse=True)
def setup_and_teardown_db():
    """Fixture to build a clean test database and delete it after the test runs."""
    if os.path.exists(TEST_DB_PATH):
        os.remove(TEST_DB_PATH)
        
    coa_cache.init_db(TEST_DB_PATH)
    yield
    
    if os.path.exists(TEST_DB_PATH):
        os.remove(TEST_DB_PATH)

def test_cache_insertion_and_retrieval():
    # Insert test ledgers
    test_ledgers = [
        {"name": "HDFC Bank Account", "parent_group": "Bank Accounts", "closing_balance": 50000.0},
        {"name": "ICICI Credit Card", "parent_group": "Bank Od Accounts", "closing_balance": -12000.0, "is_revenue": False},
        {"name": "Sales Ledger", "parent_group": "Sales Accounts", "is_revenue": True}
    ]
    
    coa_cache.update_ledgers(test_ledgers, TEST_DB_PATH)
    
    cached_names = coa_cache.get_all_ledgers(TEST_DB_PATH)
    assert len(cached_names) == 3
    assert "HDFC Bank Account" in cached_names
    assert "ICICI Credit Card" in cached_names
    assert "Sales Ledger" in cached_names

def test_guardrails_allow_list():
    # Valid report should pass validation
    valid_query = {"report": "Ledger Vouchers", "ledger_name": "Cash"}
    
    # We need mock data in cache for resolution to succeed
    coa_cache.update_ledgers([{"name": "Cash", "parent_group": "Cash-in-hand"}], TEST_DB_PATH)
    
    grounded = guardrails.validate_and_ground_query(valid_query, TEST_DB_PATH)
    assert grounded["report"] == "Ledger Vouchers"
    assert grounded["ledger_name"] == "Cash"
    
    # Invalid report should raise SecurityValidationError
    invalid_query = {"report": "Alter Ledger", "ledger_name": "Cash"}
    with pytest.raises(guardrails.SecurityValidationError):
        guardrails.validate_and_ground_query(invalid_query, TEST_DB_PATH)

def test_guardrails_fuzzy_matching():
    # Cache valid ledger
    coa_cache.update_ledgers([
        {"name": "HDFC Bank Account", "parent_group": "Bank Accounts"},
        {"name": "State Bank of India", "parent_group": "Bank Accounts"}
    ], TEST_DB_PATH)
    
    # Search for closely misspelled ledger
    query = {"report": "Ledger Vouchers", "ledger_name": "HDFC bank"}
    grounded = guardrails.validate_and_ground_query(query, TEST_DB_PATH)
    # Should resolve to the exact cached name
    assert grounded["ledger_name"] == "HDFC Bank Account"
    
    # Search for another close match
    query_2 = {"report": "Ledger Vouchers", "ledger_name": "State Bank"}
    grounded_2 = guardrails.validate_and_ground_query(query_2, TEST_DB_PATH)
    assert grounded_2["ledger_name"] == "State Bank of India"
    
    # Search for something entirely unrelated
    query_failed = {"report": "Ledger Vouchers", "ledger_name": "Totally Unrelated Account XYZ"}
    with pytest.raises(guardrails.EntityResolutionError) as exc_info:
        guardrails.validate_and_ground_query(query_failed, TEST_DB_PATH)
    
    # Verify suggestions are provided
    assert len(exc_info.value.suggestions) > 0

def test_xml_response_parsing():
    sample_xml = """
    <ENVELOPE>
      <HEADER>
        <VERSION>1</VERSION>
      </HEADER>
      <BODY>
        <IMPORTDATA>
          <REQUESTDESC>
            <REPORTNAME>List of Accounts</REPORTNAME>
          </REQUESTDESC>
          <REQUESTDATA>
            <TALLYMESSAGE xmlns:UDF="TallyUDF">
              <LEDGER NAME="HDFC Bank" RESERVEDNAME="">
                <PARENT>Bank Accounts</PARENT>
                <CLOSINGBALANCE>50000.00 Dr</CLOSINGBALANCE>
              </LEDGER>
            </TALLYMESSAGE>
            <TALLYMESSAGE xmlns:UDF="TallyUDF">
              <LEDGER NAME="ICICI Credit Card" RESERVEDNAME="">
                <PARENT>Bank Od Accounts</PARENT>
                <CLOSINGBALANCE>12000.00 Cr</CLOSINGBALANCE>
              </LEDGER>
            </TALLYMESSAGE>
          </REQUESTDATA>
        </IMPORTDATA>
      </BODY>
    </ENVELOPE>
    """
    
    parsed = tally_connector.parse_listofaccounts(sample_xml, "LEDGER")
    assert len(parsed) == 2
    assert parsed[0]["name"] == "HDFC Bank"
    assert parsed[0]["parent_group"] == "Bank Accounts"
    assert parsed[0]["closing_balance"] == 50000.00  # Dr balance
    
    assert parsed[1]["name"] == "ICICI Credit Card"
    assert parsed[1]["parent_group"] == "Bank Od Accounts"
    assert parsed[1]["closing_balance"] == -12000.00 # Cr balance
