import xml.etree.ElementTree as ET
import os

xml_string = open(os.path.expanduser('~/tally_bills_payable_dump.xml'), encoding='utf-8').read()
root = ET.fromstring(xml_string)

leaves = []
for elem in root.iter():
    if len(list(elem)) == 0 and elem.text and elem.text.strip():
        leaves.append((elem.tag, elem.text.strip()))

records = []
current = {}
start_tags = {'BILLDATE', 'DSPVCHLEDACCOUNT', 'DSPVCHDATE'}

for tag, val in leaves:
    if tag in start_tags and tag in current:
        records.append(current)
        current = {}
        
    if tag not in current:
        current[tag] = val

if current:
    records.append(current)

print('Total records iter:', len(records))
