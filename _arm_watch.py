# -*- coding: utf-8 -*-
"""Restart the follower and print the new arm result."""
import os
import subprocess
import time

LOG = r"C:\mom_trading\follow_rx000.log"
start = os.path.getsize(LOG) if os.path.exists(LOG) else 0
subprocess.check_call(["python", "-u", r"C:\mom_trading\start_follow.py"])
deadline = time.time() + 80
keys = ("ARMED", "Traceback", "Error", "skip close", "rx222 insert", "login", "baseline", "Held", "SystemExit", "risk client")
while time.time() < deadline:
    time.sleep(2)
    with open(LOG, "rb") as handle:
        handle.seek(start)
        chunk = handle.read().decode("utf-8", "replace")
    if "ARMED" in chunk or "Traceback" in chunk or "SystemExit" in chunk:
        lines = [line for line in chunk.splitlines() if any(key in line for key in keys)]
        print("\n".join(lines[-50:]))
        raise SystemExit(0)
print("timeout")
with open(LOG, "rb") as handle:
    handle.seek(start)
    print(handle.read().decode("utf-8", "replace")[-2000:])
raise SystemExit(1)
