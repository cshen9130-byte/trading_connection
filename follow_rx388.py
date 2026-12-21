# -*- coding: utf-8 -*-
"""rx222 copies rx388, and rx391 and rx313 the same way, inside the rx000 follower.

The rx000 copier keeps its own rules. Each book sends only for its own source,
and only through the follower's existing rx222 login. The books take turns on
the risk client's order query, then put the account box back on rx000.

rx388 has copied since the night of 2026-12-11. rx391 and rx313 start when
their books are created: the current book is the baseline. Orders already filled before a
book's start are history. A resting open from before the start is copied only
for the lots that trade after that. Any later order is copied only for the
lots that have actually traded, one second after that fill is seen, as a
market order. A spread is copied only when that account follows SP, and it
goes out on the same read unless SP delay is on. Pending size
is not copied. A close uses the same rule, and only for lots this book opened.
A close that only reduces history is ignored.
There is no tick offset and no hedge pairing. A spread order is copied as that
same spread, at its spread price: the exchange does not take a market order
on one. Lots already filled before this book could read spreads stay history.
"""
import json
import math
import os
import threading
import time

SOURCE = "rx388"
RESTORE = "rx000"
ROOT = r"C:\mom_trading"
LOG_PATH = os.path.join(ROOT, "follow_rx388.log")
STATE_PATH = os.path.join(ROOT, "runtime", "follow_rx388_state.json")
START_WALL = time.mktime((2026, 12, 11, 21, 0, 0, 0, 0, -1))
OPEN_WAIT = 1.0
QUERY_GAP = 1.0
BOOK_WAIT = 0.8
ACC_WAIT = 0.45
MAX_LOTS = 400
MAX_REJECTS = 5

# Each rx222 order the copier sends, with the source account and source 报单编号.
# The desk reads this file. Guessing from the risk-client book is only a fallback.
_LINK_LOCK = threading.Lock()
_LINK_KEEP = 4000


def links_path():
    override = os.environ.get("FOLLOW_LINKS")
    if override:
        return override
    return os.path.join(ROOT, "runtime", "follow_links.json")


