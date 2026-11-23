
import sys, io, os
from openpyxl import load_workbook
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

out_dir = sys.argv[1]
src = sys.argv[2]
os.makedirs(out_dir, exist_ok=True)

def dump_xlsx(path, name):
    wb = load_workbook(path, data_only=True)
    lines = []
    for sn in wb.sheetnames:
        ws = wb[sn]
        lines.append("===== SHEET: %s dims=%s =====" % (sn, ws.dimensions))
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 300), max_col=min(ws.max_column, 40)):
            vals = []
            for c in row:
                v = c.value
                vals.append("" if v is None else str(v).replace("\n", "\\n").strip())
            if any(v != "" for v in vals):
                lines.append("%d | %s" % (row[0].row, " | ".join(vals)))
        lines.append("")
    with io.open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

def iter_block_items(parent):
    from docx.oxml.ns import qn
    body = parent.element.body
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            yield Paragraph(child, parent)
        elif child.tag == qn('w:tbl'):
            yield Table(child, parent)

def dump_docx(path, name):
    doc = Document(path)
    lines = []
    ti = 0
    for block in iter_block_items(doc):
        if isinstance(block, Paragraph):
            t = block.text.strip()
            if t:
                lines.append("[%s] %s" % (block.style.name, t))
        else:
            ti += 1
            lines.append("--- TABLE %d (%dx%d) ---" % (ti, len(block.rows), len(block.columns)))
            for r in block.rows:
                cells = [c.text.replace("\n", " / ").strip() for c in r.cells]
                lines.append("  | " + " | ".join(cells))
            lines.append("--- END TABLE %d ---" % ti)
    with io.open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

dump_xlsx(os.path.join(src, "01_甘特图进度计划.xlsx"), "01_gantt.txt")
dump_xlsx(os.path.join(src, "02_项目风险清单与应对策略.xlsx"), "02_risks.txt")
for fn, out in [("03_系统架构设计文档.docx","03_arch.txt"),
                ("04_数据库设计文档.docx","04_db.txt"),
                ("05_接口设计文档.docx","05_api.txt"),
                ("06_配置基线说明.docx","06_config.txt"),
                ("07_AI质检记录.docx","07_qa.txt")]:
    try:
        dump_docx(os.path.join(src, fn), out)
    except Exception as e:
        print("FAIL", fn, e)
print("DONE")
