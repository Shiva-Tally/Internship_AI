import openpyxl

wb = openpyxl.load_workbook("queries.xlsx")
sheet = wb.active
for r in range(1, 40):
    val = sheet.cell(row=r, column=1).value
    if val:
        print(f"{r}: {val}")
