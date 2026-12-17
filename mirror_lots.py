# -*- coding: utf-8 -*-
"""Copy size and tick preference for each source account. No orders are sent here.

The rx000 copier still reads the top-level multiple, paused, and ticks. Those
three are the values it actually uses: a switch that is off forces multiple 1
or ticks 0. The per-account block keeps the number the desk last typed, so
turning a switch back on restores it.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

MAX_MULTIPLE = 10
MAX_LOTS = 200
DEFAULT_TICKS = 3
MAX_TICKS = 10
DEFAULT_DELAY = 1
MAX_DELAY = 30
SOURCES = ("rx000", "rx388", "rx391", "rx313")
# rx222 is the account that copies, so it is never a source.
_NOT_A_SOURCE = frozenset({"rx222"})
# rx000 and rc20 trade the day signal themselves. Their settings can still be updated.
_OWN_SIGNAL = frozenset({"rx000", "rc20"})
_ACCOUNT = re.compile(r"^[a-z][a-z0-9]{1,15}$")
PATH = Path(__file__).resolve().parent / "runtime" / "mirror.json"


def account_name(value) -> str:
    name = str(value or "").strip().lower()
    if not _ACCOUNT.fullmatch(name):
        return ""
    return name


def _stored_row(sources_raw: dict, name: str):
    if name in sources_raw:
        return sources_raw[name]
    for key, value in sources_raw.items():
        if account_name(key) == name:
            return value
    return None


def source_names(sources_raw: dict) -> list[str]:
    names = list(SOURCES)
    extras = []
    for key in sources_raw:
        name = account_name(key)
        if name and name not in names and name not in _NOT_A_SOURCE:
            extras.append(name)
    extras.sort()
    return names + extras

_cache = {"at": 0.0, "config": None}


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


def clamp_multiple(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 1
    if number < 1:
        return 1
    if number > MAX_MULTIPLE:
        return MAX_MULTIPLE
    return number


def clamp_delay(value) -> int:
    """Seconds to wait after a fill is seen. The switch off means no wait."""
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return DEFAULT_DELAY
    if seconds < 0:
        return 0
    if seconds > MAX_DELAY:
        return MAX_DELAY
    return seconds


def delay_seconds(row: dict) -> int:
    """Wait a copier should use. Off copies as soon as the fill is seen."""
    if not isinstance(row, dict) or not row.get("delay_on", True):
        return 0
    return clamp_delay(row.get("delay_set", DEFAULT_DELAY))


def sp_delay_seconds(row: dict) -> int:
    """Wait before copying a spread. Off means the spread goes out on the same read."""
    if not isinstance(row, dict) or not row.get("sp_delay_on", False):
        return 0
    return clamp_delay(row.get("sp_delay_set", DEFAULT_DELAY))


def _blank(source: str) -> dict:
    """rx000 copies with both switches on. rx388, rx391, and rx313 are market, one for one."""
    if source == "rx000":
        return {
            "multiple_on": True,
            "multiple_set": 1,
            "ticks_on": True,
            "ticks_set": DEFAULT_TICKS,
            "delay_on": True,
            "delay_set": DEFAULT_DELAY,
            "sp_on": True,
            "sp_delay_on": False,
            "sp_delay_set": DEFAULT_DELAY,
            "paused": False,
        }
    return {
        "multiple_on": False,
        "multiple_set": 1,
        "ticks_on": False,
        "ticks_set": DEFAULT_TICKS,
        "delay_on": True,
        "delay_set": DEFAULT_DELAY,
        "sp_on": True,
        "sp_delay_on": False,
        "sp_delay_set": DEFAULT_DELAY,
        "paused": False,
    }


def _flag(raw: dict, key: str, default: bool) -> bool:
    if key not in raw:
        return default
    return bool(raw.get(key))


def _row(source: str, raw, legacy: dict | None) -> dict:
    blank = _blank(source)
    raw = raw if isinstance(raw, dict) else {}
    if source == "rx000" and not raw and isinstance(legacy, dict):
        legacy_ticks = "ticks" in legacy or "ticks_set" in legacy
        raw = {
            "multiple_set": legacy.get("multiple", blank["multiple_set"]),
            "multiple_on": legacy.get("multiple_on", True),
            "ticks_set": legacy.get("ticks", blank["ticks_set"]) if legacy_ticks else blank["ticks_set"],
            "ticks_on": legacy.get("ticks_on", True),
            "paused": legacy.get("paused", False),
        }
    has_ticks = "ticks_set" in raw or "ticks" in raw
    return {
        "multiple_on": _flag(raw, "multiple_on", blank["multiple_on"]),
        "multiple_set": clamp_multiple(raw.get("multiple_set", raw.get("multiple", blank["multiple_set"]))),
        "ticks_on": _flag(raw, "ticks_on", blank["ticks_on"]),
        "ticks_set": clamp_ticks(raw.get("ticks_set", raw.get("ticks", blank["ticks_set"]))) if has_ticks or source == "rx000" else blank["ticks_set"],
        "delay_on": _flag(raw, "delay_on", blank["delay_on"]),
        "delay_set": clamp_delay(raw.get("delay_set", raw.get("delay", blank["delay_set"]))),
        "sp_on": _flag(raw, "sp_on", blank["sp_on"]),
        "sp_delay_on": _flag(raw, "sp_delay_on", blank["sp_delay_on"]),
        "sp_delay_set": clamp_delay(raw.get("sp_delay_set", blank["sp_delay_set"])),
        "paused": _flag(raw, "paused", blank["paused"]),
    }


def effective(row: dict) -> tuple[int, int]:
    """Multiple and ticks a copier should use. Off means 1 lot and no tick offset."""
    multiple = row["multiple_set"] if row.get("multiple_on") else 1
    ticks = row["ticks_set"] if row.get("ticks_on") else 0
    return clamp_multiple(multiple), (clamp_ticks(ticks) if row.get("ticks_on") else 0)


def normalize_config(data: dict | None) -> dict:
    data = data if isinstance(data, dict) else {}
    sources_raw = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    sources = {
        name: _row(name, _stored_row(sources_raw, name), data if name == "rx000" else None)
        for name in source_names(sources_raw)
    }
    log = data.get("log") if isinstance(data.get("log"), list) else []
    return {"sources": sources, "log": [str(line) for line in log][-40:]}


def serialize(config: dict) -> dict:
    """Top-level multiple, paused, and ticks stay the rx000 values the live copier reads."""
    config = normalize_config({"sources": config.get("sources"), "log": config.get("log")})
    multiple, ticks = effective(config["sources"]["rx000"])
    return {
        "multiple": multiple,
        "paused": bool(config["sources"]["rx000"]["paused"]),
        "ticks": ticks,
        "sources": config["sources"],
        "log": config["log"],
    }


def load_config(force: bool = False) -> dict:
    now = time.time()
    if not force and _cache["config"] is not None and now - _cache["at"] < 1:
        return _cache["config"]
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        data = {}
    config = normalize_config(data)
    _cache["at"] = now
    _cache["config"] = config
    return config


def load_mirror(force: bool = False) -> dict:
    """Effective rx000 settings. The running copier uses these three fields."""
    row = load_config(force)["sources"]["rx000"]
    multiple, ticks = effective(row)
    return {"multiple": multiple, "paused": bool(row["paused"]), "ticks": ticks}


def source_row(source: str, force: bool = False) -> dict:
    config = load_config(force)
    if source not in config["sources"]:
        return _blank(source)
    return dict(config["sources"][source])


def save_config(config: dict) -> dict:
    payload = serialize(config)
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PATH)
    saved = normalize_config(payload)
    _cache["at"] = time.time()
    _cache["config"] = saved
    return saved


def update_source(source: str, note: str = "", **fields) -> dict:
    source = account_name(source)
    if not source or source in _NOT_A_SOURCE:
        raise ValueError(source or "bad account")
    config = load_config(force=True)
    raw = dict(config["sources"].get(source) or _blank(source))
    for key in ("multiple_on", "multiple_set", "ticks_on", "ticks_set", "delay_on", "delay_set", "sp_on", "sp_delay_on", "sp_delay_set", "paused"):
        if key in fields:
            raw[key] = fields[key]
    config["sources"][source] = _row(source, raw, None)
    if note:
        config["log"] = list(config["log"]) + [str(note)]
    return save_config(config)


def add_source(source: str, note: str = "") -> dict:
    """Remember one more account for rx222 to copy. rx000, rc20, and rx222 are refused."""
    source = account_name(source)
    if not source or source in _NOT_A_SOURCE or source in _OWN_SIGNAL:
        raise ValueError(source or "bad account")
    return update_source(source, note=note)


def scale_lots(source: int, multiple: int) -> int:
    """Source size times the multiple. One lot copied at 2 becomes two lots."""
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
