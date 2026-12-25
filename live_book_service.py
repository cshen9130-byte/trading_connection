# -*- coding: utf-8 -*-
"""Publish the trading server's Ronghang memory as the live desk book.

This process reads the risk client on this machine. It keeps the latest
snapshot on localhost and pushes that snapshot to the website gate. A desk
does not open this port, and it does not SSH here.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import socket
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
READER = HERE / "live_book"
if str(READER) not in sys.path:
    sys.path.insert(0, str(READER))

os.environ.setdefault("MOM_RONGHANG_CLIENT", r"C:\mom_trading\ronghang")

import live_positions as lp  # noqa: E402
import live_scan  # noqa: E402

HOST = "127.0.0.1"
PORT = 8772
GATE = "https://8.154.33.143/api/desk/quant/book/push"
LOG_PATH = HERE / "live_book.log"
PUSH_EVERY = 0.25
STALE_AFTER = 180

_lock = threading.Lock()
_book = {
    "ok": False,
    "error": "服务器融航还没有数据",
    "accounts": [],
    "positions": [],
    "fills": [],
    "trades": [],
    "orders": [],
    "local_orders": [],
    "elapsed": 0.0,
    "as_of": 0.0,
    "host": socket.gethostname(),
    "have_snapshot": False,
    "contracts": {"names": {}, "mults": {}, "exchanges": {}, "expiries": {}},
}


def _log_setup() -> None:
    logging.basicConfig(
        filename=str(LOG_PATH),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )


def _plain_maps(contracts: dict) -> dict:
    return {
        "names": dict(contracts.get("names") or {}),
        "mults": {key: float(value) for key, value in (contracts.get("mults") or {}).items()},
        "exchanges": dict(contracts.get("exchanges") or {}),
        "expiries": {key: int(value) for key, value in (contracts.get("expiries") or {}).items()},
    }


def load_contracts() -> dict:
    names: dict[str, str] = {}
    mults: dict[str, float] = {}
    exchanges: dict[str, str] = {}
    expiries: dict[str, int] = {}
    path = lp.config_path()
    if path is None:
        return {"names": names, "mults": mults, "exchanges": exchanges, "expiries": expiries}
    try:
        con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        con.text_factory = lambda raw: raw.decode("gbk", "replace") if isinstance(raw, (bytes, bytearray)) else raw
        for instrument, name, mult, exch, expiry in con.execute(
            "select InstrumentName, InstrumnetNames, volumemul, ExchangeID, ExpireDate from Instrument"
        ):
            if instrument and name:
                names[instrument] = name
            if instrument and mult:
                mults[instrument] = float(mult)
            label = lp.FILL_EXCHANGE.get(str(exch or "").encode(), "")
            if instrument and label:
                exchanges[instrument] = label
            if instrument and expiry:
                expiries[instrument] = int(expiry)
        con.close()
    except sqlite3.Error:
        logging.exception("contract book")
    return {"names": names, "mults": mults, "exchanges": exchanges, "expiries": expiries}


def _merge(payload: dict) -> None:
    with _lock:
        if payload.get("accounts"):
            _book["accounts"] = payload["accounts"]
        if "positions" in payload:
            _book["positions"] = payload["positions"]
        # The first account tick can arrive before 持仓明细. Ready means a full
        # snapshot, which is the publish that also carries fills.
        if "fills" in payload:
            _book["have_snapshot"] = True
        if payload.get("fills") is not None:
            _book["fills"] = payload["fills"]
        if payload.get("trades") is not None:
            _book["trades"] = payload["trades"]
        # Ronghang drops 报单 when that grid is no longer the one on screen.
        # An empty read must not wipe orders this book has already shown.
        if payload.get("orders"):
            _book["orders"] = payload["orders"]
        if payload.get("local_orders") is not None:
            _book["local_orders"] = payload["local_orders"]
        _book["elapsed"] = float(payload.get("elapsed") or 0.0)
        if _book["accounts"] and _book["have_snapshot"]:
            _book["ok"] = True
            _book.pop("error", None)
            _book["as_of"] = time.time()
            _book["host"] = socket.gethostname()


def snapshot() -> dict:
    with _lock:
        body = dict(_book)
        body["contracts"] = _plain_maps(_book.get("contracts") or {})
        age = time.time() - float(body.get("as_of") or 0)
        if not body.get("ok") or age > STALE_AFTER:
            return {
                "ok": False,
                "error": body.get("error") or "服务器融航还没有数据",
                "as_of": body.get("as_of") or 0,
                "host": body.get("host") or socket.gethostname(),
            }
        return body


def _scan_loop() -> None:
    live_scan.set_sink(_merge)
    while True:
        try:
            logging.info("scan start client %s", lp.find_client())
            live_scan.scan_once()
        except SystemExit as exc:
            logging.error("scan stopped: %s", exc)
            with _lock:
                _book["ok"] = False
                _book["error"] = str(exc) or "服务器融航读取中断"
        except Exception:
            logging.exception("scan failed")
            with _lock:
                _book["ok"] = False
                _book["error"] = "服务器融航读取中断"
        time.sleep(2)


def _contract_loop() -> None:
    while True:
        try:
            contracts = load_contracts()
            with _lock:
                _book["contracts"] = contracts
            logging.info("contracts %s", len(contracts.get("names") or {}))
        except Exception:
            logging.exception("contracts failed")
        time.sleep(600)


def _heartbeat_loop() -> None:
    # A full deal walk on this server can sit inside one memory region for
    # more than a minute. Keep the last full snapshot available while that runs.
    while True:
        time.sleep(5)
        with _lock:
            if _book.get("ok") and _book.get("have_snapshot") and _book.get("accounts"):
                _book["as_of"] = time.time()
                _book["host"] = socket.gethostname()


def _push_loop() -> None:
    last_as_of = 0.0
    while True:
        time.sleep(PUSH_EVERY)
        body = snapshot()
        as_of = float(body.get("as_of") or 0)
        if not body.get("ok") or as_of == last_as_of:
            continue
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        packed = gzip.compress(raw, compresslevel=5)
        request = urllib.request.Request(
            GATE,
            data=packed,
            headers={
                "Content-Type": "application/json",
                "Content-Encoding": "gzip",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                response.read(4096)
            last_as_of = as_of
        except Exception:
            logging.info("book push failed: %s", traceback.format_exc().splitlines()[-1])
            time.sleep(1)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        packed = gzip.compress(raw, compresslevel=5)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(packed)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(packed)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            body = snapshot()
            self._send(200, {
                "ok": True,
                "service": "live-book",
                "host": socket.gethostname(),
                "ready": bool(body.get("ok")),
                "accounts": len(body.get("accounts") or []),
                "positions": len(body.get("positions") or []),
                "as_of": body.get("as_of") or 0,
            })
            return
        if path == "/api/book":
            body = snapshot()
            self._send(200 if body.get("ok") else 503, body)
            return
        self._send(404, {"ok": False, "error": "没有这个接口"})


def main() -> None:
    _log_setup()
    logging.info("live book service starting")
    threading.Thread(target=_scan_loop, name="scan", daemon=True).start()
    threading.Thread(target=_contract_loop, name="contracts", daemon=True).start()
    threading.Thread(target=_heartbeat_loop, name="heartbeat", daemon=True).start()
    threading.Thread(target=_push_loop, name="push", daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
