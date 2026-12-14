# -*- coding: utf-8 -*-
"""Carry desk API calls to the local quant service.

This process runs on the trading server. It calls out to the website.
Nothing on the laptop opens SSH, and quant_service stays on 127.0.0.1.
"""

from __future__ import annotations

import base64
import json
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

GATE = "https://8.154.33.143/api/desk/quant"
UPSTREAM = "http://127.0.0.1:8771"
LOG_PATH = Path(r"C:\mom_trading\quant_bridge.log")


def _log(text: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n"
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text or "") + pad)


def _gate(path: str, payload: dict, timeout: float) -> dict:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        GATE + path,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _call(job: dict) -> tuple[int, bytes]:
    path = str(job.get("path") or "")
    query = str(job.get("query") or "")
    method = str(job.get("method") or "GET")
    url = UPSTREAM + path + (("?" + query) if query else "")
    raw = _b64_decode(str(job.get("body") or ""))
    headers = {"Accept": "application/json"}
    data = None
    if method == "POST":
        headers["Content-Type"] = "application/json"
        data = raw
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return response.getcode(), response.read(200000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(200000)


def main() -> None:
    _log("bridge started")
    while True:
        try:
            message = _gate("/bridge/poll", {}, 40)
        except Exception:
            _log(traceback.format_exc().splitlines()[-1])
            time.sleep(2)
            continue
        job = message.get("job") if isinstance(message, dict) else None
        if not isinstance(message, dict) or not message.get("ok") or message.get("idle") or not isinstance(job, dict):
            continue
        try:
            code, body = _call(job)
            _gate("/bridge/result", {"id": job.get("id"), "code": code, "body": _b64(body)}, 20)
        except Exception:
            _log(traceback.format_exc().splitlines()[-1])
            time.sleep(1)


if __name__ == "__main__":
    main()
