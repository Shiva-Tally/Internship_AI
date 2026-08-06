import sys
sys.path.append('src')
from tally_connector import execute_read_only_report

static_vars = {
    "SVCOMPANY": "Modi Chemplast Materials Pvt Ltd",
    "STOCKITEMNAME": "110MM FLANGE PP-STEEL ANSI #150",
    "EXPLODEFLAG": "Yes"
}

for report in ["Stock Vouchers", "Item Vouchers", "Stock Item Monthly Summary", "Item Monthly Summary"]:
    try:
        print(f"Trying {report}...")
        xml_res = execute_read_only_report(9000, report, static_vars)
        if "Could not find" not in xml_res:
            print(f"Success on {report}! XML Length:", len(xml_res))
            with open(f"scratch/{report.replace(' ', '_')}.xml", "w", encoding="utf-8") as f:
                f.write(xml_res)
    except Exception as e:
        pass
