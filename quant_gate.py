# -*- coding: utf-8 -*-
"""Login gate in front of the trading API.

Desks call this over HTTPS on the website host. It checks the 投研系统
login. The trading server calls back here and carries each request to
quant_service on its own localhost. A laptop does not SSH.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BIND = os.environ.get("QUANT_GATE_BIND", "127.0.0.1")
PORT = int(os.environ.get("QUANT_GATE_PORT", "8774"))
LOGIN_URL = os.environ.get("QUANT_LOGIN", "http://127.0.0.1:3000/api/auth/login")
SECRET_FILE = os.environ.get("QUANT_GATE_SECRET_FILE", "/etc/mom-quant-gate/secret")
TRADING_IPS = {
    item.strip()
    for item in os.environ.get("QUANT_TRADING_IP", "47.102.251.152").split(",")
    if item.strip()
}
TOKEN_TTL = 7 * 24 * 3600
MAX_BODY = 20000
MAX_BOOK = 16 * 1024 * 1024
BOOK_STALE = 180
_PATH = re.compile(r"^/api/[A-Za-z0-9_./-]*$")
_QUERY = re.compile(r"^account=[A-Za-z0-9]+$")
_jobs: queue.Queue = queue.Queue(20)
_waiters: dict[str, tuple[threading.Event, dict]] = {}
_waiters_lock = threading.Lock()
_book_lock = threading.Lock()
_book_raw = b""
_book_as_of = 0.0

_failures: dict[str, list[float]] = {}


def _secret() -> bytes:
    raw = os.environ.get("QUANT_GATE_SECRET", "").strip()
    if not raw:
        raw = Path(SECRET_FILE).read_text(encoding="utf-8").strip()
    if len(raw) < 32:
        raise RuntimeError("quant gate secret is missing")
    return raw.encode("utf-8")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue(name: str, secret: bytes | None = None, ttl: int = TOKEN_TTL) -> str:
    payload = json.dumps(
        {"sub": name, "exp": int(time.time()) + ttl},
        separators=(",", ":"),
    ).encode("utf-8")
    body = _b64(payload)
    key = secret if secret is not None else _secret()
    sig = hmac.new(key, body.encode("ascii"), hashlib.sha256).digest()
    return body + "." + _b64(sig)


def valid(token: str, secret: bytes | None = None) -> bool:
    if not token or len(token) > 500 or token.count(".") != 1:
        return False
    body, sig_text = token.split(".", 1)
    key = secret if secret is not None else _secret()
    expected = hmac.new(key, body.encode("ascii"), hashlib.sha256).digest()
    try:
        got = _b64_decode(sig_text)
        payload = json.loads(_b64_decode(body))
    except (ValueError, json.JSONDecodeError):
        return False
    if not hmac.compare_digest(got, expected):
        return False
    exp = payload.get("exp") if isinstance(payload, dict) else None
    return isinstance(exp, int) and exp > int(time.time())


def _trading_allowed(user: dict) -> bool:
    if user.get("role") == "admin":
        return True
    permissions = user.get("permissions")
    return isinstance(permissions, dict) and permissions.get("tradingDesk") is True


def _locked(ip: str) -> bool:
    now = time.time()
    recent = [stamp for stamp in _failures.get(ip, []) if now - stamp < 600]
    _failures[ip] = recent
    return len(recent) >= 30


def _fail(ip: str) -> None:
    _failures.setdefault(ip, []).append(time.time())


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _client_ip(self) -> str:
        forwarded = self.headers.get("X-Real-IP") or ""
        return forwarded.split(",")[0].strip() or self.client_address[0]

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(code, body)

    def _send_bytes(self, code: int, body: bytes, gzip_ok: bool = False) -> None:
        encoding = ""
        packed = body
        accept = (self.headers.get("Accept-Encoding") or "").lower()
        if gzip_ok and "gzip" in accept and len(body) > 1024:
            packed = gzip.compress(body, compresslevel=5)
            encoding = "gzip"
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(packed)))
        self.send_header("Cache-Control", "no-store")
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.end_headers()
        self.wfile.write(packed)

    def _read_body(self, limit: int = MAX_BODY) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > limit:
            raise ValueError("内容太长")
        if length == 0:
            return b""
        return self.rfile.read(length)

    def _bearer(self) -> str:
        header = self.headers.get("Authorization") or ""
        if header.startswith("Bearer "):
            return header[7:].strip()
        return ""

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/book":
            self._book_get()
            return
        self._proxy("GET")

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/session":
            self._session()
            return
        if path == "/bridge/poll":
            self._bridge_poll()
            return
        if path == "/bridge/result":
            self._bridge_result()
            return
        if path == "/book/push":
            self._book_push()
            return
        self._proxy("POST")

    def _book_get(self) -> None:
        if not valid(self._bearer()):
            self._send(401, {"ok": False, "error": "请重新登录"})
            return
        with _book_lock:
            raw = _book_raw
            as_of = _book_as_of
        if not raw or time.time() - as_of > BOOK_STALE:
            self._send(502, {"ok": False, "error": "服务器融航还没有数据"})
            return
        self._send_bytes(200, raw, gzip_ok=True)

    def _book_push(self) -> None:
        if not self._from_trading_server():
            self._send(403, {"ok": False, "error": "拒绝"})
            return
        try:
            raw = self._read_body(MAX_BOOK)
        except ValueError:
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        encoding = (self.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                self._send(400, {"ok": False, "error": "读不懂请求"})
                return
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        if not isinstance(payload, dict) or payload.get("ok") is not True or not payload.get("accounts"):
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        packed = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with _book_lock:
            global _book_raw, _book_as_of
            _book_raw = packed
            _book_as_of = time.time()
        self._send(200, {"ok": True})

    def _session(self) -> None:
        ip = self._client_ip()
        if _locked(ip):
            self._send(429, {"ok": False, "error": "登录尝试过多，请稍后再试"})
            return
        try:
            raw = self._read_body()
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, json.JSONDecodeError, UnicodeError):
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        if not isinstance(body, dict):
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        identifier = str(body.get("identifier") or "").strip()
        password = str(body.get("password") or "")
        if not identifier or not password:
            self._send(400, {"ok": False, "error": "参数不完整"})
            return
        user, status, message = _login(identifier, password)
        if user is None:
            if status in (401, 403):
                _fail(ip)
            self._send(status, {"ok": False, "error": message})
            return
        if not _trading_allowed(user):
            self._send(403, {"ok": False, "error": "该账户没有交易权限"})
            return
        name = str(user.get("name") or user.get("email") or identifier)
        self._send(200, {"ok": True, "token": issue(name), "expires": int(time.time()) + TOKEN_TTL})

    def _from_trading_server(self) -> bool:
        forwarded = (self.headers.get("X-Real-IP") or "").split(",")[0].strip()
        peer = forwarded or self.client_address[0]
        return peer in TRADING_IPS

    def _bridge_poll(self) -> None:
        if not self._from_trading_server():
            self._send(403, {"ok": False, "error": "拒绝"})
            return
        try:
            self._read_body()
        except ValueError:
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        try:
            job = _jobs.get(timeout=25)
        except queue.Empty:
            self._send(200, {"ok": True, "idle": True})
            return
        self._send(200, {"ok": True, "idle": False, "job": job})

    def _bridge_result(self) -> None:
        if not self._from_trading_server():
            self._send(403, {"ok": False, "error": "拒绝"})
            return
        try:
            body = json.loads(self._read_body().decode("utf-8") or "{}")
        except (ValueError, json.JSONDecodeError, UnicodeError):
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        job_id = str(body.get("id") or "")
        with _waiters_lock:
            waiter = _waiters.get(job_id)
        if waiter is None:
            self._send(200, {"ok": True})
            return
        event, slot = waiter
        slot["code"] = int(body.get("code") or 502)
        slot["body"] = str(body.get("body") or "")
        event.set()
        self._send(200, {"ok": True})

    def _proxy(self, method: str) -> None:
        if not valid(self._bearer()):
            self._send(401, {"ok": False, "error": "请重新登录"})
            return
        path, query = (self.path.split("?", 1) + [""])[:2]
        if not _PATH.fullmatch(path) or ".." in path:
            self._send(404, {"ok": False, "error": "没有这个接口"})
            return
        if query and not _QUERY.fullmatch(query):
            self._send(400, {"ok": False, "error": "读不懂请求"})
            return
        try:
            raw = self._read_body() if method == "POST" else b""
        except ValueError as exc:
            self._send(400, {"ok": False, "error": str(exc)})
            return
        job_id = uuid.uuid4().hex
        event = threading.Event()
        slot: dict = {}
        with _waiters_lock:
            _waiters[job_id] = (event, slot)
        job = {
            "id": job_id,
            "method": method,
            "path": path,
            "query": query,
            "body": _b64(raw),
        }
        try:
            _jobs.put(job, timeout=2)
        except queue.Full:
            with _waiters_lock:
                _waiters.pop(job_id, None)
            self._send(502, {"ok": False, "error": "交易服务器没连上"})
            return
        if not event.wait(12):
            with _waiters_lock:
                _waiters.pop(job_id, None)
            self._send(502, {"ok": False, "error": "交易服务器没连上"})
            return
        with _waiters_lock:
            _waiters.pop(job_id, None)
        try:
            payload = _b64_decode(slot.get("body") or "")
        except ValueError:
            payload = b'{"ok": false, "error": "\\u4ea4\\u6613\\u670d\\u52a1\\u5668\\u6ca1\\u8fde\\u4e0a"}'
        code = int(slot.get("code") or 502)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


def _login(identifier: str, password: str) -> tuple[dict | None, int, str]:
    data = json.dumps({"identifier": identifier, "password": password}).encode("utf-8")
    request = urllib.request.Request(
        LOGIN_URL,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read(65536)
            status = response.getcode()
    except urllib.error.HTTPError as exc:
        raw = exc.read(4096)
        status = exc.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, 502, "投研系统暂时不可用"
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        payload = {}
    if status == 200 and isinstance(payload, dict) and payload.get("ok") is True and isinstance(payload.get("user"), dict):
        return payload["user"], 200, ""
    message = payload.get("error") if isinstance(payload, dict) else ""
    if not isinstance(message, str) or not message.strip():
        message = "账号或密码错误" if status == 401 else "投研系统拒绝了这次登录"
    return None, status if status in (401, 403) else 502, message.strip()[:80]


def main() -> None:
    _secret()
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
