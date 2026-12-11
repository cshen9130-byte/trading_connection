# -*- coding: utf-8 -*-
"""Start the one-time pb night close detached. Does not send an order itself."""
import subprocess

python = r"C:\Program Files\Python312\python.exe"
script = r"C:\mom_trading\close_pb_night.py"
log_path = r"C:\mom_trading\close_pb_night.log"
flags = 0x01000000 | 0x00000008 | 0x00000200
log_handle = open(log_path, "a", encoding="utf-8", buffering=1)
proc = subprocess.Popen(
    [python, "-u", script],
    cwd=r"C:\mom_trading",
    creationflags=flags,
    stdout=log_handle,
    stderr=subprocess.STDOUT,
)
print("armed pid=%s" % proc.pid)
