import zipfile
import xml.etree.ElementTree as ET
import sys

def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        with zipfile.ZipFile('queries.xlsx') as z:
            # Parse shared strings to get all text in the excel
            ss_data = z.read('xl/sharedStrings.xml')
            root = ET.fromstring(ss_data)
            
            # The namespace for spreadsheetml
            ns = {'ns': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            
            # Find all <t> tags inside the shared strings
            queries = []
            for t in root.findall('.//ns:t', ns):
                text = t.text
                if text and len(text.strip()) > 5:  # filter out short cells
                    queries.append(text.strip())
            
            print(f"--- Found {len(queries)} potential queries in Excel file ---")
            for idx, q in enumerate(queries, 1):
                print(f"{idx}. {q}")
                
    except Exception as e:
        print(f"Error reading Excel file: {e}")

if __name__ == "__main__":
    main()
