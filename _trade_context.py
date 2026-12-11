# -*- coding: utf-8 -*-
import os
import time

day = time.strftime("%Y-%m-%d")
year, month, _day = day.split("-")
directory = r"C:\mom_trading\ronghang\log_files\logfiles-%s\%s\%s" % (year, month, day)
lines = []
for name in os.listdir(directory):
    if not name.startswith("Rohonlog"):
        continue
    path = os.path.join(directory, name)
    with open(path, "rb") as handle:
        file_lines = handle.read().splitlines()
    for index, raw in enumerate(file_lines):
        if b"ReqQryTrade [rx388]" in raw:
            lines.append((path, index, file_lines))
print("requests", len(lines), flush=True)
if not lines:
    raise SystemExit(0)
path, index, file_lines = lines[-1]
print("at", path, index, flush=True)
for raw in file_lines[index:index + 40]:
    print(raw.decode("gbk", "replace").strip()[:260], flush=True)
