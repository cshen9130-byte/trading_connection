# -*- coding: utf-8 -*-
"""Print non-secret fields from a CTP config. Never prints password or auth code."""
import hashlib
import os
import sys

sys.path.insert(0, r"C:\mom_trading")
from query_balance import load_config

path = sys.argv[1]
cfg = load_config(path)
def digest(value):
    raw = (value or "").encode("utf-8")
    return "%s:%s" % (len(raw), hashlib.sha256(raw).hexdigest()[:8])

print("path", path)
print("exists", os.path.isfile(path), "bytes", os.path.getsize(path) if os.path.isfile(path) else 0)
print("userid", cfg.get("userid"))
print("appid", cfg.get("appid"))
print("broker", cfg.get("broker_id"))
print("front", cfg.get("trade_front"))
print("password", digest(cfg.get("password")))
print("auth", digest(cfg.get("auth_code")))
