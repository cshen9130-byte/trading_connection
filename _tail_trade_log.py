# -*- coding: utf-8 -*-
import os
import time

day = time.strftime("%Y-%m-%d")
year, month, _day = day.split("-")
directory = r"C:\mom_trading\ronghang\log_files\logfiles-%s\%s\%s" % (year, month, day)
files = []
for name in os.listdir(directory):
    if name.startswith("Rohonlog"):
        path = os.path.join(directory, name)
        files.append(path)
hits = []
for path in files:
    with open(path, "rb") as handle:
        for raw in handle:
            if b"ReqQryTrade [rx388]" in raw or (b"OnRspQryTrade" in raw and b"rx388" in raw):
                hits.append(raw)
print("rx388_trade_lines", len(hits), flush=True)
for raw in hits[-15:]:
    print(raw.decode("gbk", "replace").strip()[:260], flush=True)
