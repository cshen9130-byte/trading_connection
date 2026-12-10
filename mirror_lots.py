# -*- coding: utf-8 -*-
"""How many rx222 lots to copy for one rx000 lot. No orders are sent here."""
from __future__ import annotations

import json
import time
from pathlib import Path

MAX_MULTIPLE = 10
MAX_LOTS = 200
PATH = Path(__file__).resolve().parent / "runtime" / "mirror.json"

_cache = {"at": 0.0, "multiple": 1, "paused": False}


def load_mirror(force: bool = False) -> dict:
    now = time.time()
    if not force and now - _cache["at"] < 1:
        return {"multiple": _cache["multiple"], "paused": _cache["paused"]}
    multiple = 1
    paused = False
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        multiple = int(data.get("multiple") or 1)
        paused = bool(data.get("paused"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    if multiple < 1:
        multiple = 1
    if multiple > MAX_MULTIPLE:
        multiple = MAX_MULTIPLE
    _cache["at"] = now
    _cache["multiple"] = multiple
    _cache["paused"] = paused
    return {"multiple": multiple, "paused": paused}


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
