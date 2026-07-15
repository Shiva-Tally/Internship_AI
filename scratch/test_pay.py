import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.tally_connector import execute_read_only_report

raw_xml = execute_read_only_report(9000, "Bills Payable", {"SVFROMDATE": "20240401", "SVTODATE": "20260331"})
print(raw_xml[:1000])
