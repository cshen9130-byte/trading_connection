# -*- coding: utf-8 -*-
import os
import re

root = r"C:\mom_trading\ronghang\log_files\logfiles-2026\12\2026-12-10"
pat = re.compile(r"OnRtn[A-Za-z]+|ReqQry[A-Za-z]+|OnRsp[A-Za-z]+")
counts = {}
for name in os.listdir(root):
    if not name.endswith(".log"):
        continue
    path = os.path.join(root, name)
    with open(path, "rb") as handle:
        for raw in handle:
            line = raw.decode("gbk", "replace")
            for match in pat.findall(line):
                counts[match] = counts.get(match, 0) + 1
for key in sorted(counts, key=counts.get, reverse=True):
    print("%6d %s" % (counts[key], key))