def _read_link_rows(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError):
        return []
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _write_link_rows(path, rows):
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump({"rows": rows[-_LINK_KEEP:]}, handle, ensure_ascii=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def record_follow(ref, account, source_order, instrument="", qty=0):
    """Remember that this rx222 order ref follows one source order."""
    ref = str(ref or "").strip()
    account = str(account or "").strip()
    source_order = str(source_order or "").strip()
    if not ref or not account or not source_order:
        return
    path = links_path()
    with _LINK_LOCK:
        rows = _read_link_rows(path)
        for row in reversed(rows):
            # A ref is reused after the next login. Only fill the row that
            # does not yet have an exchange order number.
            if str(row.get("ref") or "") == ref and not str(row.get("sys") or ""):
                row["account"] = account
                row["source"] = source_order
                if instrument:
                    row["instrument"] = str(instrument)
                if qty:
                    row["qty"] = int(qty)
                _write_link_rows(path, rows)
                return
        rows.append({
            "ref": ref,
            "sys": "",
            "account": account,
            "source": source_order,
            "instrument": str(instrument or ""),
            "qty": int(qty or 0),
        })
        _write_link_rows(path, rows)


def record_sys(ref, sys_id):
    """Attach the exchange 报单编号 once the order comes back."""
    ref = str(ref or "").strip()
    sys_id = str(sys_id or "").strip()
    if not ref or not sys_id or sys_id in ("-1", "0"):
        return
    path = links_path()
    with _LINK_LOCK:
        rows = _read_link_rows(path)
        for row in reversed(rows):
            if str(row.get("ref") or "") != ref:
                continue
            current = str(row.get("sys") or "")
            if current == sys_id:
                return
            if current:
                continue
            row["sys"] = sys_id
            _write_link_rows(path, rows)
            return


BUY = "0"
SELL = "1"
OPEN = "0"
WORKING = ("1", "3")
TERMINAL = ("0", "2", "4", "5", "rejected")
CTP_DONE = ("0", "2", "4", "5", "rejected")

_QRY_REQ = __import__("re").compile(
    r"\[(0x[0-9A-Fa-f]+)\]<Req> ReqQryOrder \[([A-Za-z0-9]+)\]"
)
_QRY_ROW = __import__("re").compile(
    r"\[(0x[0-9A-Fa-f]+)\]<Rsp> QryOrder \[([A-Za-z0-9]+)\]\[([A-Za-z0-9]+(?:[ &][A-Za-z0-9]+)*)\]"
    r"\[orderSysID:(-?\d+)\]\[Status:\s*([0-9a-d])\]\[offset:\s*(\d)\]\[direc:\s*([01])\]"
    r"\[price:\s*(-?[0-9.]+)\]\[total:\s*(\d+)\]\[origa:\s*(\d+)\]\[traded:\s*(\d+)\]"
    r"\[([0-2][0-9]:[0-5][0-9]:[0-5][0-9])\]\[([0-2][0-9]:[0-5][0-9]:[0-5][0-9])\]\[hf:([123])\]"
)
_QRY_DONE = __import__("re").compile(r"\[(0x[0-9A-Fa-f]+)\]<Rsp> QryOrder finished")
_QRY_ERR = __import__("re").compile(r"\[(0x[0-9A-Fa-f]+)\]<Error> OnRspQryOrder")

_SIDE_NAME = {BUY: "buy", SELL: "sell"}
_MEM_SIDE = {"\u4e70": BUY, "\u5356": SELL}
_MEM_OFFSET = {
    "\u5f00\u4ed3": OPEN,
    "\u5e73\u4ed3": "1",
    "\u5f3a\u5e73": "2",
    "\u5e73\u4eca": "3",
    "\u5e73\u6628": "4",
}
_MEM_HEDGE = {"\u6295\u673a": "1", "\u5957\u5229": "2", "\u5957\u4fdd": "3"}
_MEM_STATUS = {
    "\u5168\u90e8\u6210\u4ea4": "0",
    "\u90e8\u5206\u6210\u4ea4\u8fd8\u5728\u961f\u5217": "1",
    "\u90e8\u5206\u6210\u4ea4\u4e0d\u5728\u961f\u5217": "2",
    "\u672a\u6210\u4ea4\u8fd8\u5728\u961f\u5217": "3",
    "\u672a\u6210\u4ea4\u4e0d\u5728\u961f\u5217": "4",
    "\u64a4\u5355": "5",
}

NIGHT_TO_0100 = {"cu", "al", "zn", "pb", "ni", "sn", "ss", "bc", "ao", "ad"}
NIGHT_TO_0230 = {"au", "ag"}


def log(msg, path=None):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = "%s %s" % (stamp, msg)
    target = path or LOG_PATH
    try:
        folder = os.path.dirname(target)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def strategy_for(exchanges, source, start, ticks=None):
    """A book for one source account, with its own log and state file."""
    return Strategy(
        exchanges,
        source=source,
        state_path=os.path.join(ROOT, "runtime", "follow_%s_state.json" % source),
        log_path=os.path.join(ROOT, "follow_%s.log" % source),
        start=start,
        ticks=ticks,
    )


def passive_limit(side, price, tick, preference):
    """Same-size limit, preference ticks more passive. None when the price is unusable."""
    try:
        price = float(price)
        tick = float(tick)
        preference = int(preference)
    except (TypeError, ValueError):
        return None
    if price <= 0 or tick <= 0 or preference < 0:
        return None
    steps = int(math.floor(price / tick + 0.5))
    steps += -preference if side == BUY else preference
    if steps <= 0:
        return None
    value = steps * tick
    if tick >= 1:
        return float(int(round(value)))
    return round(value, 6)


def combo_legs(instrument):
    """Leg contracts of a spread. Empty for an outright.

    The four exchange prefixes are SP and SPC on Dalian, SPD and IPS on
    Zhengzhou. Each name is the prefix, a space, then the two legs joined by &.
    """
    text = str(instrument or "").strip()
    if "&" not in text:
        return []
    legs = []
    for index, part in enumerate(text.split("&")):
        part = part.strip()
        if index == 0 and " " in part:
            part = part.split()[-1]
        if part:
            legs.append(part)
    return legs


def is_combo(instrument):
    return bool(combo_legs(instrument))


def exchange_for(instrument, exchanges):
    """Exchange of this contract. A spread uses a leg when the combo name is not listed."""
    exchanges = exchanges or {}
    found = exchanges.get(instrument) or ""
    if found:
        return found
    for leg in combo_legs(instrument):
        found = exchanges.get(leg) or ""
        if found:
            return found
    return ""


def product_of(instrument):
    legs = combo_legs(instrument)
    text = legs[0] if legs else str(instrument or "")
    letters = []
    for char in text:
        if char.isalpha():
            letters.append(char.lower())
        else:
            break
    return "".join(letters)


def tradable(instrument, exchange, when=None):
    """True while this contract's exchange is in a session.

    A normal Friday night is open, including SHFE and INE. Monday's night
    is Friday 21:00. Saturday and Sunday do not start a session. CFFEX has
    no night session.
    """
    when = when or time.localtime()
    weekday = when.tm_wday
    minutes = when.tm_hour * 60 + when.tm_min
    day = (
        (9 * 60 <= minutes < 10 * 60 + 15)
        or (10 * 60 + 30 <= minutes < 11 * 60 + 30)
        or (13 * 60 + 30 <= minutes < 15 * 60)
    )
    if weekday <= 4 and day:
        return True
    if exchange in ("CFFEX",):
        return False
    product = product_of(instrument)
    if product in NIGHT_TO_0230:
        if weekday <= 4 and minutes >= 21 * 60:
            return True
        return 1 <= weekday <= 5 and minutes < 2 * 60 + 30
    if product in NIGHT_TO_0100:
        if weekday <= 4 and minutes >= 21 * 60:
            return True
        return 1 <= weekday <= 5 and minutes < 60
    return weekday <= 4 and 21 * 60 <= minutes < 23 * 60


def target_lots(status, original, traded):
    """Lots to copy. Pending size is ignored; only traded lots count."""
    return max(0, int(traded or 0))


def opposite(side):
    return SELL if side == BUY else BUY


def net_key(instrument, side, hedge):
    return "%s|%s|%s" % (instrument, side, hedge)


FLIP_STATE = os.path.join(ROOT, "runtime", "close_flip_m.json")
FOLLOWED_SPREAD = "SP m2705&m2709"


def flip_done():
    """True after rx222 has been flipped onto the copied m2705/m2709 side."""
    try:
        with open(FLIP_STATE, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError):
        return False
    return bool(payload.get("done"))


def spread_leg_held(combo_side, legs, instrument):
    """Side of this spread leg. A buy of SP m2705&m2709 is long m2705 and short m2709."""
    if instrument not in legs or len(legs) != 2:
        return ""
    if combo_side == BUY:
        return BUY if instrument == legs[0] else SELL
    if combo_side == SELL:
        return SELL if instrument == legs[0] else BUY
    return ""


def cover_key(net, instrument, held, hedge):
    """Net key a close reduces. A leg close can reduce the spread that opened it."""
    direct = net_key(instrument, held, hedge)
    if int((net or {}).get(direct) or 0) > 0:
        return direct
    found = []
    for key, qty in (net or {}).items():
        if int(qty or 0) <= 0:
            continue
        parts = str(key).split("|")
        if len(parts) != 3 or parts[2] != str(hedge or "1"):
            continue
        combo, side = parts[0], parts[1]
        if spread_leg_held(side, combo_legs(combo), instrument) == held:
            found.append(key)
    if len(found) == 1:
        return found[0]
    return direct


def holds_followed_spread(action):
    instrument = str((action or {}).get("instrument") or "")
    key = str((action or {}).get("key") or "")
    return instrument == FOLLOWED_SPREAD or key.startswith(FOLLOWED_SPREAD + "|")


def ctp_offset(offset, exchange):
    if offset == OPEN:
        return "0"
    if exchange in ("SHFE", "INE"):
        if offset == "4":
            return "4"
        return "3"
    if offset == "3":
        return "3"
    if offset == "4":
        return "4"
    return "1"


def copy_offset(op, row):
    """An open copies as an open. A cut of an open must close, not sell-open."""
    exchange = row.get("exchange") or ""
    if op == "open":
        return ctp_offset(OPEN, exchange)
    raw = row.get("offset") or ""
    if raw == OPEN:
        raw = "1"
    return ctp_offset(raw, exchange)


def row_from_match(match, exchanges):
    (
        _req, account, instrument, order_id, status, offset, direc, price,
        _remain, original, traded, when, _updated, hedge,
    ) = match.groups()
    return {
        "account": account,
        "instrument": instrument,
        "side": direc,
        "offset": offset,
        "price": float(price),
        "hedge": hedge,
        "traded": int(traded),
        "order_id": order_id,
        "status": status,
        "original": int(original),
        "when": when,
        "exchange": exchange_for(instrument, exchanges),
    }


def row_from_memory(order, exchanges):
    side = _MEM_SIDE.get(order.get("side"))
    offset = _MEM_OFFSET.get(order.get("offset"))
    hedge = _MEM_HEDGE.get(order.get("hedge"))
    status = _MEM_STATUS.get(order.get("status"))
    if not side or not offset or not hedge or not status:
        return None
    instrument = order.get("instrument") or ""
    return {
        "account": order.get("account") or "",
        "instrument": instrument,
        "side": side,
        "offset": offset,
        "price": float(order.get("price") or 0),
        "hedge": hedge,
        "traded": int(order.get("traded") or 0),
        "order_id": str(order.get("order_id") or ""),
        "status": status,
        "original": int(order.get("original") or 0),
        "when": order.get("when") or "",
        "exchange": exchange_for(instrument, exchanges),
    }


class OrderTail:
    """Full order-book snapshots for one account, from today's Rohon log."""

    def __init__(self, account, exchanges):
        self.account = account
        self.exchanges = exchanges
        self.pos = {}
        self.rest = {}
        self.batches = {}
        self.batch_account = {}
        self.ready = []
        self.signals = []
        self.batches_seen = 0

    def _files(self):
        day = time.strftime("%Y-%m-%d")
        year, month, _day = day.split("-")
        directory = os.path.join(ROOT, "ronghang", "log_files", "logfiles-%s" % year, month, day)
        found = []
        if not os.path.isdir(directory):
            return found
        for name in os.listdir(directory):
            if name.startswith("Rohonlog_") and name.endswith(".log"):
                found.append(os.path.join(directory, name))
        return found

    def prime(self):
        for path in self._files():
            try:
                self.pos[path] = os.path.getsize(path)
            except OSError:
                self.pos[path] = 0

    def poll(self):
        for path in self._files():
            self._read(path)
        snaps = self.ready
        self.ready = []
        return snaps

    def _read(self, path):
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        offset = self.pos.get(path)
        if offset is None:
            offset = size
            self.pos[path] = size
        if size < offset:
            offset = 0
            self.rest[path] = b""
        if size == offset:
            return
        try:
            with open(path, "rb") as handle:
                handle.seek(offset)
                chunk = handle.read()
                self.pos[path] = handle.tell()
        except OSError:
            return
        data = self.rest.get(path, b"") + chunk
        if data and not data.endswith(b"\n"):
            cut = data.rfind(b"\n")
            if cut < 0:
                self.rest[path] = data
                return
            self.rest[path] = data[cut + 1 :]
            data = data[:cut]
        else:
            self.rest[path] = b""
        if not data:
            return
        for line in data.decode("gbk", "replace").splitlines():
            if "ChangeAcc" in line or "accountinfo" in line:
                self.signals.append(line)
            if "QryOrder" in line or "OnRspQryOrder" in line:
                self._line(line)

    def _line(self, line):
        req = _QRY_REQ.search(line)
        if req is not None:
            ident, account = req.group(1), req.group(2)
            self.batches[ident] = []
            self.batch_account[ident] = account
            return
        row = _QRY_ROW.search(line)
        if row is not None:
            ident, account = row.group(1), row.group(2)
            self.batch_account[ident] = account
            if account == self.account:
                self.batches.setdefault(ident, []).append(row_from_match(row, self.exchanges))
            return
        done = _QRY_DONE.search(line)
        if done is not None:
            self._commit(done.group(1), accept_empty=True)
            return
        err = _QRY_ERR.search(line)
        if err is not None:
            ident = err.group(1)
            if "\u6ca1\u6709\u62a5\u5355\u8bb0\u5f55" in line:
                self.batches.setdefault(ident, [])
                self._commit(ident, accept_empty=True)
            else:
                self.batches.pop(ident, None)
                self.batch_account.pop(ident, None)

    def _commit(self, ident, accept_empty):
        account = self.batch_account.get(ident)
        rows = self.batches.pop(ident, None)
        if account != self.account or rows is None:
            return
        if not rows and not accept_empty:
            return
        self.batches_seen += 1
        self.ready.append(rows)

    def saw_account(self, account):
        needle = "[%s]" % account
        found = False
        kept = []
        for line in self.signals:
            if needle in line and ("ChangeAcc" in line or "accountinfo" in line):
                found = True
            else:
                kept.append(line)
        self.signals = kept[-20:]
        return found


class Book:
    """Which source orders to copy, and how many lots rx222 already copied."""

    def __init__(self, start=START_WALL, path=None, source=None):
        self.start = float(start)
        self.path = path
        self.source = source
        self.history = set()
        self.pending = {}
        self.tracked = {}
        self.net = {}
        self.inflight = {}
        self.armed = False
        self.saw_before = False
        self.late = False
        self.combo_baseline = True

    def save(self):
        if not self.path:
            return
        tracked = {}
        for oid, row in self.tracked.items():
            tracked[oid] = {
                "instrument": row["instrument"],
                "side": row["side"],
                "offset": row["offset"],
                "hedge": row["hedge"],
                "exchange": row.get("exchange") or "",
                "status": row.get("status") or "",
                "original": int(row.get("original") or 0),
                "traded": int(row.get("traded") or 0),
                "when": row.get("when") or "",
                "open_filled": int(row.get("open_filled") or 0),
                "open_sent": int(row.get("open_sent") or 0),
                "close_filled": int(row.get("close_filled") or 0),
                "close_sent": int(row.get("close_sent") or 0),
                "cut_filled": int(row.get("cut_filled") or 0),
                "cut_sent": int(row.get("cut_sent") or 0),
                "dead": bool(row.get("dead")),
                "rejects": int(row.get("rejects") or 0),
                "first_wall": float(row.get("first_wall") or 0),
                "grow_wall": float(row.get("grow_wall") or 0),
            }
        payload = {
            "armed": self.armed,
            "saw_before": self.saw_before,
            "late": self.late,
            "combo_baseline": self.combo_baseline,
            "history": sorted(self.history),
            "pending": self.pending,
            "net": self.net,
            "tracked": tracked,
        }
        folder = os.path.dirname(self.path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        temp = self.path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, self.path)

    def load(self, mono, wall):
        if not self.path or not os.path.exists(self.path):
            return False
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError, TypeError):
            return False
        self.armed = bool(payload.get("armed"))
        self.saw_before = bool(payload.get("saw_before"))
        self.late = bool(payload.get("late"))
        if "combo_baseline" in payload:
            self.combo_baseline = bool(payload.get("combo_baseline"))
        else:
            self.combo_baseline = True
        self.history = set(str(item) for item in payload.get("history") or [])
        self.pending = {str(key): int(value) for key, value in (payload.get("pending") or {}).items()}
        self.net = {str(key): int(value) for key, value in (payload.get("net") or {}).items()}
        self.tracked = {}
        for oid, raw in (payload.get("tracked") or {}).items():
            row = dict(raw)
            row["id"] = str(oid)
            row["open_reserved"] = 0
            row["close_reserved"] = 0
            row["cut_reserved"] = 0
            row["miss"] = 0
            row["cooldown"] = 0
            age = max(0.0, float(wall) - float(row.get("first_wall") or wall))
            row["first_mono"] = float(mono) - age
            grow_age = max(0.0, float(wall) - float(row.get("grow_wall") or wall))
            row["grow_mono"] = float(mono) - grow_age
            row["last_target"] = target_lots(row.get("status"), row.get("original"), row.get("traded"))
            self.tracked[str(oid)] = row
        return True

    def note_snapshot(self, orders, mono, wall):
        by_id = {}
        for order in orders:
            oid = str(order.get("order_id") or "")
            if oid and oid not in ("-1", "0"):
                by_id[oid] = order
        if wall < self.start:
            self.saw_before = True
            self._remember_old(by_id)
            self.save()
            return []
        if not self.armed:
            self.armed = True
            self.combo_baseline = False
            if not self.saw_before:
                self.late = True
                self._remember_old(by_id)
                self.save()
                return []
            self.save()
        if self.combo_baseline and by_id:
            self._baseline_combos(by_id)
        actions = []
        for oid, row in list(self.tracked.items()):
            if oid in self.history or oid in by_id or row.get("dead"):
                if oid in by_id:
                    row["miss"] = 0
                continue
            row["miss"] = int(row.get("miss") or 0) + 1
            if row["miss"] < 2 or row.get("status") not in WORKING:
                continue
            ghost = dict(row)
            ghost["status"] = "5"
            actions.extend(self._plan(oid, ghost, mono, wall))
        opens, closes = [], []
        for oid, order in by_id.items():
            if oid in self.history:
                continue
            if order.get("offset") == OPEN:
                opens.append((oid, order))
            else:
                closes.append((oid, order))
        for oid, order in opens + closes:
            actions.extend(self._plan(oid, order, mono, wall))
        return actions

    def note_clock(self, mono, wall):
        if not self.armed or wall < self.start:
            return []
        actions = []
        for oid, row in list(self.tracked.items()):
            if row.get("dead"):
                continue
            actions.extend(self._plan(oid, row, mono, wall))
        return actions

    def see(self, order, mono, wall):
        """One order from process memory. It does not cancel missing ids."""
        oid = str(order.get("order_id") or "")
        if not oid or oid in ("-1", "0"):
            return []
        if wall < self.start:
            self.saw_before = True
            self._remember_old({oid: order})
            return []
        if not self.armed:
            return []
        if oid in self.history:
            return []
        return self._plan(oid, order, mono, wall)

    def _blank(self, oid, order, mono, wall):
        row = self.tracked.get(oid)
        if row is None:
            row = {
                "id": oid,
                "first_mono": mono,
                "first_wall": wall,
                "grow_mono": mono,
                "grow_wall": wall,
                "last_target": None,
                "open_filled": 0,
                "open_sent": 0,
                "open_reserved": 0,
                "close_filled": 0,
                "close_sent": 0,
                "close_reserved": 0,
                "cut_filled": 0,
                "cut_sent": 0,
                "cut_reserved": 0,
                "dead": False,
                "miss": 0,
                "rejects": 0,
                "cooldown": 0,
            }
            self.tracked[oid] = row
        if oid in self.pending and not row.get("fill_only"):
            row["fill_only"] = True
            row["fill_base"] = int(self.pending[oid])
        row["instrument"] = order.get("instrument") or row.get("instrument") or ""
        row["side"] = order.get("side") or row.get("side") or ""
        row["offset"] = order.get("offset") or row.get("offset") or ""
        row["hedge"] = order.get("hedge") or row.get("hedge") or "1"
        row["exchange"] = order.get("exchange") or row.get("exchange") or ""
        row["status"] = order.get("status") or ""
        row["original"] = int(order.get("original") or 0)
        row["traded"] = int(order.get("traded") or 0)
        row["when"] = order.get("when") or row.get("when") or ""
        raw_price = order.get("price")
        if raw_price not in (None, ""):
            try:
                row["price"] = float(raw_price)
            except (TypeError, ValueError):
                pass
        return row

    def _held(self, row):
        total = 0
        for item in self.inflight.values():
            if item["source"] == row["id"] and item["bucket"] == "open":
                total += int(item["qty"]) - int(item["traded"])
        return total

    def _closing(self, key):
        total = 0
        for item in self.inflight.values():
            if item["op"] == "close" and item["key"] == key:
                total += int(item["qty"]) - int(item["traded"])
        for row in self.tracked.values():
            if net_key(row.get("instrument"), row.get("side") if row.get("offset") == OPEN else opposite(row.get("side")), row.get("hedge")) == key:
                total += int(row.get("cut_reserved") or 0)
            held = row.get("side") if row.get("offset") != OPEN else None
            close_key = row.get("cover_key") or (
                net_key(row.get("instrument"), opposite(row.get("side")), row.get("hedge")) if held else ""
            )
            if held and close_key == key:
                total += int(row.get("close_reserved") or 0)
        return total

    def _settings(self):
        pinned = getattr(self, "copy_settings", None)
        if isinstance(pinned, dict):
            return pinned
        if not self.source:
            return None
        try:
            import mirror_lots
            return mirror_lots.source_row(self.source)
        except Exception:
            return None

    def _follow_sp(self):
        """Spreads are copied unless this account has turned follow-SP off."""
        row = self._settings()
        if not isinstance(row, dict):
            return True
        return bool(row.get("sp_on", True))

    def _plan(self, oid, order, mono, wall):
        if oid in self.history:
            return []
        if is_combo(order.get("instrument")) and not self._follow_sp():
            if int(order.get("traded") or 0) > 0:
                skipped = self._blank(oid, order, mono, wall)
                skipped["dead"] = True
            return []
        row = self._blank(oid, order, mono, wall)
        if row.get("dead"):
            return []
        if mono < float(row.get("cooldown") or 0):
            return []
        if int(row.get("rejects") or 0) >= MAX_REJECTS:
            row["dead"] = True
            return []
        if row["offset"] == OPEN:
            return self._plan_open(row, mono, wall)
        return self._plan_close(row, mono, wall)

    def _baseline_combos(self, by_id):
        """Spreads already on the book when parsing starts are not new fills.

        A resting spread is kept, and only lots that trade after this are copied.
        One that has already finished is history.
        """
        for oid, order in by_id.items():
            if not is_combo(order.get("instrument")):
                continue
            if oid in self.history or oid in self.tracked or oid in self.pending:
                continue
            if self._resting_open(order):
                self.pending[oid] = int(order.get("traded") or 0)
            else:
                self.history.add(oid)
        self.combo_baseline = False
        self.save()

    def _remember_old(self, by_id):
        """Filled orders from before the night open are ignored.

        A resting open is kept. Only lots that trade after that baseline are copied.
        """
        for oid, order in by_id.items():
            traded = int(order.get("traded") or 0)
            if oid in self.pending:
                if traded > int(self.pending[oid]):
                    self.pending[oid] = traded
                if not self._resting_open(order):
                    self.history.add(oid)
                    self.pending.pop(oid, None)
                continue
            if oid in self.history:
                continue
            if self._resting_open(order):
                self.pending[oid] = traded
            else:
                self.history.add(oid)

    def _resting_open(self, order):
        return (
            order.get("offset") == OPEN
            and order.get("status") in WORKING
            and int(order.get("traded") or 0) < int(order.get("original") or 0)
        )

    def _wait(self, row=None):
        """Seconds after a fill is seen. A spread waits only when SP delay is on."""
        if row is not None and is_combo(row.get("instrument")):
            settings = self._settings()
            if not isinstance(settings, dict):
                return 0.0
            try:
                import mirror_lots
                return float(mirror_lots.sp_delay_seconds(settings))
            except Exception:
                return 0.0
        if not self.source:
            return OPEN_WAIT
        try:
            import mirror_lots
            settings = mirror_lots.source_row(self.source)
        except Exception:
            return OPEN_WAIT
        return float(mirror_lots.delay_seconds(settings))

    def _note_target(self, row, target, mono, wall):
        """Remember the filled size. True once that size has been seen for the delay."""
        last = row.get("last_target")
        if last is None:
            row["last_target"] = target
            row["grow_mono"] = row["first_mono"]
            row["grow_wall"] = row["first_wall"]
        elif target > int(last):
            row["last_target"] = target
            row["grow_mono"] = mono
            row["grow_wall"] = wall
        else:
            row["last_target"] = target
        return mono - float(row["grow_mono"]) >= self._wait(row)

    def _open_have(self, row):
        """Lots of this order still on, counting a cut that put an early copy back."""
        inflight = self._held(row)
        unresolved = max(0, int(row["open_sent"]) - int(row["open_filled"]) - inflight - int(row["open_reserved"]))
        opened = int(row["open_filled"]) + inflight + int(row["open_reserved"]) + unresolved
        covered = int(row["cut_filled"]) + int(row["cut_reserved"]) + self._cut_inflight(row["id"])
        return max(0, opened - covered)

    def _plan_open(self, row, mono, wall):
        if row.get("fill_only"):
            target = max(0, int(row["traded"]) - int(row.get("fill_base") or 0))
        else:
            target = target_lots(row["status"], row["original"], row["traded"])
        ready = self._note_target(row, target, mono, wall)
        inflight = self._held(row)
        if target == 0 and int(row["open_filled"]) == 0 and inflight == 0 and int(row["open_reserved"]) == 0:
            if row["status"] not in WORKING:
                row["dead"] = True
            return []
        have = self._open_have(row)
        sendable = target if ready else min(target, have)
        actions = []
        need = sendable - have
        if need > 0:
            actions.append(self._reserve_open(row, need))
        excess = int(row["open_filled"]) - target
        if excess > 0 and inflight == 0:
            cover = int(row["cut_filled"]) + int(row["cut_reserved"]) + self._cut_inflight(row["id"])
            cut = excess - cover
            if cut > 0:
                key = net_key(row["instrument"], row["side"], row["hedge"])
                room = int(self.net.get(key) or 0) - self._close_load(key)
                cut = min(cut, room)
                if cut > 0:
                    actions.append(self._reserve_close(row, cut, "cut"))
        return [item for item in actions if item]

    def _cut_inflight(self, oid):
        total = 0
        for item in self.inflight.values():
            if item["source"] == oid and item["bucket"] == "cut":
                total += int(item["qty"]) - int(item["traded"])
        return total

    def _close_load(self, key):
        total = 0
        for item in self.inflight.values():
            if item["op"] == "close" and item["key"] == key:
                total += int(item["qty"]) - int(item["traded"])
        for row in self.tracked.values():
            total += int(row.get("cut_reserved") or 0) if net_key(row.get("instrument"), row.get("side"), row.get("hedge")) == key and row.get("offset") == OPEN else 0
            if row.get("offset") != OPEN:
                held = opposite(row.get("side"))
                close_key = row.get("cover_key") or net_key(row.get("instrument"), held, row.get("hedge"))
                if close_key == key:
                    total += int(row.get("close_reserved") or 0)
        return total

    def _plan_close(self, row, mono, wall):
        target = target_lots(row["status"], row["original"], row["traded"])
        ready = self._note_target(row, target, mono, wall)
        held = opposite(row["side"])
        key = cover_key(self.net, row["instrument"], held, row["hedge"])
        row["cover_key"] = key
        room = int(self.net.get(key) or 0) - self._close_load(key)
        opening = self._opening(key)
        if room <= 0 and opening <= 0 and int(row["close_filled"]) == 0 and int(row["close_reserved"]) == 0:
            if not self._opening(key):
                row["dead"] = True
            return []
        already = int(row["close_filled"]) + int(row["close_reserved"]) + self._close_inflight(row["id"])
        due = target if ready else min(target, already)
        take = min(due, max(room, 0)) - already
        if take <= 0:
            return []
        action = self._reserve_close(row, take, "close")
        if action:
            action["key"] = key
        return [action] if action else []

    def _opening(self, key):
        total = 0
        for row in self.tracked.values():
            if row.get("offset") != OPEN or row.get("dead"):
                continue
            if net_key(row.get("instrument"), row.get("side"), row.get("hedge")) != key:
                continue
            total += int(row.get("open_reserved") or 0)
            total += self._held(row)
        return total

    def _close_inflight(self, oid):
        total = 0
        for item in self.inflight.values():
            if item["source"] == oid and item["bucket"] == "close":
                total += int(item["qty"]) - int(item["traded"])
        return total

    def _reserve_open(self, row, qty):
        qty = int(qty)
        if qty < 1 or qty > MAX_LOTS:
            return None
        row["open_reserved"] = int(row.get("open_reserved") or 0) + qty
        return self._action(row, "open", row["side"], qty, "open")

    def _reserve_close(self, row, qty, bucket):
        qty = int(qty)
        if qty < 1 or qty > MAX_LOTS:
            return None
        held = row["side"] if bucket == "cut" else opposite(row["side"])
        order_side = opposite(held)
        field = "cut_reserved" if bucket == "cut" else "close_reserved"
        row[field] = int(row.get(field) or 0) + qty
        return self._action(row, "close", order_side, qty, bucket)

    def _action(self, row, op, side, qty, bucket):
        held = row["side"] if row["offset"] == OPEN else opposite(row["side"])
        if bucket == "cut":
            held = row["side"]
        return {
            "op": op,
            "instrument": row["instrument"],
            "side": "buy" if side == BUY else "sell",
            "side_code": side,
            "hedge": row["hedge"],
            "qty": int(qty),
            "source": row["id"],
            "exchange": row.get("exchange") or "",
            "offset": copy_offset(op, row),
            "bucket": bucket,
            "key": net_key(row["instrument"], held if op == "close" else side, row["hedge"]),
            "price": float(row.get("price") or 0),
        }

    def unreserve(self, action):
        row = self.tracked.get(action["source"])
        if row is None:
            return
        field = {"open": "open_reserved", "cut": "cut_reserved", "close": "close_reserved"}[action["bucket"]]
        row[field] = max(0, int(row.get(field) or 0) - int(action["qty"]))

    def mark_sent(self, ref, action):
        row = self.tracked.get(action["source"])
        if row is None:
            return
        field = {"open": "open_reserved", "cut": "cut_reserved", "close": "close_reserved"}[action["bucket"]]
        sent = {"open": "open_sent", "cut": "cut_sent", "close": "close_sent"}[action["bucket"]]
        row[field] = max(0, int(row.get(field) or 0) - int(action["qty"]))
        row[sent] = int(row.get(sent) or 0) + int(action["qty"])
        self.inflight[str(ref)] = {
            "source": action["source"],
            "op": action["op"],
            "bucket": action["bucket"],
            "key": action["key"],
            "qty": int(action["qty"]),
            "traded": 0,
            "instrument": action["instrument"],
            "exchange": action["exchange"],
            "at": time.monotonic(),
        }
        self.save()

    def on_report(self, ref, traded, status, message):
        item = self.inflight.get(str(ref))
        if item is None:
            return None
        traded = max(0, int(traded or 0))
        delta = traded - int(item["traded"])
        if delta < 0:
            delta = 0
        item["traded"] = traded
        row = self.tracked.get(item["source"])
        if row is not None and delta:
            if item["bucket"] == "open":
                row["open_filled"] = int(row["open_filled"]) + delta
                self.net[item["key"]] = int(self.net.get(item["key"]) or 0) + delta
            elif item["bucket"] == "cut":
                row["cut_filled"] = int(row["cut_filled"]) + delta
                self.net[item["key"]] = max(0, int(self.net.get(item["key"]) or 0) - delta)
            else:
                row["close_filled"] = int(row["close_filled"]) + delta
                self.net[item["key"]] = max(0, int(self.net.get(item["key"]) or 0) - delta)
        finished = status in CTP_DONE
        if finished:
            leftover = int(item["qty"]) - traded
            if row is not None and leftover > 0:
                sent_field = {"open": "open_sent", "cut": "cut_sent", "close": "close_sent"}[item["bucket"]]
                row[sent_field] = max(0, int(row.get(sent_field) or 0) - leftover)
            if status == "rejected" and row is not None:
                row["rejects"] = int(row.get("rejects") or 0) + 1
                row["cooldown"] = time.monotonic() + (30.0 if message and "\u4ea4\u6613\u65f6\u95f4" in message else 1.0)
                if row["rejects"] >= MAX_REJECTS or (message and "\u4ea4\u6613\u65f6\u95f4" in message and row["rejects"] >= 3):
                    row["dead"] = True
            self.inflight.pop(str(ref), None)
            self.save()
        elif delta:
            self.save()
        return item


