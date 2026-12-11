# -*- coding: utf-8 -*-
"""Order service for the desk. This process runs on the trading server.

It listens on 127.0.0.1 only. The desk reaches it through an SSH tunnel
and does not run a second copy on the office PC. A run with a signal is
watched here. About a minute before 21:00 or 14:55 this process starts
signal_execute.py. It does not send an order itself.
"""
from __future__ import annotations

import ctypes
import json
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import mirror_lots
import signal_rules as rules

HERE = Path(__file__).resolve().parent
RUNTIME = HERE / "runtime"
STATE_PATH = RUNTIME / "state.json"
LOG_PATH = RUNTIME / "service.log"
VENV_PYTHON = Path(r"D:\coding\ronghang_ctp_connection\.venv312\Scripts\python.exe")
EXECUTE = HERE / "signal_execute.py"
CONFIGS = {
    "rx000": HERE / "congfig_rx000.txt",
    "rx222": HERE / "congfig_rx222.txt",
}
# rx000 trades four times the written signal. Later signals use the same multiple.
SIGNAL_SCALE = {"rx000": 4}

_lock = threading.Lock()
_runs: list[dict] = []
_follower_checked = 0.0
_follower_pid_cached = 0
MIRROR_ID = "rx222-mirror"


def _now() -> datetime:
    return datetime.now()


def _stamp(moment: datetime | None = None) -> str:
    return (moment or _now()).strftime("%Y-%m-%d %H:%M:%S")


def _log(text: str) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    line = "%s %s\n" % (_stamp(), text)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line)


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    ctypes.windll.kernel32.CloseHandle(handle)
    return True


def _load() -> bool:
    global _runs
    if not STATE_PATH.exists():
        _runs = []
        return True
    try:
        _runs = json.loads(STATE_PATH.read_text(encoding="utf-8")).get("runs", [])
    except (OSError, json.JSONDecodeError, UnicodeError):
        _log("state file unreadable, leaving it untouched")
        return False
    return True


def _save() -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"runs": _runs}, ensure_ascii=False, indent=2)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(STATE_PATH)


def _note(run: dict, text: str) -> None:
    run["message"] = text
    run["updated"] = _stamp()
    run.setdefault("log", []).append("%s %s" % (run["updated"], text))
    run["log"] = run["log"][-40:]
    _log("%s %s" % (run.get("id"), text))


def _find(run_id: str) -> dict | None:
    for run in _runs:
        if run.get("id") == run_id:
            return run
    return None


def _public(run: dict) -> dict:
    worker = run.get("worker") or {}
    return {
        "id": run.get("id"),
        "account": run.get("account"),
        "strategy": run.get("strategy"),
        "status": run.get("status"),
        "text": run.get("text") or "",
        "signal": run.get("signal"),
        "open_state": run.get("open_state"),
        "close_state": run.get("close_state"),
        "message": run.get("message") or "",
        "updated": run.get("updated") or "",
        "log": list(run.get("log") or [])[-12:],
        "working": bool(worker.get("pid")),
    }


def _paths(run_id: str, action: str) -> dict[str, Path]:
    base = RUNTIME / ("%s-%s" % (run_id, action))
    return {
        "job": base.with_suffix(".json"),
        "result": Path(str(base) + ".result.json"),
        "cancel": Path(str(base) + ".cancel"),
        "sent": Path(str(base) + ".sent"),
    }


def _discard_files(run_id: str) -> None:
    for action in ("open", "close"):
        for path in _paths(run_id, action).values():
            try:
                path.unlink()
            except OSError:
                pass


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _same_signal(job: dict, signal: dict) -> bool:
    other = job.get("signal") or {}
    return other.get("open_at") == signal.get("open_at") and other.get("close_at") == signal.get("close_at")


