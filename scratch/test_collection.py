import httpx

xml_payload = """
<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export Data</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>CustomBillsReceivable</ID>
    </HEADER>
    <BODY>
        <DESC>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION NAME="CustomBillsReceivable" TYPE="BillOutstanding">
                        <FETCH>*, BillDate, BillCreditPeriod, PartyLedgerName</FETCH>
                        <FILTER>LargeAmountFilter</FILTER>
                        <SORT>OldestFirst: $BillDate</SORT>
                    </COLLECTION>
                    <SYSTEM TYPE="Formulae" NAME="LargeAmountFilter">$ClosingBalance > 100000</SYSTEM>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>
"""

try:
    response = httpx.post("http://127.0.0.1:9000", content=xml_payload.encode("utf-8"), headers={"Content-Type": "application/xml"})
    with open("scratch/tally_collection_test.xml", "w", encoding="utf-8") as f:
        f.write(response.text)
    print("Saved response to scratch/tally_collection_test.xml")
except Exception as e:
    print("Error:", e)
