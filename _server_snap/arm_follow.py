# -*- coding: utf-8 -*-
"""Start follow_rx000.py detached, appending its log. Does not send an order."""
import os
import subprocess

python = r"C:\Program Files\Python312\python.exe"
script = r"C:\mom_trading\follow_rx000.py"
log_path = r"C:\mom_trading\follow_rx000.log"
env = os.environ.copy()
env["PYTHONIOENCODING"] = "utf-8"
flags = 0x01000000 | 0x00000008 | 0x00000200
log_handle = open(log_path, "a", encoding="utf-8", buffering=1)
proc = subprocess.Popen(
    [python, "-u", script],
    cwd=r"C:\mom_trading",
    creationflags=flags,
    stdout=log_handle,
    stderr=subprocess.STDOUT,
    env=env,
)
print("follower started pid=%s" % proc.pid)