class MemoryWatch:
    """Same order-struct scan as the rx000 copier, aimed at one source account."""

    def __init__(self, pid, source=None):
        self.pid = pid
        self.handle = None
        self.known = {}
        self.hot = set()
        self.mention = set()
        self.source = source or SOURCE
        self.needle = self.source.encode("ascii")
        self.ready = False

    def open(self):
        if self.handle:
            return True
        try:
            import ctypes
            import live_positions as lp
        except ImportError:
            return False
        self.lp = lp
        self.kernel = lp.kernel32
        self.handle = self.kernel.OpenProcess(0x0410, False, int(self.pid))
        self.ready = bool(self.handle)
        return self.ready

    def poll(self, exchanges):
        if not self.open():
            return []
        lp = self.lp
        found = []
        try:
            current = {base: size for base, size in lp.regions(self.handle)}
        except Exception:
            return []
        if not self.known:
            chosen = list(current.items())
        else:
            chosen = []
            for base, size in current.items():
                if base in self.hot or base in self.mention or base not in self.known or self.known.get(base) != size:
                    chosen.append((base, size))
        for base, size in chosen:
            data = lp.read(self.handle, base, size)
            if len(data) < 220 or self.needle not in data:
                continue
            self.mention.add(base)
            start = 0
            while True:
                at = data.find(self.needle, start)
                if at < 0:
                    break
                start = at + 1
                order_at = at + 326
                if order_at + 36 > len(data):
                    continue
                try:
                    order = lp.parse_order(data, order_at)
                except (UnicodeDecodeError, ValueError, TypeError):
                    order = None
                if order is None or order.get("account") != self.source or not order.get("listed"):
                    continue
                mapped = row_from_memory(order, exchanges)
                if mapped and mapped["order_id"] not in ("", "-1", "0"):
                    found.append(mapped)
                    self.hot.add(base)
        self.known = current
        return found


