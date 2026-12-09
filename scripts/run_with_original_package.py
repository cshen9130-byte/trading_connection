# -*- coding: utf-8 -*-
"""Retry the live front after putting the original venv's Ronghang DLL where the binding loads it."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(r"D:\coding\ronghang_ctp_connection\.venv\Lib\site-packages\openctp_ctp")
LIBS = Path(r"D:\coding\ronghang_ctp_connection\.venv312\Lib\site-packages\openctp_ctp.libs")
HASHED = LIBS / "thosttraderapi_se-5906db0c1e76dd2e0484413dad8ebc61.dll"
BACKUP = LIBS / "thosttraderapi_se-5906db0c1e76dd2e0484413dad8ebc61.stock.dll"
CONFIG = Path(r"D:\coding\mom_trading_server\congfig.txt")
PY = Path(r"D:\coding\ronghang_ctp_connection\.venv312\Scripts\python.exe")
SCRIPT = Path(r"D:\coding\mom_trading_server\scripts\test_ronghang_simnow_login.py")


def short_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def main() -> int:
    text = CONFIG.read_text(encoding="utf-8")
    appid = re.search(r"appid:\s*(\S+)", text, re.I)
    auth = re.search(r"auth code:\s*(\S+)", text, re.I)
    account = re.search("\u8d26\u6237\\s+(\\S+)\\s+\u5bc6\u7801\\s+(\\S+)", text)
    if not (appid and auth and account):
        print("config is missing the live account", file=sys.stderr)
        return 2
    if not BACKUP.exists():
        shutil.copy2(HASHED, BACKUP)
    shutil.copy2(SRC / "thosttraderapi_se.dll", HASHED)
    for name in ("RohonBaseV64.dll", "WinDataCollect.dll", "msvcr100.dll", "msvcp100.dll", "mfc100.dll"):
        shutil.copy2(SRC / name, LIBS / name)
    print(f"loaded-file hash={short_hash(HASHED)} size={HASHED.stat().st_size}", flush=True)
    print(f"user={account.group(1)} front=tcp://47.100.188.5:51001", flush=True)
    env = os.environ.copy()
    env["CTP_APP_ID"] = appid.group(1)
    env["CTP_AUTH_CODE"] = auth.group(1)
    env["CTP_PASSWORD"] = account.group(2)
    cmd = [
        str(PY), "-u", str(SCRIPT),
        "--front", "tcp://47.100.188.5:51001",
        "--broker", "RohonReal",
        "--user", account.group(1),
        "--query-account",
        "--skip-dll-staging",
        "--timeout", "25",
    ]
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
