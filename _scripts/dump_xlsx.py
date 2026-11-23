
import sys
from openpyxl import load_workbook

path = sys.argv[1]
wb = load_workbook(path, data_only=True)
print("SHEETS:", wb.sheetnames)
for name in wb.sheetnames:
    ws = wb[name]
    print("\n===== SHEET:", name, "dims:", ws.dimensions, "max_row:", ws.max_row, "max_col:", ws.max_column, "=====")
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 200), max_col=min(ws.max_column, 30)):
        vals = []
        for c in row:
            v = c.value
            if v is None:
                vals.append("")
            else:
                vals.append(str(v).replace("\n", "\\n").strip())
        if any(v != "" for v in vals):
            print(row[0].row, "|", " | ".join(vals))
