# -*- coding: utf-8 -*-
"""One SimNow login using the password in ctpdemo.txt."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG = Path(r"D:\coding\mom_trading_server\ctpdemo.txt")
PY = Path(r"D:\coding\ronghang_ctp_connection\.venv312\Scripts\python.exe")
SCRIPT = Path(r"D:\coding\mom_trading_server\scripts\test_ronghang_simnow_login.py")


def main() -> int:
    text = CONFIG.read_text(encoding="utf-8")
    password = re.search(r"password:\s*(\S+)", text, re.I)
    user = re.search("\u6295\u8d44\u8005\u4ee3\u7801\\s*(\\S+)", text)
    broker = re.search("\u7ecf\u7eaa\u516c\u53f8\u4ee3\u7801\\s*(\\S+)", text)
    if not (password and user and broker):
        print("ctpdemo.txt is missing password, investor code, or broker", file=sys.stderr)
        return 2
    print(
        f"user={user.group(1)} broker={broker.group(1)} "
        f"password_len={len(password.group(1))} front=tcp://182.254.243.31:40001",
        flush=True,
    )
    env = os.environ.copy()
    env["CTP_PASSWORD"] = password.group(1)
    cmd = [
        str(PY), "-u", str(SCRIPT),
        "-p", "simnow1",
        "--front", "tcp://182.254.243.31:40001",
        "--user", user.group(1),
        "--broker", broker.group(1),
        "--query-account",
        "--skip-dll-staging",
        "--timeout", "20",
    ]
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