class Strategy:
    def __init__(self, exchanges, source=None, state_path=None, log_path=None, start=None, ticks=None):
        self.source = source or SOURCE
        self.log_path = log_path or LOG_PATH
        self.start = START_WALL if start is None else float(start)
        self.exchanges = exchanges or {}
        self.ticks = ticks or {}
        self.book = Book(self.start, state_path or STATE_PATH, self.source)
        self.tail = OrderTail(self.source, self.exchanges)
        self.memory = None
        self.disabled = False
        self.phase = "idle"
        self.phase_at = 0.0
        self.next_query = 0.0
        self.use_query = False
        self.misses = 0
        self.skips = set()
        self.next_beat = time.time() + 30
        self.batch_mark = 0
        try:
            self.self_ok = self_check()
        except Exception:
            self.self_ok = False
            self.disabled = True
            self._log("%s self-check failed, strategy will not send" % self.source)
            return
        loaded = self.book.load(time.monotonic(), time.time())
        try:
            self.tail.prime()
        except OSError:
            pass
        self._log(
            "%s book loaded=%s history=%s armed=%s start=%s"
            % (self.source, loaded, len(self.book.history), self.book.armed, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.start)))
        )

    def _log(self, msg):
        log(msg, self.log_path)

    def tick(self, client, trader, query_out, wall, ui=True):
        if self.disabled:
            return False
        mono = time.monotonic()
        try:
            self._consume(trader, mono, wall)
            self._pull(trader, mono)
            if not ui:
                return False
            return self._ui(client, query_out, wall, mono)
        finally:
            if ui and self.phase == "idle":
                try:
                    if client.account_text() not in ("", RESTORE):
                        client.set_account(RESTORE, query=False)
                except Exception:
                    pass

    def _consume(self, trader, mono, wall):
        for snap in self.tail.poll():
            self._act(trader, self.book.note_snapshot(snap, mono, wall), wall)
        self._act(trader, self.book.note_clock(mono, wall), wall)

    def _act(self, trader, actions, wall):
        for action in actions:
            if not self._allow(action, wall):
                self.book.unreserve(action)
                continue
            self._send(trader, action)

    def _copy_settings(self):
        try:
            import mirror_lots
            return mirror_lots.source_row(self.source)
        except Exception:
            return None

    def _allow(self, action, wall):
        settings = self._copy_settings()
        if settings and settings.get("paused"):
            self._once(self.source, "paused", "%s paused, not copying" % self.source)
            return False
        if wall < self.start or not self.book.armed:
            return False
        if int(action["qty"]) < 1 or int(action["qty"]) > MAX_LOTS:
            self._once(action["source"], "size", "skip %s qty=%s" % (action["instrument"], action["qty"]))
            return False
        if not action.get("exchange"):
            self._once(action["source"], "exch", "skip %s, no exchange" % action["instrument"])
            return False
        when = time.localtime(wall)
        if not tradable(action["instrument"], action["exchange"], when):
            self._once(action["source"], "hours", "wait %s, session closed" % action["instrument"])
            return False
        if action.get("op") == "close" and holds_followed_spread(action) and not flip_done():
            self._once(
                action.get("source") or "",
                "flip-close",
                "%s close of %s waits until rx222 m2705/m2709 is flipped to the copied side"
                % (self.source, action.get("instrument")),
            )
            return False
        return True

    def _once(self, source, kind, msg):
        mark = "%s:%s" % (source, kind)
        if mark in self.skips:
            return
        self.skips.add(mark)
        self._log(msg)

    def _send(self, trader, action):
        settings = self._copy_settings()
        if is_combo(action["instrument"]):
            price = float(action.get("price") or 0)
            ref, ret = trader.send(
                action["instrument"],
                action["exchange"],
                action.get("side_code") or BUY,
                action["offset"],
                action["hedge"],
                price,
                int(action["qty"]),
            )
            self.book.mark_sent(ref, action)
            self._remember(ref, ret, action)
            live = self.book.inflight.get(str(ref))
            if live is not None:
                live["leave"] = True
            self._log(
                "%s %s %s %s %s vol=%s px=%s ref=%s ret=%s source=%s"
                % (self.source, action["op"], action["instrument"], action["side"], action["bucket"], action["qty"], price, ref, ret, action["source"])
            )
            if ret != 0:
                self.book.on_report(ref, 0, "rejected", "ret=%s" % ret)
            return
        if settings and settings.get("ticks_on"):
            tick = float((self.ticks or {}).get(action["instrument"]) or 0)
            limit = passive_limit(action.get("side_code"), action.get("price"), tick, settings.get("ticks_set") or 0)
            if limit is not None:
                ref, ret = trader.send(
                    action["instrument"],
                    action["exchange"],
                    action.get("side_code") or BUY,
                    action["offset"],
                    action["hedge"],
                    limit,
                    int(action["qty"]),
                )
                self.book.mark_sent(ref, action)
                self._remember(ref, ret, action)
                self._log(
                    "%s %s %s %s %s vol=%s px=%s ref=%s ret=%s source=%s"
                    % (self.source, action["op"], action["instrument"], action["side"], action["bucket"], action["qty"], limit, ref, ret, action["source"])
                )
                if ret != 0:
                    self.book.on_report(ref, 0, "rejected", "ret=%s" % ret)
                return
            self._once(action["source"], "tick-price", "%s ticks on but no price for %s, market instead" % (self.source, action["instrument"]))
        style = "five" if action["exchange"] in ("SHFE", "INE") else "any"
        ref, ret = trader.send_market(
            action["instrument"],
            action["exchange"],
            action["side"],
            action["offset"],
            action["hedge"],
            int(action["qty"]),
            style,
        )
        self.book.mark_sent(ref, action)
        self._remember(ref, ret, action)
        self._log(
            "%s %s %s %s %s vol=%s ref=%s ret=%s source=%s"
            % (self.source, action["op"], action["instrument"], action["side"], action["bucket"], action["qty"], ref, ret, action["source"])
        )
        if ret != 0:
            self.book.on_report(ref, 0, "rejected", "ret=%s" % ret)

    def _remember(self, ref, ret, action):
        if ret != 0:
            return
        try:
            record_follow(
                ref,
                self.source,
                action.get("source") or "",
                action.get("instrument") or "",
                action.get("qty") or 0,
            )
        except Exception:
            self._log("could not record follow ref=%s" % ref)

    def _pull(self, trader, mono):
        for ref, item in list(self.book.inflight.items()):
            live = trader.snapshot(ref)
            if live is None:
                continue
            sys_id = str(live.get("sys_id") or "").strip()
            if sys_id:
                try:
                    record_sys(ref, sys_id)
                except Exception:
                    self._log("could not record order id ref=%s" % ref)
            status = live.get("status") or ""
            if status == "sending" and mono - float(item.get("at") or mono) > 3:
                continue
            self.book.on_report(ref, live.get("traded") or 0, status, live.get("message") or "")
            if status in ("1", "3") and not item.get("leave") and mono - float(item.get("at") or mono) > 2:
                trader.cancel(ref, item["instrument"], item["exchange"])

    def _ui(self, client, query_out, wall, mono):
        if wall >= self.next_beat:
            nets = ",".join("%s=%s" % (key, qty) for key, qty in sorted(self.book.net.items()) if qty) or "flat"
            self._log(
                "%s alive phase=%s batches=%s history=%s pending=%s tracked=%s net=%s edit=%s"
                % (
                    self.source,
                    self.phase,
                    self.tail.batches_seen,
                    len(self.book.history),
                    len(self.book.pending),
                    len(self.book.tracked),
                    nets,
                    client.account_text(),
                )
            )
            self.book.save()
            self.next_beat = wall + 30
        if self.phase == "idle":
            if query_out or wall < self.next_query:
                return False
            client.set_account(self.source, query=self.use_query)
            self.batch_mark = self.tail.batches_seen
            if self.use_query:
                self.phase = "wait-acc"
            else:
                client.click_orders()
                self.phase = "wait-book"
            self.phase_at = wall
            return True
        if self.phase == "wait-acc":
            if self.tail.saw_account(self.source) or wall - self.phase_at >= ACC_WAIT:
                client.click_orders()
                self.phase = "wait-book"
                self.phase_at = wall
            elif wall - self.phase_at > 3:
                self._abort(client, wall)
            return True
        if self.phase == "wait-book":
            if self.tail.batches_seen > self.batch_mark:
                self.misses = 0
                self._back(client, wall)
            elif wall - self.phase_at >= BOOK_WAIT:
                self.misses += 1
                if self.misses >= 3 and not self.use_query:
                    self.use_query = True
                    self._log("%s order query did not switch, using account query click" % self.source)
                self._back(client, wall)
            return True
        if self.phase == "wait-back":
            if self.tail.saw_account(RESTORE) or wall - self.phase_at >= ACC_WAIT:
                self.phase = "idle"
                self.next_query = wall + QUERY_GAP
                return False
            if wall - self.phase_at > 3:
                self._abort(client, wall)
            return True
        self._abort(client, wall)
        return False

    def _back(self, client, wall):
        client.set_account(RESTORE, query=self.use_query)
        self.phase = "wait-back" if self.use_query else "idle"
        self.phase_at = wall
        if self.phase == "idle":
            self.next_query = wall + QUERY_GAP

    def _abort(self, client, wall):
        try:
            client.set_account(RESTORE, query=False)
        except Exception:
            pass
        self.phase = "idle"
        self.next_query = wall + QUERY_GAP
        self._log("%s query aborted, account restored" % self.source)


