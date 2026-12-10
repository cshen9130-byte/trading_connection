# -*- coding: utf-8 -*-
path = r"C:\mom_trading\follow_rx000.log"
text = open(path, encoding="utf-8", errors="replace").read()
start = text.rfind("2026-12-10 15:27")
chunk = text[start:] if start >= 0 else ""
lines = []
for line in chunk.splitlines():
    if any(key in line for key in ("new ", "insert", "pair ", "skip ", "reject", "md watch", "order ref")):
        lines.append(line)
print("\n".join(lines[-40:]) if lines else "none")
print("CHUNK_LEN", len(chunk.splitlines()))
