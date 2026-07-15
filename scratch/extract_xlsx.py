import zipfile
import xml.etree.ElementTree as ET

def read_xlsx_queries(filepath):
    queries = []
    try:
        with zipfile.ZipFile(filepath, 'r') as z:
            # Shared strings contains the text values in xlsx
            shared_strings = []
            if 'xl/sharedStrings.xml' in z.namelist():
                ss_content = z.read('xl/sharedStrings.xml')
                ss_root = ET.fromstring(ss_content)
                # Namespace for spreadsheetML
                ns = {'ns': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
                for t in ss_root.findall('.//ns:t', ns):
                    shared_strings.append(t.text)
            
            # Read sheet1 data
            sheet1_content = z.read('xl/worksheets/sheet1.xml')
            sheet1_root = ET.fromstring(sheet1_content)
            ns = {'ns': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            
            # Find cells
            for row in sheet1_root.findall('.//ns:row', ns):
                for cell in row.findall('ns:c', ns):
                    t = cell.get('t')
                    v_node = cell.find('ns:v', ns)
                    if v_node is not None:
                        val = v_node.text
                        if t == 's':  # Shared string reference
                            idx = int(val)
                            queries.append(shared_strings[idx])
                        else:
                            queries.append(val)
    except Exception as e:
        print(f"Error reading xlsx: {e}")
    return queries

if __name__ == "__main__":
    queries = read_xlsx_queries("queries.xlsx")
    # Print unique queries that look like natural language text (not headers or numbers)
    printed = set()
    for q in queries:
        q_str = str(q).strip()
        if len(q_str) > 15 and not q_str.startswith("http") and q_str not in printed:
            print(f"- {q_str}")
            printed.add(q_str)
