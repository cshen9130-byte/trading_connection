# -*- coding: utf-8 -*-
import os
import subprocess

command = (
    "Get-CimInstance Win32_Process | "
    "Where-Object { $_.ProcessId -eq 6836 -or $_.Name -match 'python|Rohon' } | "
    "ForEach-Object { '{0} {1} parent={2} {3}' -f $_.ProcessId, $_.Name, $_.ParentProcessId, $_.CommandLine }"
)
print(subprocess.check_output(["powershell", "-NoProfile", "-Command", command], text=True, errors="replace"))
path = r"C:\mom_trading\follow_rx000.log"
size = os.path.getsize(path)
print("log_bytes", size, "mtime", os.path.getmtime(path))
with open(path, "rb") as handle:
    handle.seek(max(0, size - 1500))
    print(handle.read().decode("utf-8", "replace")[-1200:])
