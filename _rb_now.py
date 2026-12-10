# -*- coding: utf-8 -*-
path = r"C:\mom_trading\follow_rx000.log"
with open(path, "r", encoding="utf-8", errors="replace") as handle:
    for line in handle:
        if line[:19] < "2026-12-10 14:30:00":
            continue
        if any(token in line for token in ("rx222 insert", " new ", "skip ", "rx222 order ref=", "rx222 fill", "rx222 cancel")):
            print(line.strip()[:240])
