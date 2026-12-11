# -*- coding: utf-8 -*-
"""How many rx222 lots to copy for one rx000 lot. No orders are sent here."""
from __future__ import annotations

import json
import time
from pathlib import Path

MAX_MULTIPLE = 10
MAX_LOTS = 200
DEFAULT_TICKS = 3
MAX_TICKS = 10
PATH = Path(__file__).resolve().parent / "runtime" / "mirror.json"

_cache = {"at": 0.0, "multiple": 1, "paused": False, "ticks": DEFAULT_TICKS}


def clamp_ticks(value) -> int:
    """How many ticks more passive a single copy is, and how many a spread must improve."""
    try:
        ticks = int(value)
    except (TypeError, ValueError):
        return DEFAULT_TICKS
    if ticks < 0:
        return 0
    if ticks > MAX_TICKS:
        return MAX_TICKS
    return ticks


def load_mirror(force: bool = False) -> dict:
    now = time.time()
    if not force and now - _cache["at"] < 1:
        return {"multiple": _cache["multiple"], "paused": _cache["paused"], "ticks": _cache["ticks"]}
    multiple = 1
    paused = False
    ticks = DEFAULT_TICKS
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        multiple = int(data.get("multiple") or 1)
        paused = bool(data.get("paused"))
        if "ticks" in data:
            ticks = clamp_ticks(data.get("ticks"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    if multiple < 1:
        multiple = 1
    if multiple > MAX_MULTIPLE:
        multiple = MAX_MULTIPLE
    ticks = clamp_ticks(ticks)
    _cache["at"] = now
    _cache["multiple"] = multiple
    _cache["paused"] = paused
    _cache["ticks"] = ticks
    return {"multiple": multiple, "paused": paused, "ticks": ticks}


def scale_lots(source: int, multiple: int) -> int:
    """rx000 size times the multiple. One lot copied at 2 becomes two lots."""
    try:
        source = int(source)
        multiple = int(multiple)
    except (TypeError, ValueError):
        return 0
    if source < 1 or multiple < 1:
        return 0
    if multiple > MAX_MULTIPLE:
        multiple = MAX_MULTIPLE
    return min(source * multiple, MAX_LOTS)
