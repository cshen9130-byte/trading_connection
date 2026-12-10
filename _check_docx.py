import glob
import os

from docx import Document

matches = glob.glob(r"d:\coding\mom_trading_server\*.docx")
print(matches)
path = matches[0]
print("size", os.path.getsize(path))
document = Document(path)
print("paras", len(document.paragraphs), "tables", len(document.tables))
print(document.paragraphs[0].text)
print(document.paragraphs[2].text[:60])
print("--- table1 ---")
for row in document.tables[0].rows:
    print(" | ".join(cell.text for cell in row.cells))
print("--- last paras ---")
for para in document.paragraphs[-4:]:
    print(para.text[:80])