def tick_books(books, turn, client, trader, query_out, wall):
    """Run every book once. Only one book may switch the risk-client account.

    A book that is already on the account screen keeps it. Otherwise the next
    book in turn is offered the screen, and a book that declines leaves it
    for the one after. rx000 still queries between those turns.
    """
    if not books:
        return False, turn
    active = None
    for book in books:
        if book.phase != "idle":
            active = book
            break
    if active is not None:
        hold = False
        for book in books:
            if book.tick(client, trader, query_out, wall, ui=(book is active)):
                hold = True
        return hold, turn
    n = len(books)
    accepted = None
    hold = False
    for step in range(n):
        idx = (turn + step) % n
        took = books[idx].tick(client, trader, query_out, wall, ui=(accepted is None))
        if accepted is None and took:
            accepted = idx
            hold = True
    if accepted is not None:
        turn = (accepted + 1) % n
    return hold, turn


def self_check():
    start = 1000.0
    book = Book(start)
    day = {"order_id": "1", "instrument": "m2703", "side": BUY, "offset": OPEN, "hedge": "1",
           "status": "3", "original": 6, "traded": 0, "when": "14:00:00", "exchange": "DCE"}
    assert book.note_snapshot([day], 0.0, start - 10) == []
    assert book.pending["1"] == 0
    assert "1" not in book.history
    fresh = dict(day, order_id="2", when="21:00:05", original=6)
    assert book.note_snapshot([day, fresh], 10.0, start + 1) == []
    book.armed = True
    actions = book.note_clock(10.0, start + 1)
    assert actions == []
    actions = book.note_clock(11.0, start + 2)
    assert actions == []
    assert book.tracked["2"].get("dead") is not True
    filled = dict(fresh, status="0", traded=6)
    assert book.note_snapshot([day, filled], 12.0, start + 3) == []
    actions = book.note_clock(13.0, start + 4)
    assert len(actions) == 1 and actions[0]["op"] == "open" and actions[0]["qty"] == 6
    book.mark_sent("r1", actions[0])
    book.on_report("r1", 6, "0", "")
    assert book.net[net_key("m2703", BUY, "1")] == 6

    other = dict(fresh, order_id="3", side=SELL, original=2)
    book2 = Book(start)
    book2.saw_before = True
    book2.armed = True
    assert book2.note_snapshot([fresh, other], 0.0, start + 1) == []
    assert book2.note_clock(1.0, start + 2) == []
    assert book2.tracked["2"].get("dead") is not True
    assert book2.tracked["3"].get("dead") is not True
    assert book2.note_snapshot([dict(fresh, status="0", traded=6), other], 2.0, start + 3) == []
    fired = book2.note_clock(3.0, start + 4)
    assert len(fired) == 1 and fired[0]["side"] == "buy" and fired[0]["qty"] == 6

    cancelled = Book(start)
    cancelled.saw_before = True
    cancelled.armed = True
    cancelled.note_snapshot([dict(fresh, order_id="9", status="3")], 0.0, start + 1)
    gone = cancelled.note_snapshot([dict(fresh, order_id="9", status="5", traded=0, original=6)], 0.2, start + 1)
    assert gone == []
    assert cancelled.tracked["9"]["dead"] is True

    close_book = Book(start)
    close_book.saw_before = True
    close_book.armed = True
    close_book.net[net_key("m2703", BUY, "1")] = 6
    closing = dict(fresh, order_id="8", side=SELL, offset="1", original=4, status="3", traded=0)
    assert close_book.note_snapshot([closing], 5.0, start + 5) == []
    assert close_book.note_clock(6.0, start + 6) == []
    assert close_book.tracked["8"].get("dead") is not True
    filled_close = dict(closing, status="0", traded=4)
    assert close_book.note_snapshot([filled_close], 6.0, start + 6) == []
    sent = close_book.note_clock(7.0, start + 7)
    assert len(sent) == 1 and sent[0]["op"] == "close" and sent[0]["qty"] == 4 and sent[0]["side"] == "sell"
    cap = Book(start)
    cap.saw_before = True
    cap.armed = True
    cap.net[net_key("m2703", BUY, "1")] = 6
    too_big = dict(closing, order_id="7", original=10, status="0", traded=10)
    assert cap.note_snapshot([too_big], 5.0, start + 5) == []
    capped = cap.note_clock(6.0, start + 6)
    assert len(capped) == 1 and capped[0]["qty"] == 6

    old_close = Book(start)
    old_close.saw_before = True
    old_close.armed = True
    ignored = old_close.note_snapshot([dict(closing, order_id="6")], 1.0, start + 1)
    assert ignored == []
    assert old_close.tracked["6"]["dead"] is True

    grown = Book(start)
    grown.saw_before = True
    grown.armed = True
    pending = dict(fresh, order_id="4", original=10, status="3", traded=0)
    grown.note_snapshot([pending], 0.0, start + 1)
    assert grown.note_clock(1.0, start + 2) == []
    assert grown.tracked["4"].get("dead") is not True
    assert grown.note_snapshot([dict(pending, original=15)], 1.2, start + 2.2) == []
    assert grown.note_clock(2.2, start + 3.2) == []
    assert grown.note_snapshot([dict(pending, status="1", traded=4)], 3.0, start + 4) == []
    assert grown.note_clock(3.5, start + 4.5) == []
    first = grown.note_clock(4.0, start + 5)
    assert first and first[0]["qty"] == 4
    grown.mark_sent("g", first[0])
    grown.on_report("g", 4, "0", "")
    grown.note_snapshot([dict(pending, status="0", original=15, traded=10)], 5.0, start + 6)
    assert grown.note_clock(5.5, start + 6.5) == []
    more = grown.note_clock(6.0, start + 7)
    assert more and more[0]["qty"] == 6

    cut = Book(start)
    cut.saw_before = True
    cut.armed = True
    cut.note_snapshot([dict(fresh, order_id="5", original=6, status="0", traded=6)], 0.0, start + 1)
    opened = cut.note_clock(1.0, start + 2)
    cut.mark_sent("c", opened[0])
    cut.on_report("c", 6, "0", "")
    reduced = cut.note_snapshot([dict(fresh, order_id="5", original=6, status="5", traded=2)], 3.0, start + 4)
    assert reduced and reduced[0]["op"] == "close" and reduced[0]["qty"] == 4
    assert reduced[0]["offset"] == "1" and reduced[0]["side"] == "sell"

    late = Book(start)
    filled_old = dict(fresh, order_id="2", status="0", traded=6)
    resting = dict(fresh, order_id="p", status="3", traded=0, original=4)
    assert late.note_snapshot([filled_old, resting], 0.0, start + 5) == []
    assert late.late and "2" in late.history and late.pending.get("p") == 0

    watched = Book(start)
    resting = dict(day, order_id="w", original=4, traded=0, status="3")
    assert watched.note_snapshot([resting], 0.0, start - 5) == []
    assert watched.note_snapshot([resting], 1.0, start + 1) == []
    assert watched.note_clock(5.0, start + 5) == []
    partial = dict(resting, status="1", traded=2)
    assert watched.note_snapshot([partial], 6.0, start + 6) == []
    followed = watched.note_clock(7.0, start + 7)
    assert len(followed) == 1 and followed[0]["op"] == "open" and followed[0]["qty"] == 2
    watched.mark_sent("w", followed[0])
    watched.on_report("w", 2, "0", "")
    done = dict(resting, status="0", traded=4)
    assert watched.note_snapshot([done], 8.0, start + 8) == []
    rest = watched.note_clock(9.0, start + 9)
    assert len(rest) == 1 and rest[0]["qty"] == 2
    dropped = Book(start)
    assert dropped.note_snapshot([resting], 0.0, start - 5) == []
    assert dropped.note_snapshot([dict(resting, status="5", traded=0)], 1.0, start + 1) == []
    assert dropped.tracked["w"]["dead"] is True

    sample = (
        "[2026-12-11 15:12:13 777 1144] <App> [0x00000d48]<Rsp> QryOrder "
        "[rx388][m2703][orderSysID:536873789][Status: 0][offset: 0][direc: 0]"
        "[price: 3150.00][total: 0][origa: 6][traded: 6][09:00:01][09:00:01][hf:1]"
    )
    parsed = row_from_match(_QRY_ROW.search(sample), {"m2703": "DCE"})
    assert parsed["order_id"] == "536873789" and parsed["original"] == 6 and parsed["exchange"] == "DCE"

    friday_night = time.struct_time((2026, 12, 11, 21, 30, 0, 4, 345, 0))
    friday_day = time.struct_time((2026, 12, 11, 15, 30, 0, 4, 345, 0))
    after_midnight = time.struct_time((2026, 12, 12, 0, 30, 0, 5, 346, 0))
    sunday_night = time.struct_time((2026, 12, 13, 21, 30, 0, 6, 347, 0))
    monday_night = time.struct_time((2026, 12, 14, 21, 30, 0, 0, 348, 0))
    assert tradable("m2703", "DCE", friday_night)
    assert tradable("cu2701", "SHFE", friday_night)
    assert tradable("sc2701", "INE", friday_night)
    assert tradable("cu2701", "SHFE", after_midnight)
    assert not tradable("m2703", "DCE", after_midnight)
    assert not tradable("m2703", "DCE", friday_day)
    assert not tradable("cu2701", "SHFE", sunday_night)
    assert tradable("cu2701", "SHFE", monday_night)
    assert not tradable("IF2701", "CFFEX", monday_night)
    assert tradable("IF2701", "CFFEX", time.struct_time((2026, 12, 14, 9, 30, 0, 0, 348, 0)))
    book = Book(start, None)
    book.note_snapshot([resting], 0.0, start - 5)
    assert "w" in book.pending

    empty = OrderTail("rx391", {})
    empty._line("[2026-12-14 09:44:01 930 1928] <App> [0x0000014b]<Req> ReqQryOrder [rx391][]")
    empty._line(
        "[2026-12-14 09:44:02 072 1a60] [0x0000014b]<Error> OnRspQryOrder, [-1][\u6ca1\u6709\u62a5\u5355\u8bb0\u5f55]"
    )
    empty._line("[2026-12-14 09:44:02 072 1a60] <App> [0x0000014b]<Rsp> QryOrder finished")
    assert empty.batches_seen == 1 and empty.ready == [[]]
    blank = Book(start)
    assert blank.note_snapshot([], 1.0, start + 5) == []
    assert blank.armed and blank.late
    opened = blank.note_snapshot([dict(fresh, order_id="n", original=1, status="3")], 2.0, start + 6)
    assert opened == []
    assert blank.note_clock(3.0, start + 7) == []
    assert blank.tracked["n"].get("dead") is not True
    assert blank.note_snapshot([dict(fresh, order_id="n", original=1, status="0", traded=1)], 4.0, start + 8) == []
    followed_new = blank.note_clock(5.0, start + 9)
    assert len(followed_new) == 1 and followed_new[0]["qty"] == 1

    meal = Book(start)
    meal.saw_before = True
    meal.armed = True
    bids = [
        dict(fresh, order_id="599", original=4, status="3", traded=0),
        dict(fresh, order_id="611", original=4, status="3", traded=0),
        dict(fresh, order_id="625", original=5, status="3", traded=0),
    ]
    assert meal.note_snapshot(bids, 0.0, start + 1) == []
    assert meal.note_clock(30.0, start + 31) == []
    filled_bid = dict(bids[0], status="0", traded=4)
    assert meal.note_snapshot([filled_bid, bids[1], bids[2]], 40.0, start + 41) == []
    copied = meal.note_clock(41.0, start + 42)
    assert len(copied) == 1 and copied[0]["qty"] == 4 and copied[0]["source"] == "599"
    assert meal.tracked["611"].get("dead") is not True
    assert meal.tracked["625"].get("dead") is not True

    class _Stub:
        def __init__(self):
            self.phase = "idle"
            self.calls = []

        def tick(self, client, trader, query_out, wall, ui=True):
            self.calls.append(ui)
            if ui and not query_out:
                self.phase = "wait-book"
                return True
            return False

    first, second = _Stub(), _Stub()
    hold, turn = tick_books([first, second], 0, None, None, False, 0)
    assert hold and turn == 1 and first.calls == [True] and second.calls == [False]
    first.phase = "idle"
    hold, turn = tick_books([first, second], turn, None, None, False, 0)
    assert hold and turn == 0 and second.calls[-1] is True and first.calls[-1] is False
    second.phase = "wait-book"
    first.calls.clear()
    second.calls.clear()
    hold, turn = tick_books([first, second], turn, None, None, False, 0)
    assert hold and turn == 0 and first.calls == [False] and second.calls == [True]
    first.phase = "idle"
    second.phase = "idle"
    hold, turn = tick_books([first, second], 0, None, None, True, 0)
    assert hold is False and turn == 0 and first.calls[-1] is True and second.calls[-1] is True

    spread_line = (
        "[2026-12-14 22:24:52 192 0850] <App> [0x00005ed7]<Rsp> QryOrder "
        "[rx388][SP m2705&m2709][orderSysID:536873301][Status: 0][offset: 0][direc: 0]"
        "[price: -112.00][total: 0][origa: 50][traded: 50][21:47:24][22:24:50][hf:1]"
    )
    spread_row = row_from_match(_QRY_ROW.search(spread_line), {"m2705": "DCE", "m2709": "DCE"})
    assert spread_row["instrument"] == "SP m2705&m2709"
    assert spread_row["price"] == -112.0
    assert spread_row["traded"] == 50 and spread_row["original"] == 50
    assert spread_row["exchange"] == "DCE"
    assert spread_row["order_id"] == "536873301"
    assert product_of("SP m2705&m2709") == "m"
    assert product_of("SP ag2606&ag2608") == "ag"
    assert product_of("m2703") == "m"
    assert is_combo("SP m2705&m2709") and not is_combo("m2703")

    done_spread = {
        "order_id": "301", "instrument": "SP m2705&m2709", "side": BUY, "offset": OPEN,
        "hedge": "1", "status": "0", "original": 50, "traded": 50, "price": -112.0,
        "when": "22:24:50", "exchange": "DCE",
    }
    resting_spread = dict(done_spread, order_id="302", status="3", traded=0, original=50, price=-130.0)
    baseline = Book(start)
    baseline.saw_before = True
    baseline.armed = True
    assert baseline.combo_baseline is True
    assert baseline.note_snapshot([done_spread, resting_spread], 0.0, start + 1) == []
    assert "301" in baseline.history
    assert baseline.pending.get("302") == 0
    assert baseline.combo_baseline is False
    followed_spread = baseline.note_snapshot([dict(resting_spread, status="0", traded=50)], 2.0, start + 3)
    assert len(followed_spread) == 1
    assert followed_spread[0]["instrument"] == "SP m2705&m2709"
    assert followed_spread[0]["qty"] == 50 and followed_spread[0]["price"] == -130.0
    fresh_spread = dict(done_spread, order_id="303", price=-112.0)
    fresh_copy = baseline.note_snapshot([dict(resting_spread, status="0", traded=50), fresh_spread], 2.0, start + 3)
    assert len(fresh_copy) == 1 and fresh_copy[0]["source"] == "303" and fresh_copy[0]["qty"] == 50

    off = Book(start)
    off.saw_before = True
    off.armed = True
    off.combo_baseline = False
    off.copy_settings = {"sp_on": False, "sp_delay_on": False, "sp_delay_set": 1}
    skipped = dict(done_spread, order_id="401")
    assert off.note_snapshot([skipped], 0.0, start + 1) == []
    assert off.tracked["401"]["dead"] is True
    assert off.note_clock(5.0, start + 6) == []

    rest = Book(start)
    rest.saw_before = True
    rest.armed = True
    rest.combo_baseline = False
    rest.copy_settings = {"sp_on": False}
    resting_off = dict(done_spread, order_id="402", status="3", traded=0, original=10, price=-10.0)
    assert rest.note_snapshot([resting_off], 0.0, start + 1) == []
    assert "402" not in rest.tracked
    rest.copy_settings = {"sp_on": True, "sp_delay_on": False, "sp_delay_set": 1}
    followed_later = rest.note_snapshot([dict(resting_off, status="0", traded=10)], 1.0, start + 2)
    assert len(followed_later) == 1 and followed_later[0]["qty"] == 10

    plain = Book(start)
    plain.saw_before = True
    plain.armed = True
    plain.copy_settings = {"sp_on": False}
    assert plain.note_snapshot([dict(fresh, order_id="403", status="0", traded=6)], 0.0, start + 1) == []
    copied_plain = plain.note_clock(1.0, start + 2)
    assert len(copied_plain) == 1 and copied_plain[0]["instrument"] == "m2703"

    slow = Book(start)
    slow.saw_before = True
    slow.armed = True
    slow.combo_baseline = False
    slow.copy_settings = {"sp_on": True, "sp_delay_on": True, "sp_delay_set": 2}
    waited = dict(done_spread, order_id="404")
    assert slow.note_snapshot([waited], 0.0, start + 1) == []
    assert slow.note_clock(1.9, start + 2) == []
    fired_slow = slow.note_clock(2.0, start + 3)
    assert len(fired_slow) == 1 and fired_slow[0]["qty"] == 50

    spd_line = (
        "[2026-12-15 21:09:11 000 0850] <App> [0x00000001]<Rsp> QryOrder "
        "[rx388][SPD FG704&FG705][orderSysID:536870991][Status: 0][offset: 1][direc: 1]"
        "[price: 10.00][total: 0][origa: 20][traded: 20][20:59:59][21:09:11][hf:1]"
    )
    spd_row = row_from_match(_QRY_ROW.search(spd_line), {"FG704": "CZCE", "FG705": "CZCE"})
    assert spd_row["instrument"] == "SPD FG704&FG705"
    assert spd_row["price"] == 10.0 and spd_row["traded"] == 20
    assert spd_row["side"] == SELL and spd_row["offset"] == "1"
    assert spd_row["exchange"] == "CZCE"
    assert combo_legs("SPD FG704&FG705") == ["FG704", "FG705"]
    assert product_of("SPD TA701&TA702") == "ta"
    neg = (
        "[2026-12-15 21:49:59 000 0850] <App> [0x00000003]<Rsp> QryOrder "
        "[rx388][SPD FG705&FG706][orderSysID:536870987][Status: 0][offset: 1][direc: 0]"
        "[price: -35.00][total: 0][origa: 20][traded: 20][20:59:59][21:49:59][hf:1]"
    )
    neg_row = row_from_match(_QRY_ROW.search(neg), {"SPD FG705&FG706": "CZCE"})
    assert neg_row["price"] == -35.0 and neg_row["exchange"] == "CZCE" and neg_row["side"] == BUY

    czce = Book(start)
    czce.saw_before = True
    czce.armed = True
    czce.combo_baseline = False
    spd_open = {
        "order_id": "991", "instrument": "SPD FG704&FG705", "side": BUY, "offset": OPEN,
        "hedge": "1", "status": "0", "original": 20, "traded": 20, "price": 10.0,
        "when": "21:09:11", "exchange": "CZCE",
    }
    opened_spd = czce.note_snapshot([spd_open], 1.0, start + 1)
    assert len(opened_spd) == 1 and opened_spd[0]["op"] == "open"
    assert opened_spd[0]["qty"] == 20 and opened_spd[0]["price"] == 10.0
    assert opened_spd[0]["exchange"] == "CZCE"
    czce.mark_sent("spd-open", opened_spd[0])
    czce.on_report("spd-open", 20, "0", "")
    spd_close = dict(spd_open, order_id="993", side=SELL, offset="1", price=11.0)
    closed_spd = czce.note_snapshot([spd_open, spd_close], 1.0, start + 1)
    assert len(closed_spd) == 1 and closed_spd[0]["op"] == "close"
    assert closed_spd[0]["side"] == "sell" and closed_spd[0]["qty"] == 20
    assert closed_spd[0]["price"] == 11.0 and closed_spd[0]["offset"] == "1"

    spc_line = (
        "[2026-12-15 21:02:42 000 0850] <App> [0x00000011]<Rsp> QryOrder "
        "[rx388][SPC c2701&cs2701][orderSysID:536871586][Status: 0][offset: 0][direc: 1]"
        "[price: -248.00][total: 0][origa: 50][traded: 50][21:02:42][21:02:42][hf:1]"
    )
    spc_row = row_from_match(_QRY_ROW.search(spc_line), {"c2701": "DCE", "cs2701": "DCE"})
    assert spc_row["instrument"] == "SPC c2701&cs2701"
    assert spc_row["price"] == -248.0 and spc_row["side"] == SELL and spc_row["offset"] == OPEN
    assert spc_row["exchange"] == "DCE" and spc_row["traded"] == 50
    assert combo_legs("SPC c2701&cs2701") == ["c2701", "cs2701"]
    assert product_of("SPC c2701&cs2701") == "c"

    dce = Book(start)
    dce.saw_before = True
    dce.armed = True
    dce.combo_baseline = False
    spc_open = {
        "order_id": "1586", "instrument": "SPC c2701&cs2701", "side": SELL, "offset": OPEN,
        "hedge": "1", "status": "0", "original": 50, "traded": 50, "price": -248.0,
        "when": "21:02:42", "exchange": "DCE",
    }
    opened_spc = dce.note_snapshot([spc_open], 1.0, start + 1)
    assert len(opened_spc) == 1 and opened_spc[0]["op"] == "open" and opened_spc[0]["side"] == "sell"
    assert opened_spc[0]["qty"] == 50 and opened_spc[0]["price"] == -248.0
    assert opened_spc[0]["exchange"] == "DCE" and opened_spc[0]["offset"] == "0"
    dce.mark_sent("spc-open", opened_spc[0])
    dce.on_report("spc-open", 50, "0", "")
    spc_close = dict(spc_open, order_id="1587", side=BUY, offset="1", price=-240.0, status="0", traded=50)
    closed_spc = dce.note_snapshot([spc_open, spc_close], 1.0, start + 1)
    assert len(closed_spc) == 1 and closed_spc[0]["op"] == "close" and closed_spc[0]["side"] == "buy"
    assert closed_spc[0]["qty"] == 50 and closed_spc[0]["price"] == -240.0 and closed_spc[0]["offset"] == "1"
    resting_spc = dict(spc_open, order_id="1580", status="3", traded=0, price=-255.0)
    assert dce.note_snapshot([spc_open, spc_close, resting_spc], 1.0, start + 1) == []

    for name in ("SP m2705&m2709", "SPC c2701&cs2701", "SPD FG704&FG705", "IPS CF701&CY701"):
        assert is_combo(name)
    ips_line = (
        "[2026-12-15 21:10:01 000 0850] <App> [0x00000031]<Rsp> QryOrder "
        "[rx388][IPS CF701&CY701][orderSysID:536880001][Status: 0][offset: 0][direc: 0]"
        "[price: -500.00][total: 0][origa: 10][traded: 10][21:10:00][21:10:01][hf:1]"
    )
    ips_row = row_from_match(_QRY_ROW.search(ips_line), {"IPS CF701&CY701": "CZCE"})
    assert ips_row["instrument"] == "IPS CF701&CY701"
    assert ips_row["price"] == -500.0 and ips_row["side"] == BUY and ips_row["exchange"] == "CZCE"
    assert combo_legs("IPS CF701&CY701") == ["CF701", "CY701"]
    assert combo_legs("IPS FG701&SA701") == ["FG701", "SA701"]
    assert combo_legs("IPS SF701&SM701") == ["SF701", "SM701"]
    assert product_of("IPS CF701&CY701") == "cf"
    night = time.struct_time((2026, 12, 11, 21, 30, 0, 4, 345, 0))
    late = time.struct_time((2026, 12, 12, 0, 30, 0, 5, 346, 0))
    assert tradable("IPS CF701&CY701", "CZCE", night)
    assert not tradable("IPS CF701&CY701", "CZCE", late)

    ips = Book(start)
    ips.saw_before = True
    ips.armed = True
    ips.combo_baseline = False
    ips_open = {
        "order_id": "8001", "instrument": "IPS CF701&CY701", "side": BUY, "offset": OPEN,
        "hedge": "1", "status": "0", "original": 10, "traded": 10, "price": -500.0,
        "when": "21:10:01", "exchange": "CZCE",
    }
    opened_ips = ips.note_snapshot([ips_open], 1.0, start + 1)
    assert len(opened_ips) == 1 and opened_ips[0]["op"] == "open" and opened_ips[0]["side"] == "buy"
    assert opened_ips[0]["qty"] == 10 and opened_ips[0]["price"] == -500.0 and opened_ips[0]["exchange"] == "CZCE"
    ips.mark_sent("ips-open", opened_ips[0])
    ips.on_report("ips-open", 10, "0", "")
    ips_close = dict(ips_open, order_id="8002", side=SELL, offset="1", price=-480.0)
    closed_ips = ips.note_snapshot([ips_open, ips_close], 1.0, start + 1)
    assert len(closed_ips) == 1 and closed_ips[0]["op"] == "close" and closed_ips[0]["side"] == "sell"
    assert closed_ips[0]["qty"] == 10 and closed_ips[0]["price"] == -480.0 and closed_ips[0]["offset"] == "1"

    spread_net = {net_key(FOLLOWED_SPREAD, BUY, "1"): 50}
    assert cover_key(spread_net, FOLLOWED_SPREAD, BUY, "1") == net_key(FOLLOWED_SPREAD, BUY, "1")
    assert cover_key(spread_net, "m2705", BUY, "1") == net_key(FOLLOWED_SPREAD, BUY, "1")
    assert cover_key(spread_net, "m2709", SELL, "1") == net_key(FOLLOWED_SPREAD, BUY, "1")
    assert cover_key(spread_net, "m2705", SELL, "1") == net_key("m2705", SELL, "1")
    close_spread = Book(start)
    close_spread.saw_before = True
    close_spread.armed = True
    close_spread.combo_baseline = False
    close_spread.net[net_key(FOLLOWED_SPREAD, BUY, "1")] = 50
    spread_exit = {
        "order_id": "501", "instrument": FOLLOWED_SPREAD, "side": SELL, "offset": "1",
        "hedge": "1", "status": "0", "original": 50, "traded": 50, "price": -120.0,
        "when": "22:00:00", "exchange": "DCE",
    }
    copied_exit = close_spread.note_snapshot([spread_exit], 1.0, start + 1)
    if not copied_exit:
        copied_exit = close_spread.note_clock(1.0, start + 1)
    assert len(copied_exit) == 1 and copied_exit[0]["op"] == "close" and copied_exit[0]["side"] == "sell"
    assert copied_exit[0]["qty"] == 50 and copied_exit[0]["instrument"] == FOLLOWED_SPREAD
    leg_exit = Book(start)
    leg_exit.saw_before = True
    leg_exit.armed = True
    leg_exit.net[net_key(FOLLOWED_SPREAD, BUY, "1")] = 50
    close_leg = {
        "order_id": "502", "instrument": "m2705", "side": SELL, "offset": "1",
        "hedge": "1", "status": "0", "original": 50, "traded": 50, "price": 2970.0,
        "when": "22:00:00", "exchange": "DCE",
    }
    assert leg_exit.note_snapshot([close_leg], 1.0, start + 1) == []
    copied_leg = leg_exit.note_clock(2.0, start + 2)
    assert len(copied_leg) == 1 and copied_leg[0]["instrument"] == "m2705" and copied_leg[0]["qty"] == 50
    assert copied_leg[0]["key"] == net_key(FOLLOWED_SPREAD, BUY, "1")
    return True


if __name__ == "__main__":
    ok = self_check()
    print("follow book self-check %s" % ("ok" if ok else "failed"))
