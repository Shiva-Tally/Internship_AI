import sys
sys.path.append('src')
from tally_connector import execute_read_only_report

xml_res = execute_read_only_report(9000, 'Stock Summary', {'SVCOMPANY': 'Modi Chemplast Materials Pvt Ltd', 'EXPLODEFLAG': 'Yes'})
with open('scratch/tally_dump.xml', 'w', encoding='utf-8') as f:
    f.write(xml_res)
