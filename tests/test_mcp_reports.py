import os
import sys

# Add workspace root to python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import mcp_server

# Mimics Tally's XML export of the Trial Balance report: sibling display tags
# without per-row wrappers, and empty amount tags on the "inactive" side.
TRIAL_BALANCE_XML = """
<ENVELOPE>
  <DSPACCNAME><DSPDISPNAME>Capital Account</DSPDISPNAME></DSPACCNAME>
  <DSPACCINFO>
    <DSPCLDRAMT><DSPCLDRAMTA></DSPCLDRAMTA></DSPCLDRAMT>
    <DSPCLCRAMT><DSPCLCRAMTA>1500000.00</DSPCLCRAMTA></DSPCLCRAMT>
  </DSPACCINFO>
  <DSPACCNAME><DSPDISPNAME>Current Assets</DSPDISPNAME></DSPACCNAME>
  <DSPACCINFO>
    <DSPCLDRAMT><DSPCLDRAMTA>845000.50</DSPCLDRAMTA></DSPCLDRAMT>
    <DSPCLCRAMT><DSPCLCRAMTA></DSPCLCRAMTA></DSPCLCRAMT>
  </DSPACCINFO>
  <DSPACCNAME><DSPDISPNAME>Sales Accounts</DSPDISPNAME></DSPACCNAME>
  <DSPACCINFO>
    <DSPCLDRAMT><DSPCLDRAMTA></DSPCLDRAMTA></DSPCLDRAMT>
    <DSPCLCRAMT><DSPCLCRAMTA>230500.75</DSPCLCRAMTA></DSPCLCRAMT>
  </DSPACCINFO>
</ENVELOPE>
"""

STOCK_SUMMARY_XML = """
<ENVELOPE>
  <DSPACCNAME><DSPDISPNAME>Caustic Soda</DSPDISPNAME></DSPACCNAME>
  <DSPSTKINFO>
    <DSPSTKCL>
      <DSPCLQTY>120 kg</DSPCLQTY>
      <DSPCLRATE>55.00/kg</DSPCLRATE>
      <DSPCLAMT><DSPCLAMTA>6600.00</DSPCLAMTA></DSPCLAMT>
    </DSPSTKCL>
  </DSPSTKINFO>
  <DSPACCNAME><DSPDISPNAME>Soda Ash</DSPDISPNAME></DSPACCNAME>
  <DSPSTKINFO>
    <DSPSTKCL>
      <DSPCLQTY>40 kg</DSPCLQTY>
      <DSPCLRATE>32.50/kg</DSPCLRATE>
      <DSPCLAMT><DSPCLAMTA>1300.00</DSPCLAMTA></DSPCLAMT>
    </DSPSTKCL>
  </DSPSTKINFO>
</ENVELOPE>
"""

BILLS_XML = """
<ENVELOPE>
  <BILLDATE>1-Apr-24</BILLDATE>
  <BILLREF>INV-001</BILLREF>
  <BILLCL>5000.00</BILLCL>
  <BILLDATE>2-Apr-24</BILLDATE>
  <BILLREF>INV-002</BILLREF>
  <BILLCL>-750.00</BILLCL>
</ENVELOPE>
"""


def test_default_start_tags_still_group_bills():
    records = mcp_server.parse_tally_report_to_json(BILLS_XML)
    assert len(records) == 2
    assert records[0]["BILLREF"] == "INV-001"
    assert records[1]["BILLCL"] == "-750.00"


def test_custom_start_tags_group_display_reports():
    records = mcp_server.parse_tally_report_to_json(TRIAL_BALANCE_XML, start_tags={"DSPDISPNAME"})
    assert len(records) == 3
    assert records[0]["DSPDISPNAME"] == "Capital Account"
    assert records[0]["DSPCLCRAMTA"] == "1500000.00"
    # Empty debit tag must NOT appear as a key (it has no text)
    assert "DSPCLDRAMTA" not in records[0]
    assert records[1]["DSPCLDRAMTA"] == "845000.50"