def _live_jobs() -> dict[str, int]:
    """Executors still running after this process was replaced. Keyed by job path."""
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -like '*signal_execute.py*' } | "
        "ForEach-Object { '{0}`t{1}' -f $_.ProcessId, $_.CommandLine }"
    )
    try:
        raw = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", script],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    pattern = re.compile(r'--job\s+"([^"]+)"|--job\s+(\S+)')
    for line in raw.splitlines():
        pid_text, _, command = line.partition("\t")
        match = pattern.search(command)
        if match is None or not pid_text.strip().isdigit():
            continue
        job = match.group(1) or match.group(2)
        found[str(Path(job))] = int(pid_text.strip())
    return found


def _recover_run(run: dict, live_jobs: dict[str, int]) -> None:
    """Keep a loaded run on its original clock. A restart must not send the same order twice."""
    signal = run.get("signal") or {}
    if not signal or run.get("status") not in ("running", "paused"):
        run["worker"] = None
        return
    worker = dict(run.get("worker") or {})
    action = str(worker.get("action") or "")
    order = [action] if action in ("open", "close") else []
    for act in ("open", "close"):
        if act not in order:
            order.append(act)
    adopted = ""
    adopted_pid = 0
    for act in order:
        paths = _paths(run["id"], act)
        pid = int(live_jobs.get(str(paths["job"])) or 0)
        if not pid:
            continue
        job = _read_json(paths["job"])
        if not _same_signal(job, signal):
            paths["cancel"].write_text("cancel", encoding="utf-8")
            continue
        adopted = act
        adopted_pid = pid
        break
    if adopted_pid:
        paths = _paths(run["id"], adopted)
        if run.get("status") == "paused" and not paths["sent"].exists():
            paths["cancel"].write_text("cancel", encoding="utf-8")
            _note(run, "服务已恢复，策略仍暂停")
        elif run.get("status") == "paused":
            _note(run, "服务已恢复，这轮已经报出，暂停停不住")
        run["worker"] = {
            "pid": adopted_pid,
            "action": adopted,
            "result": str(paths["result"]),
            "cancel": str(paths["cancel"]),
            "sent": str(paths["sent"]),
        }
        if run.get("status") == "running":
            _note(run, "服务已恢复，%s准备还在进行" % ("开仓" if adopted == "open" else "平仓"))
        return
    if action:
        paths = _paths(run["id"], action)
        if paths["result"].exists():
            result = _read_json(paths["result"]) or {"ok": False, "sent": False, "detail": "结果文件读不了，未再自动补单"}
            try:
                paths["result"].unlink()
            except OSError:
                pass
            run["worker"] = None
            _apply_result(run, action, result)
            return
        if paths["sent"].exists():
            run["worker"] = None
            if action == "open":
                run["open_state"] = "sent"
                if run.get("close_state") not in ("sent", "skipped"):
                    run["close_state"] = "pending"
                if run.get("status") != "paused":
                    run["status"] = "running"
                _note(run, "服务重启时开仓已经报出，不再重复开。到点仍会平仓")
            else:
                run["close_state"] = "skipped"
                run["status"] = "error"
                _note(run, "服务重启时平仓已经报出，但没有结果。请在风控端核对，不会再自动平")
            return
        run["worker"] = None
        if action == "open" and run.get("open_state") == "pending":
            run["attempts"] = 0
        if action == "close" and run.get("close_state") == "pending":
            run["close_attempts"] = 0
    if run.get("status") == "running":
        if run.get("open_state") == "pending":
            _note(run, "服务已恢复，仍会在 %s 开仓，%s 平仓" % (signal.get("open_at"), signal.get("close_at")))
        elif run.get("close_state") == "pending":
            _note(run, "服务已恢复，仍会在 %s 平仓" % signal.get("close_at"))
        else:
            _note(run, "服务已恢复")
    elif run.get("status") == "paused":
        _note(run, "服务已恢复，策略仍暂停")


def _resume() -> None:
    live = _live_jobs()
    for run in _runs:
        _recover_run(run, live)
    _save()


def _cancel_if_waiting(run: dict) -> None:
    worker = run.get("worker") or {}
    sent = worker.get("sent")
    if sent and Path(sent).exists():
        return
    cancel = worker.get("cancel")
    if cancel:
        Path(cancel).write_text("cancel", encoding="utf-8")


def _apply_result(run: dict, action: str, result: dict) -> None:
    detail = str(result.get("detail") or "没有说明")
    if result.get("cancelled"):
        if run.get("status") == "paused":
            _note(run, detail)
        return
    _note(run, detail)
    if action == "open":
        if result.get("already"):
            run["open_state"] = "already"
            return
        if result.get("sent"):
            run["open_state"] = "sent"
            if not result.get("ok"):
                run["status"] = "error"
            return
        if result.get("finished"):
            run["open_state"] = "skipped"
            if result.get("skip_close"):
                run["close_state"] = "skipped"
            if not result.get("ok"):
                run["status"] = "error"
            return
        signal = run.get("signal") or {}
        open_at = rules.parse_when(signal["open_at"]) if signal.get("open_at") else _now()
        late = _now() > open_at + rules.OPEN_LATE
        if late:
            run["open_state"] = "skipped"
        if int(run.get("attempts") or 0) >= 2 or late:
            run["status"] = "error"
        return
    if result.get("finished") or result.get("sent"):
        if result.get("ok"):
            run["close_state"] = "sent"
            run["status"] = "done"
        else:
            run["close_state"] = "skipped"
            run["status"] = "error"
        return
    signal = run.get("signal") or {}
    close_at = rules.parse_when(signal["close_at"]) if signal.get("close_at") else _now()
    late = _now() > close_at + rules.CLOSE_LATE
    if int(run.get("close_attempts") or 0) >= 2 or late:
        run["close_state"] = "skipped"
        run["status"] = "error"


def _poll_worker(run: dict) -> None:
    worker = run.get("worker") or {}
    pid = int(worker.get("pid") or 0)
    if not pid:
        return
    result_path = Path(worker.get("result") or "")
    alive = _pid_alive(pid)
    if alive and not result_path.exists():
        return
    if result_path.exists():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            result = {"ok": False, "sent": False, "detail": "结果文件读不了，未再自动补单"}
        try:
            result_path.unlink()
        except OSError:
            pass
    elif not alive:
        result = {"ok": False, "sent": False, "detail": "报单进程退出，没有结果，未再自动补单"}
    else:
        return
    action = worker.get("action") or ""
    run["worker"] = None
    if _find(run.get("id")) is None:
        return
    _apply_result(run, action, result)


def _executor_python() -> Path:
    """The Ronghang interpreter. On this PC that is the prepared venv. On the server it is the Python that started this service."""
    if VENV_PYTHON.exists():
        return VENV_PYTHON
    return Path(sys.executable)


def _spawn(run: dict, action: str) -> None:
    python = _executor_python()
    if not python.exists():
        _note(run, "没有融航交易环境，未报单")
        run["status"] = "error"
        if action == "open":
            run["open_state"] = "skipped"
        else:
            run["close_state"] = "skipped"
        return
    account = run["account"]
    config = CONFIGS.get(account)
    if config is None or not config.exists():
        _note(run, "没有 %s 的交易配置，未报单" % account)
        run["status"] = "error"
        return
    paths = _paths(run["id"], action)
    for path in (paths["result"], paths["cancel"], paths["sent"]):
        try:
            path.unlink()
        except OSError:
            pass
    job = {
        "account": account,
        "action": action,
        "config": str(config),
        "signal": run["signal"],
        "sent": str(paths["sent"]),
        "cancel": str(paths["cancel"]),
        "result": str(paths["result"]),
    }
    paths["job"].write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    log_path = RUNTIME / ("%s-%s.log" % (run["id"], action))
    log_handle = log_path.open("a", encoding="utf-8")
    flags = 0x01000000 | 0x00000008 | 0x00000200
    proc = subprocess.Popen(
        [str(python), "-u", str(EXECUTE), "--job", str(paths["job"])],
        cwd=str(HERE),
        creationflags=flags,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
    )
    if action == "open":
        run["attempts"] = int(run.get("attempts") or 0) + 1
    else:
        run["close_attempts"] = int(run.get("close_attempts") or 0) + 1
    run["worker"] = {
        "pid": proc.pid,
        "action": action,
        "result": str(paths["result"]),
        "cancel": str(paths["cancel"]),
        "sent": str(paths["sent"]),
    }
    _note(run, "已启动%s准备" % ("开仓" if action == "open" else "平仓"))
    _save()


def _reconcile() -> None:
    before = json.dumps(_runs, ensure_ascii=False, sort_keys=True)
    now = _now()
    for run in list(_runs):
        _poll_worker(run)
        action = rules.launch_action(run, now)
        if action == "open":
            _spawn(run, "open")
        elif action == "open-missed" and run.get("open_state") == "pending":
            run["open_state"] = "skipped"
            _note(run, "开仓时间已过，不追单")
        elif action == "close":
            _spawn(run, "close")
        elif action == "close-missed" and run.get("close_state") == "pending":
            run["close_state"] = "skipped"
            run["status"] = "error"
            _note(run, "平仓窗口已过，请在风控端核对持仓")
    if json.dumps(_runs, ensure_ascii=False, sort_keys=True) != before:
        _save()


def _loop() -> None:
    while True:
        try:
            with _lock:
                _reconcile()
        except Exception:
            _log(traceback.format_exc())
        threading.Event().wait(0.25)


def _follower_pid() -> int:
    global _follower_checked, _follower_pid_cached
    now = time.time()
    if now - _follower_checked < 3:
        return _follower_pid_cached
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | "
        "Where-Object { $_.CommandLine -like '*follow_rx000.py*' } | "
        "ForEach-Object { '{0}' -f $_.ProcessId }"
    )
    pid = 0
    try:
        raw = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", script],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        raw = ""
    for line in raw.splitlines():
        if line.strip().isdigit():
            pid = int(line.strip())
            break
    _follower_checked = now
    _follower_pid_cached = pid
    return pid


def _mirror_file() -> dict:
    data = _read_json(mirror_lots.PATH)
    try:
        multiple = int(data.get("multiple") or 1)
    except (TypeError, ValueError):
        multiple = 1
    if multiple < 1:
        multiple = 1
    if multiple > mirror_lots.MAX_MULTIPLE:
        multiple = mirror_lots.MAX_MULTIPLE
    ticks = mirror_lots.clamp_ticks(data.get("ticks") if "ticks" in data else mirror_lots.DEFAULT_TICKS)
    log = data.get("log") if isinstance(data.get("log"), list) else []
    return {
        "multiple": multiple,
        "paused": bool(data.get("paused")),
        "ticks": ticks,
        "log": [str(line) for line in log][-40:],
    }


def _write_mirror(state: dict) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    payload = {
        "multiple": int(state["multiple"]),
        "paused": bool(state["paused"]),
        "ticks": mirror_lots.clamp_ticks(state.get("ticks", mirror_lots.DEFAULT_TICKS)),
        "log": list(state.get("log") or [])[-40:],
    }
    tmp = mirror_lots.PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(mirror_lots.PATH)
    mirror_lots.load_mirror(force=True)


def _mirror_note(state: dict, text: str) -> None:
    state.setdefault("log", []).append("%s %s" % (_stamp(), text))
    state["log"] = state["log"][-40:]
    _log("rx222-mirror %s" % text)


def _mirror_public() -> dict:
    state = _mirror_file()
    pid = _follower_pid()
    multiple = state["multiple"]
    ticks = state["ticks"]
    if pid and state["paused"]:
        status = "paused"
        message = "已暂停，不再复制 rx000 的新单。已经报出的单不会自动撤。跳数 %s。" % ticks
    elif pid:
        status = "running"
        message = "正在跟 rx000。倍数 %s，跳数 %s。单腿被动 %s 跳，价差有利 %s 跳才一起下。" % (multiple, ticks, ticks, ticks)
    else:
        status = "standby"
        message = "跟单进程没在跑。倍数 %s、跳数 %s 会在进程运行时生效。" % (multiple, ticks)
    return {
        "id": MIRROR_ID,
        "account": "rx222",
        "strategy": "mirror",
        "name": "账户跟单策略",
        "status": status,
        "text": "",
        "signal": None,
        "open_state": "idle",
        "close_state": "idle",
        "message": message,
        "updated": "",
        "log": list(state.get("log") or [])[-12:],
        "working": bool(pid),
        "multiple": multiple,
        "ticks": ticks,
    }


def _fresh(account: str) -> dict:
    moment = _stamp()
    return {
        "id": "%s-follow" % account,
        "account": account,
        "strategy": "follow",
        "status": "standby",
        "text": "",
        "signal": None,
        "open_state": "idle",
        "close_state": "idle",
        "attempts": 0,
        "close_attempts": 0,
        "worker": None,
        "message": "已放入运行区，还没有信号",
        "updated": moment,
        "log": ["%s 已放入运行区，还没有信号" % moment],
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def _read(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 20000:
            raise ValueError("内容太长")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("需要一组字段")
        return data

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            self._send(200, {
                "ok": True,
                "service": "quant",
                "host": socket.gethostname(),
                "now": _stamp(),
            })
            return
        if path == "/api/runs":
            account = ""
            if "?" in self.path:
                for part in self.path.split("?", 1)[1].split("&"):
                    if part.startswith("account="):
                        account = part.split("=", 1)[1]
            with _lock:
                rows = [_public(run) for run in _runs if not account or run.get("account") == account]
            if not account or account == "rx222":
                rows.append(_mirror_public())
            self._send(200, {"ok": True, "runs": rows})
            return
        self._send(404, {"ok": False, "error": "没有这个接口"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            body = self._read()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send(400, {"ok": False, "error": str(exc) or "读不懂请求"})
            return
        try:
            with _lock:
                code, payload = self._post(path, body)
            self._send(code, payload)
        except Exception:
            _log(traceback.format_exc())
            self._send(500, {"ok": False, "error": "服务内部出错"})

    def _post(self, path: str, body: dict) -> tuple[int, dict]:
        if path == "/api/runs":
            return self._create(body)
        parts = [part for part in path.split("/") if part]
        if len(parts) < 3 or parts[0] != "api" or parts[1] != "runs":
            return 404, {"ok": False, "error": "没有这个接口"}
        action = parts[3] if len(parts) > 3 else ""
        if parts[2] == MIRROR_ID:
            return self._mirror_action(action, body)
        run = _find(parts[2])
        if run is None:
            return 404, {"ok": False, "error": "这个运行不存在"}
        if action == "signal":
            return self._signal(run, body)
        if action == "start":
            run["status"] = "running"
            if not (run.get("worker") or {}).get("pid"):
                run["attempts"] = 0
                run["close_attempts"] = 0
            _note(run, "已启动")
            _save()
            return 200, {"ok": True, "run": _public(run)}
        if action == "pause":
            run["status"] = "paused"
            _cancel_if_waiting(run)
            _note(run, "已暂停")
            _save()
            return 200, {"ok": True, "run": _public(run)}
        if action == "resume":
            run["status"] = "running"
            _note(run, "已继续")
            _save()
            return 200, {"ok": True, "run": _public(run)}
        if action == "remove":
            return self._remove(run)
        if action == "withdraw":
            return self._withdraw(run)
        return 404, {"ok": False, "error": "没有这个操作"}

    def _mirror_action(self, action: str, body: dict) -> tuple[int, dict]:
        state = _mirror_file()
        if action == "multiple":
            try:
                multiple = int(body.get("multiple"))
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "倍数要是整数"}
            if multiple < 1 or multiple > mirror_lots.MAX_MULTIPLE:
                return 400, {"ok": False, "error": "倍数要在 1 到 %s 之间" % mirror_lots.MAX_MULTIPLE}
            state["multiple"] = multiple
            _mirror_note(state, "跟单倍数改为 %s。rx000 下 1 手，本账户下 %s 手" % (multiple, multiple))
            _write_mirror(state)
            return 200, {"ok": True, "run": _mirror_public()}
        if action == "ticks":
            try:
                ticks = int(body.get("ticks"))
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "跳数要是整数"}
            if ticks < 0 or ticks > mirror_lots.MAX_TICKS:
                return 400, {"ok": False, "error": "跳数要在 0 到 %s 之间" % mirror_lots.MAX_TICKS}
            state["ticks"] = ticks
            _mirror_note(state, "跳数偏好改为 %s。单腿被动 %s 跳，价差有利 %s 跳才一起下" % (ticks, ticks, ticks))
            _write_mirror(state)
            return 200, {"ok": True, "run": _mirror_public()}
        if action == "pause":
            state["paused"] = True
            _mirror_note(state, "已暂停，不再复制新单")
            _write_mirror(state)
            return 200, {"ok": True, "run": _mirror_public()}
        if action in ("resume", "start"):
            state["paused"] = False
            if _follower_pid():
                _mirror_note(state, "已继续复制 rx000")
            else:
                _mirror_note(state, "倍数保持 %s。跟单进程没在跑，这里不会把它拉起来" % state["multiple"])
            _write_mirror(state)
            run = _mirror_public()
            return 200, {"ok": True, "run": run, "message": run["message"]}
        if action == "remove":
            return 400, {"ok": False, "error": "账户跟单不能从运行区移除"}
        return 404, {"ok": False, "error": "没有这个操作"}

    def _create(self, body: dict) -> tuple[int, dict]:
        account = str(body.get("account") or "")
        strategy = str(body.get("strategy") or "")
        if account not in CONFIGS:
            return 400, {"ok": False, "error": "账户只能是 rx000 或 rx222"}
        if strategy != "follow":
            return 400, {"ok": False, "error": "目前只能运行跟单策略"}
        existing = _find("%s-follow" % account)
        if existing is not None:
            return 200, {"ok": True, "already": True, "run": _public(existing)}
        run = _fresh(account)
        _runs.append(run)
        _save()
        return 200, {"ok": True, "already": False, "run": _public(run)}

    def _signal(self, run: dict, body: dict) -> tuple[int, dict]:
        worker = run.get("worker") or {}
        sent = worker.get("sent")
        if sent and Path(sent).exists():
            return 409, {"ok": False, "error": "正在报单，这一组结束前不能换信号"}
        text = str(body.get("text") or "")
        parsed = rules.interpret(text, _now())
        if not parsed["ok"]:
            return 400, {"ok": False, "error": parsed["error"], "others": parsed["others"]}
        _cancel_if_waiting(run)
        if not _pid_alive(int((run.get("worker") or {}).get("pid") or 0)):
            _discard_files(run["id"])
            run["worker"] = None
        chosen = parsed["chosen"]
        scale = int(SIGNAL_SCALE.get(run.get("account")) or 1)
        if scale != 1:
            try:
                chosen = rules.scale_lots(chosen, scale)
            except ValueError as exc:
                return 400, {"ok": False, "error": str(exc)}
        run["text"] = text
        run["signal"] = chosen
        run["status"] = "running"
        run["attempts"] = 0
        run["close_attempts"] = 0
        size = ""
        if scale != 1:
            size = "按 %s 倍，多 %s 手 %s，空 %s 手 %s。" % (
                scale,
                chosen["long"]["lots"],
                chosen["long"]["display"],
                chosen["short"]["lots"],
                chosen["short"]["display"],
            )
        if chosen["mode"] == "full":
            run["open_state"] = "pending"
            run["close_state"] = "pending"
            _note(run, "信号已收下，%s%s 开仓，%s 平仓" % (size, chosen["open_at"], chosen["close_at"]))
        else:
            run["open_state"] = "skipped"
            run["close_state"] = "pending"
            _note(run, "夜盘已过，不补开仓。%s若仓还在，%s 平今" % (size, chosen["close_at"]))
        _save()
        return 200, {"ok": True, "run": _public(run), "others": parsed["others"]}

    def _withdraw(self, run: dict) -> tuple[int, dict]:
        worker = run.get("worker") or {}
        sent = worker.get("sent")
        if sent and Path(sent).exists():
            return 409, {"ok": False, "error": "正在报单，这时不能撤回"}
        if run.get("open_state") in ("sent", "already"):
            return 409, {"ok": False, "error": "开仓已经报出，撤回不会平掉持仓"}
        if not run.get("signal"):
            return 200, {"ok": True, "run": _public(run)}
        _cancel_if_waiting(run)
        run["signal"] = None
        run["text"] = ""
        run["open_state"] = "idle"
        run["close_state"] = "idle"
        run["attempts"] = 0
        run["close_attempts"] = 0
        run["worker"] = None
        run["status"] = "standby"
        if not _pid_alive(int((worker or {}).get("pid") or 0)):
            _discard_files(run["id"])
        _note(run, "下单指令已撤回，不会报单")
        _save()
        return 200, {"ok": True, "run": _public(run)}

    def _remove(self, run: dict) -> tuple[int, dict]:
        worker = run.get("worker") or {}
        sent = worker.get("sent")
        held = bool(sent and Path(sent).exists())
        warning = ""
        if held or (run.get("open_state") in ("sent", "already") and run.get("close_state") == "pending"):
            warning = "已有开仓或正在报单，移除后不会自动平仓"
        _cancel_if_waiting(run)
        _runs.remove(run)
        _save()
        return 200, {"ok": True, "warning": warning}


def _healthy() -> bool:
    url = "http://%s:%s/api/health" % (rules.HOST, rules.PORT)
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return body.get("service") == "quant"


def main() -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if _healthy():
        _log("quant service already running")
        return
    try:
        server = ThreadingHTTPServer((rules.HOST, rules.PORT), Handler)
    except OSError:
        _log("quant service port is already in use")
        return
    if not _load():
        server.server_close()
        return
    _resume()
    _log("quant service listening on %s:%s" % (rules.HOST, rules.PORT))
    threading.Thread(target=_loop, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
