# -*- coding: utf-8 -*-
import os

root = r"C:\mom_trading\ronghang\log_files\logfiles-2026\12\2026-12-10"
needles = ("536877755", "536877757", "rb2701", "rb2705", "QryOrder [rx000]")
count = 0
for name in os.listdir(root):
    if not name.endswith(".log"):
        continue
    path = os.path.join(root, name)
    with open(path, "rb") as handle:
        for raw in handle:
            line = raw.decode("gbk", "replace")
            if "14:2" not in line and "14:3" not in line:
                continue
            if "rx000" not in line:
                continue
            if any(token in line for token in ("QryOrder", "rb270", "53687775")):
                if count < 40:
                    print(name[:18], line.strip()[:260])
                count += 1
print("matched", count)