def test_remap_record_keys_fills_missing_columns():
    records = [{"DSPDISPNAME": "Capital Account", "DSPCLCRAMTA": "1500000.00"}]
    key_map = {"DSPDISPNAME": "ACCOUNTNAME", "DSPCLDRAMTA": "CLOSINGDR", "DSPCLCRAMTA": "CLOSINGCR"}
    remapped = mcp_server.remap_record_keys(records, key_map)
    assert remapped == [{"ACCOUNTNAME": "Capital Account", "CLOSINGDR": "", "CLOSINGCR": "1500000.00"}]


def test_get_trial_balance_parses_and_remaps(monkeypatch):
    captured = {}

    def fake_report(port, report_name, static_vars):
        captured["port"] = port
        captured["report_name"] = report_name
        captured["static_vars"] = static_vars
        return TRIAL_BALANCE_XML

    monkeypatch.setattr(mcp_server.tally_connector, "execute_read_only_report", fake_report)

    rows = mcp_server.get_trial_balance(from_date="1-Apr-24", to_date="31-Mar-25")

    assert captured["report_name"] == "Trial Balance"
    assert captured["static_vars"]["SVFROMDATE"] == "1-Apr-24"
    assert captured["static_vars"]["SVTODATE"] == "31-Mar-25"
    assert captured["static_vars"]["SVCOMPANY"] == "Modi Chemplast Materials Pvt Ltd"

    assert len(rows) == 3
    assert rows[0] == {"ACCOUNTNAME": "Capital Account", "CLOSINGDR": "", "CLOSINGCR": "1500000.00"}
    assert rows[1] == {"ACCOUNTNAME": "Current Assets", "CLOSINGDR": "845000.50", "CLOSINGCR": ""}
    # Uniform schema: every row has every key so PyArrow/DuckDB get stable columns
    for row in rows:
        assert set(row.keys()) == {"ACCOUNTNAME", "CLOSINGDR", "CLOSINGCR"}


def test_get_trial_balance_omits_optional_dates(monkeypatch):
    captured = {}

    def fake_report(port, report_name, static_vars):
        captured["static_vars"] = static_vars
        return TRIAL_BALANCE_XML

    monkeypatch.setattr(mcp_server.tally_connector, "execute_read_only_report", fake_report)

    mcp_server.get_trial_balance()
    assert "SVFROMDATE" not in captured["static_vars"]
    assert "SVTODATE" not in captured["static_vars"]


def test_get_stock_summary_parses_and_remaps(monkeypatch):
    captured = {}

    def fake_report(port, report_name, static_vars):
        captured["report_name"] = report_name
        captured["static_vars"] = static_vars
        return STOCK_SUMMARY_XML

    monkeypatch.setattr(mcp_server.tally_connector, "execute_read_only_report", fake_report)

    rows = mcp_server.get_stock_summary(to_date="31-Mar-25")

    assert captured["report_name"] == "Stock Summary"
    assert captured["static_vars"]["SVTODATE"] == "31-Mar-25"

    assert len(rows) == 2
    assert rows[0] == {
        "STOCKITEM": "Caustic Soda",
        "CLOSINGQTY": "120",
        "CLOSINGUNIT": "kg",
        "CLOSINGRATE": "55.00/kg",
        "CLOSINGVALUE": "6600.00",
    }
    assert rows[1]["STOCKITEM"] == "Soda Ash"
    assert rows[1]["CLOSINGQTY"] == "40"
    assert rows[1]["CLOSINGVALUE"] == "1300.00"


def test_get_stock_summary_handles_missing_qty(monkeypatch):
    xml = """
    <ENVELOPE>
      <DSPACCNAME><DSPDISPNAME>Ghost Item</DSPDISPNAME></DSPACCNAME>
      <DSPSTKINFO><DSPSTKCL>
        <DSPCLAMT><DSPCLAMTA>99.00</DSPCLAMTA></DSPCLAMT>
      </DSPSTKCL></DSPSTKINFO>
    </ENVELOPE>
    """
    monkeypatch.setattr(mcp_server.tally_connector, "execute_read_only_report", lambda *a: xml)
    rows = mcp_server.get_stock_summary()
    assert rows[0]["CLOSINGQTY"] == ""
    assert rows[0]["CLOSINGUNIT"] == ""
    assert rows[0]["CLOSINGVALUE"] == "99.00"
