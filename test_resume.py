# -*- coding: utf-8 -*-
"""A restarted service keeps the armed signal and does not send it twice."""
import json
import tempfile
from datetime import datetime
from pathlib import Path

import quant_service as svc
import signal_rules as rules

SIGNAL = {
    "trade_date": "2026-12-11",
    "open_at": "2026-12-11 21:00:00",
    "close_at": "2026-12-12 15:00:00",
    "mode": "full",
    "long": {"instrument": "pb2701", "lots": 1},
    "short": {"instrument": "cu2701", "lots": 1},
}


def _use_temp() -> None:
    folder = Path(tempfile.mkdtemp())
    svc.RUNTIME = folder
    svc.LOG_PATH = folder / "service.log"
    svc.STATE_PATH = folder / "state.json"
    folder.mkdir(parents=True, exist_ok=True)


def _run() -> dict:
    return {
        "id": "rx000-follow",
        "account": "rx000",
        "strategy": "follow",
        "status": "running",
        "text": "信号",
        "signal": dict(SIGNAL),
        "open_state": "pending",
        "close_state": "pending",
        "attempts": 0,
        "close_attempts": 0,
        "worker": None,
        "message": "",
        "log": [],
    }


def test_pending_signal_stays_armed():
    _use_temp()
    run = _run()
    svc._recover_run(run, {})
    assert run["status"] == "running"
    assert run["open_state"] == "pending"
    assert run["signal"]["close_at"] == "2026-12-12 15:00:00"
    assert "2026-12-11 21:00:00" in run["message"]
    assert rules.launch_action(run, datetime(2026, 12, 11, 20, 0, 0)) is None
    assert rules.launch_action(run, datetime(2026, 12, 11, 20, 58, 0)) == "open"


def test_dead_prep_does_not_burn_the_attempt():
    _use_temp()
    run = _run()
    paths = svc._paths(run["id"], "open")
    run["attempts"] = 2
    run["worker"] = {
        "pid": 1,
        "action": "open",
        "result": str(paths["result"]),
        "cancel": str(paths["cancel"]),
        "sent": str(paths["sent"]),
    }
    svc._recover_run(run, {})
    assert run["worker"] is None
    assert run["attempts"] == 0
    assert run["open_state"] == "pending"
    assert rules.launch_action(run, datetime(2026, 12, 11, 20, 58, 0)) == "open"


def test_sent_open_is_not_repeated():
    _use_temp()
    run = _run()
    paths = svc._paths(run["id"], "open")
    paths["sent"].write_text("sent", encoding="utf-8")
    run["attempts"] = 1
    run["worker"] = {
        "pid": 1,
        "action": "open",
        "result": str(paths["result"]),
        "cancel": str(paths["cancel"]),
        "sent": str(paths["sent"]),
    }
    svc._recover_run(run, {})
    assert run["worker"] is None
    assert run["open_state"] == "sent"
    assert run["close_state"] == "pending"
    assert rules.launch_action(run, datetime(2026, 12, 11, 21, 0, 1)) is None
    assert rules.launch_action(run, datetime(2026, 12, 12, 14, 58, 0)) == "close"


def test_live_executor_is_kept():
    _use_temp()
    run = _run()
    paths = svc._paths(run["id"], "open")
    paths["job"].write_text(json.dumps({"signal": SIGNAL}), encoding="utf-8")
    run["worker"] = {"pid": 99, "action": "open", "result": "", "cancel": "", "sent": ""}
    svc._recover_run(run, {str(paths["job"]): 4321})
    assert run["worker"]["pid"] == 4321
    assert run["open_state"] == "pending"
    assert rules.launch_action(run, datetime(2026, 12, 11, 20, 58, 0)) is None


def test_old_executor_is_cancelled():
    _use_temp()
    run = _run()
    paths = svc._paths(run["id"], "open")
    paths["job"].write_text(
        json.dumps({"signal": {"open_at": "2026-12-10 21:00:00", "close_at": "2026-12-11 15:00:00"}}),
        encoding="utf-8",
    )
    svc._recover_run(run, {str(paths["job"]): 55})
    assert paths["cancel"].read_text(encoding="utf-8") == "cancel"
    assert run["worker"] is None
    assert run["open_state"] == "pending"


def test_withdrawn_run_stays_withdrawn():
    _use_temp()
    run = {
        "id": "rx000-follow",
        "status": "standby",
        "signal": None,
        "worker": None,
        "message": "下单指令已撤回，不会报单",
        "log": [],
    }
    svc._recover_run(run, {})
    assert run["signal"] is None
    assert run["status"] == "standby"
    assert run["message"] == "下单指令已撤回，不会报单"


if __name__ == "__main__":
    test_pending_signal_stays_armed()
    test_dead_prep_does_not_burn_the_attempt()
    test_sent_open_is_not_repeated()
    test_live_executor_is_kept()
    test_old_executor_is_cancelled()
    test_withdrawn_run_stays_withdrawn()
    print("resume ok")
