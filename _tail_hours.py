import time
path = r"C:\mom_trading\follow_rx000.log"
text = open(path, encoding="utf-8", errors="replace").read()
mark = text.rfind("2026-12-10 15:47:51 ARMED")
time.sleep(75)
text = open(path, encoding="utf-8", errors="replace").read()
chunk = text[mark:] if mark >= 0 else text[-2000:]
lines = []
for line in chunk.splitlines():
    if any(key in line for key in ("insert", " new ", "skip ", "reject", "trading hours")):
        lines.append(line)
print("\n".join(lines) if lines else "no orders after arm")
