import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.tally_connector import execute_read_only_report

raw_xml = execute_read_only_report(9000, "Bills Receivable", {"SVLEDGERNAME": "Aquatech System", "SVFROMDATE": "20240401", "SVTODATE": "20260331"})
# Print 1500 chars to see both 613 and MCPMPL/1206/15-16
print(raw_xml[:1500])
