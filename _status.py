# -*- coding: utf-8 -*-
import os
import subprocess
import time

command = (
    "Get-CimInstance Win32_Process | "
    "Where-Object { $_.Name -match 'python|Rohon' } | "
    "ForEach-Object { '{0} {1} parent={2} {3}' -f $_.ProcessId, $_.Name, $_.ParentProcessId, $_.CommandLine }"
)
print(subprocess.check_output(["powershell", "-NoProfile", "-Command", command], text=True, errors="replace"))

path = r"C:\mom_trading\follow_rx000.log"
print("log_bytes", os.path.getsize(path))
print("log_age_s", round(time.time() - os.path.getmtime(path), 1))

seen_arm = 0
counts = {}
last = {}
queries = []
keys = (
    "ARMED",
    "alive ",
    "rx222 insert",
    "rx222 order",
    "rx222 cancel",
    "rx222 fill",
    " new ",
    "adjust ",
    "skip ",
    "Traceback",
    "risk client exited",
    "disconnected",
    "login failed",
    "UnicodeDecode",
)
with open(path, "r", encoding="utf-8", errors="replace") as handle:
    for line in handle:
        if "11:17:36 ARMED" in line:
            seen_arm += 1
            continue
        if seen_arm < 1:
            continue
        if "order query " in line:
            part = line.split("order query ", 1)[-1].split("ms", 1)[0].strip()
            try:
                queries.append(float(part))
            except ValueError:
                pass
        for key in keys:
            if key in line:
                counts[key] = counts.get(key, 0) + 1
                last[key] = line.strip()[:220]

print("after_restart")
for key in keys:
    print(counts.get(key, 0), key)
    if last.get(key):
        print(" ", last[key])
if queries:
    recent = queries[-300:]
    ordered = sorted(recent)
    n = len(ordered)
    print(
        "recent_queries", n,
        "min", ordered[0],
        "p50", ordered[n // 2],
        "p90", ordered[min(n - 1, int(n * 0.9))],
        "max", ordered[-1],
    )
print("--- tail ---")
with open(path, "rb") as handle:
    handle.seek(max(0, os.path.getsize(path) - 900))
    print(handle.read().decode("utf-8", "replace")[-800:])
