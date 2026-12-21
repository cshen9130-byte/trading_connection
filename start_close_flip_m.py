# -*- coding: utf-8 -*-
"""Start the m2705/m2709 close-and-flip watcher so it keeps running after this process exits."""
import os
import subprocess
import sys

ROOT = r"C:\mom_trading"
SCRIPT = os.path.join(ROOT, "close_flip_m2705_m2709.py")
LOG_PATH = os.path.join(ROOT, "close_flip_m.log")


def existing():
    command = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "ForEach-Object { '{0}`t{1}' -f $_.ProcessId, $_.CommandLine }"
    )
    output = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", command],
        text=True,
        errors="replace",
    )
    found = []
    for line in output.splitlines():
        if "close_flip_m2705_m2709.py" not in line:
            continue
        pid = line.split("`t", 1)[0].strip()
        if pid.isdigit() and int(pid) != os.getpid():
            found.append(int(pid))
    return found


def main():
    running = existing()
    if running:
        print("watcher already running pid=%s" % running[0], flush=True)
        return
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    flags = 0x01000000 | 0x00000008 | 0x00000200
    log_handle = open(os.path.join(ROOT, "close_flip_m.out"), "a", encoding="utf-8", buffering=1)
    proc = subprocess.Popen(
        [sys.executable, "-u", SCRIPT],
        cwd=ROOT,
        creationflags=flags,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        env=env,
    )
    print("watcher started pid=%s log=%s" % (proc.pid, LOG_PATH), flush=True)


if __name__ == "__main__":
    main()
