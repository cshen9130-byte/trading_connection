path = r"C:\mom_trading\follow_rx000.log"
text = open(path, encoding="utf-8", errors="replace").read()
mark = text.rfind("A memory re-read cannot start a follow")
print("armed_mark", mark >= 0)
chunk = text[mark - 200:] if mark >= 0 else text[-1500:]
lines = []
for line in chunk.splitlines():
    if any(key in line for key in ("ARMED", "insert", " new ", "skip ", "reject", "pair ", "Traceback")):
        lines.append(line)
print("\n".join(lines[-30:]) if lines else "no action lines")
