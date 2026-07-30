"""
Deterministic mock Tally data generator for offline regression runs.

Builds Tally-shaped XML responses for all 6 read-only reports using the REAL
chart of accounts from db/coa_cache.db, so RAG grounding and ledger-specific
queries behave like they do against live TallyPrime.

Everything is seeded per party name, so repeated runs (and repeated calls for
the same ledger) return identical data.
"""
import os
import random
import sqlite3
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "db", "coa_cache.db")

# Fixed "today" so BILLOVERDUE ages are stable across runs
TODAY = date(2026, 1, 1)
DATA_START = date(2024, 4, 1)
DATA_END = date(2025, 12, 31)


def _fmt(d: date) -> str:
    # Tally format, single-digit days without leading zeros: 1-Apr-24
    return f"{d.day}-{d.strftime('%b')}-{d.strftime('%y')}"


def _query_db(sql, params=()):
    con = sqlite3.connect(DB_PATH)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _parties(group_like: str, limit: int):
    rows = _query_db(
        "SELECT name FROM ledgers WHERE parent_group LIKE ? ORDER BY name LIMIT ?",
        (f"%{group_like}%", limit),
    )
    return [r[0] for r in rows]


def _bills_for_party(party: str, sign: int, salt: str):
    """Generates 1-6 deterministic bills for a party. sign=-1 payable, +1 receivable."""
    rng = random.Random(f"{party}|{salt}")
    bills = []
    for i in range(rng.randint(1, 6)):
        bill_date = DATA_START + timedelta(days=rng.randint(0, (DATA_END - DATA_START).days))
        due = bill_date + timedelta(days=rng.choice([0, 15, 30, 45, 60]))
        overdue = max((TODAY - due).days, 0)
        amount = round(rng.uniform(150, 250000), 2) * sign
        ref = f"MODI/{bill_date.strftime('%y')}-{int(bill_date.strftime('%y')) + 1}/{rng.randint(1, 999)}"
        bills.append({
            "BILLDATE": _fmt(bill_date),
            "BILLREF": ref,
            "BILLPARTY": party,
            "BILLDUE": _fmt(due),
            "BILLOVERDUE": str(overdue),
            "BILLCL": f"{amount:.2f}",
        })
    # ~30% of parties carry an unadjusted 'On Account' balance with a future date
    if rng.random() < 0.30:
        future = TODAY + timedelta(days=rng.randint(10, 90))
        amount = round(rng.uniform(100, 50000), 2) * sign
        bills.append({
            "BILLDATE": _fmt(future),
            "BILLREF": "On Account",
            "BILLPARTY": party,
            "BILLDUE": _fmt(future),
            "BILLOVERDUE": "0",
            "BILLCL": f"{amount:.2f}",
        })
    return bills


def _bills_to_xml(bills) -> str:
    from xml.sax.saxutils import escape
    parts = ["<ENVELOPE>"]
    for b in bills:
        # BILLDATE first: it is the record start tag for the leaf-node parser
        for key in ("BILLDATE", "BILLREF", "BILLPARTY", "BILLDUE", "BILLOVERDUE", "BILLCL"):
            parts.append(f"<{key}>{escape(b[key])}</{key}>")
    parts.append("</ENVELOPE>")
    return "\n".join(parts)


def _party_sign(party: str) -> int:
    rows = _query_db("SELECT parent_group FROM ledgers WHERE name = ?", (party,))
    if rows and "creditor" in (rows[0][0] or "").lower():
        return -1
    return 1


def bills_payable_xml() -> str:
    bills = []
    for p in _parties("Creditor", 120):
        bills.extend(_bills_for_party(p, -1, "payable"))
    return _bills_to_xml(bills)


def bills_receivable_xml() -> str:
    bills = []
    for p in _parties("Debtor", 120):
        bills.extend(_bills_for_party(p, +1, "receivable"))
    return _bills_to_xml(bills)


