# -*- coding: utf-8 -*-
"""Start the follower after a reboot and keep this process alive with it.

A boot task must not exit after spawning the follower. Task Scheduler would
treat that as completion and can stop the child. This process waits until the
follower exits, then returns its code so the task can start it again.
"""
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, r"C:\mom_trading")
from query_balance import load_config

ROOT = r"C:\mom_trading"
SCRIPT = os.path.join(ROOT, "follow_rx000.py")
LOG_PATH = os.path.join(ROOT, "follow_rx000.log")
CONFIG_PATH = os.path.join(ROOT, "congfig_rx222.txt")


def log(msg):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print("%s boot %s" % (stamp, msg), flush=True)


def follower_running():
    command = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "ForEach-Object { '{0}`t{1}' -f $_.ProcessId, $_.CommandLine }"
    )
    try:
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", command],
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return False
    for line in output.splitlines():
        if "follow_rx000.py" not in line:
            continue
        pid = line.split("`t", 1)[0].strip()
        if pid.isdigit() and int(pid) != os.getpid():
            return True
    return False


def front_endpoint():
    cfg = load_config(CONFIG_PATH)
    front = cfg.get("trade_front") or ""
    if not front.startswith("tcp://"):
        return "", 0
    host, _, port = front[len("tcp://"):].partition(":")
    try:
        return host, int(port)
    except ValueError:
        return host, 0


def wait_for_front():
    host, port = front_endpoint()
    if not host or not port:
        log("trade front is missing, starting anyway")
        return
    deadline = time.time() + 300
    while time.time() < deadline:
        try:
            sock = socket.create_connection((host, port), 5)
            sock.close()
            log("trade front reachable %s:%s" % (host, port))
            return
        except OSError as exc:
            log("trade front not ready %s:%s %s" % (host, port, exc.__class__.__name__))
            time.sleep(5)
    log("trade front still closed, starting anyway")


def main():
    if follower_running():
        log("follower already running, leave it")
        return 0
    wait_for_front()
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    log_handle = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    log("starting follower")
    proc = subprocess.Popen(
        [sys.executable, "-u", SCRIPT],
        cwd=ROOT,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        env=env,
    )
    code = proc.wait()
    log("follower exited %s" % code)
    return code if code else 0


if __name__ == "__main__":
    sys.exit(main() or 0)