def ledger_outstandings_xml(ledger_name: str) -> str:
    sign = _party_sign(ledger_name)
    salt = "payable" if sign == -1 else "receivable"
    return _bills_to_xml(_bills_for_party(ledger_name, sign, salt))


def group_outstandings_xml(group_name: str) -> str:
    parties = _parties(group_name.replace("Sundry ", ""), 40) or _parties("Debtor", 40)
    sign = -1 if "creditor" in group_name.lower() else 1
    salt = "payable" if sign == -1 else "receivable"
    bills = []
    for p in parties:
        bills.extend(_bills_for_party(p, sign, salt))
    return _bills_to_xml(bills)


def trial_balance_xml() -> str:
    from xml.sax.saxutils import escape
    rows = _query_db(
        "SELECT DISTINCT parent_group FROM ledgers WHERE parent_group != '' ORDER BY parent_group LIMIT 25"
    )
    parts = ["<ENVELOPE>"]
    for (grp,) in rows:
        rng = random.Random(f"tb|{grp}")
        amount = round(rng.uniform(10000, 5000000), 2)
        is_debit = rng.random() < 0.5
        dr = f"{amount:.2f}" if is_debit else ""
        cr = "" if is_debit else f"{amount:.2f}"
        parts.append(f"<DSPACCNAME><DSPDISPNAME>{escape(grp)}</DSPDISPNAME></DSPACCNAME>")
        parts.append(
            "<DSPACCINFO>"
            f"<DSPCLDRAMT><DSPCLDRAMTA>{dr}</DSPCLDRAMTA></DSPCLDRAMT>"
            f"<DSPCLCRAMT><DSPCLCRAMTA>{cr}</DSPCLCRAMTA></DSPCLCRAMT>"
            "</DSPACCINFO>"
        )
    parts.append("</ENVELOPE>")
    return "\n".join(parts)


def stock_summary_xml() -> str:
    from xml.sax.saxutils import escape
    rows = _query_db("SELECT name FROM stock_items ORDER BY name LIMIT 40")
    items = [r[0] for r in rows] or [
        "Caustic Soda Flakes", "Soda Ash Dense", "Citric Acid Monohydrate",
        "Hydrogen Peroxide 50%", "Sodium Metabisulphite", "Acetic Acid Glacial",
        "PVC Resin K67", "HDPE Granules", "Titanium Dioxide Rutile", "Zinc Oxide",
    ]
    parts = ["<ENVELOPE>"]
    for item in items:
        rng = random.Random(f"stock|{item}")
        qty = rng.randint(5, 2000)
        rate = round(rng.uniform(8, 900), 2)
        value = round(qty * rate, 2)
        parts.append(f"<DSPACCNAME><DSPDISPNAME>{escape(item)}</DSPDISPNAME></DSPACCNAME>")
        parts.append(
            "<DSPSTKINFO><DSPSTKCL>"
            f"<DSPCLQTY>{qty} kg</DSPCLQTY>"
            f"<DSPCLRATE>{rate:.2f}/kg</DSPCLRATE>"
            f"<DSPCLAMT><DSPCLAMTA>{value:.2f}</DSPCLAMTA></DSPCLAMT>"
            "</DSPSTKCL></DSPSTKINFO>"
        )
    parts.append("</ENVELOPE>")
    return "\n".join(parts)


def build_report(port: int, report_name: str, static_vars: dict) -> str:
    """Drop-in replacement for tally_connector.execute_read_only_report."""
    name = report_name.strip().lower()
    if name == "bills payable":
        return bills_payable_xml()
    if name == "bills receivable":
        return bills_receivable_xml()
    if name == "ledger outstandings":
        return ledger_outstandings_xml(static_vars.get("LEDGERNAME", ""))
    if name == "group outstandings":
        return group_outstandings_xml(static_vars.get("GROUPNAME", ""))
    if name == "trial balance":
        return trial_balance_xml()
    if name == "stock summary":
        return stock_summary_xml()
    raise ValueError(f"Mock Tally has no fixture for report: {report_name}")
