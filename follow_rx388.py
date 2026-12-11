# -*- coding: utf-8 -*-
"""rx222 copies rx388 from the night of 2026-12-11, inside the rx000 follower.

The rx000 copier keeps its own rules. This book only sends for rx388, and only
through the follower's existing rx222 login. Orders already filled before 21:00 are history. A resting open from before
21:00 is copied only for the lots that trade after that. A new open is sent
1 second after it is first seen, as a market order. A close of lots this book opened is sent immediately, also as a
market order. A close that only reduces history is ignored. There is no tick
offset and no hedge or spread pairing.
"""
import json
import os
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

BUY = "0"
SELL = "1"
OPEN = "0"
WORKING = ("1", "3")
RESTING = ("0", "1", "3")
TERMINAL = ("0", "2", "4", "5", "rejected")
CTP_DONE = ("0", "2", "4", "5", "rejected")

_QRY_REQ = __import__("re").compile(
    r"\[(0x[0-9A-Fa-f]+)\]<Req> ReqQryOrder \[([A-Za-z0-9]+)\]"
)
_QRY_ROW = __import__("re").compile(
    r"\[(0x[0-9A-Fa-f]+)\]<Rsp> QryOrder \[([A-Za-z0-9]+)\]\[([A-Za-z0-9]+)\]"
    r"\[orderSysID:(-?\d+)\]\[Status:\s*([0-9a-d])\]\[offset:\s*(\d)\]\[direc:\s*([01])\]"
    r"\[price:\s*([0-9.]+)\]\[total:\s*(\d+)\]\[origa:\s*(\d+)\]\[traded:\s*(\d+)\]"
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
NO_FRIDAY_NIGHT = {"SHFE", "INE"}


def log(msg):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = "%s %s" % (stamp, msg)
    try:
        folder = os.path.dirname(LOG_PATH)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def product_of(instrument):
    letters = []
    for char in str(instrument or ""):
        if char.isalpha():
            letters.append(char.lower())
        else:
            break
    return "".join(letters)


def tradable(instrument, exchange, when=None):
    """True while this contract's exchange is in a session.

    Friday night is open for DCE, CZCE and GFEX. SHFE and INE are shut on
    Friday night. CFFEX has no night session.
    """
    when = when or time.localtime()
    weekday = when.tm_wday
    minutes = when.tm_hour * 60 + when.tm_min
    if weekday == 5:
        return False
    if weekday == 6 and minutes < 21 * 60:
        return False
    day = (
        (9 * 60 <= minutes < 10 * 60 + 15)
        or (10 * 60 + 30 <= minutes < 11 * 60 + 30)
        or (13 * 60 + 30 <= minutes < 15 * 60)
    )
    if weekday != 6 and day:
        return True
    if exchange in ("CFFEX",):
        return False
    product = product_of(instrument)
    friday_night = weekday == 4 and minutes >= 15 * 60
    if friday_night and exchange in NO_FRIDAY_NIGHT:
        return False
    if product in NIGHT_TO_0230:
        if friday_night:
            return False
        return minutes >= 21 * 60 or minutes < 2 * 60 + 30
    if product in NIGHT_TO_0100:
        if friday_night:
            return False
        return minutes >= 21 * 60 or minutes < 60
    if minutes >= 21 * 60 and minutes < 23 * 60:
        return exchange not in NO_FRIDAY_NIGHT or not friday_night
    return False


def target_lots(status, original, traded):
    if status in RESTING:
        return max(0, int(original))
    return max(0, int(traded))


def opposite(side):
    return SELL if side == BUY else BUY


def net_key(instrument, side, hedge):
    return "%s|%s|%s" % (instrument, side, hedge)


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
        "exchange": exchanges.get(instrument, "") if exchanges else "",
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
        "exchange": (exchanges or {}).get(instrument, ""),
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
            self.batches.pop(err.group(1), None)
            self.batch_account.pop(err.group(1), None)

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
    """Which rx388 orders to copy, and how many lots rx222 already copied."""

    def __init__(self, start=START_WALL, path=None):
        self.start = float(start)
        self.path = path
        self.history = set()
        self.pending = {}
        self.tracked = {}
        self.net = {}
        self.inflight = {}
        self.armed = False
        self.saw_before = False
        self.late = False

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
            if not self.saw_before:
                self.late = True
                self._remember_old(by_id)
                self.save()
                return []
            self.save()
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
            if held and net_key(row.get("instrument"), opposite(row.get("side")), row.get("hedge")) == key:
                total += int(row.get("close_reserved") or 0)
        return total

    def _plan(self, oid, order, mono, wall):
        if oid in self.history:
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

    def _plan_open(self, row, mono, wall):
        if row.get("fill_only"):
            target = max(0, int(row["traded"]) - int(row.get("fill_base") or 0))
        else:
            target = target_lots(row["status"], row["original"], row["traded"])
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
        inflight = self._held(row)
        if target == 0 and int(row["open_filled"]) == 0 and inflight == 0 and int(row["open_reserved"]) == 0:
            if row.get("fill_only"):
                if row["status"] not in WORKING:
                    row["dead"] = True
                return []
            if row["status"] in TERMINAL or mono - float(row["first_mono"]) >= OPEN_WAIT:
                row["dead"] = True
            return []
        sendable = target if mono - float(row["grow_mono"]) >= OPEN_WAIT else min(target, int(row["open_filled"]) + inflight + int(row["open_reserved"]))
        have = int(row["open_filled"]) + inflight + int(row["open_reserved"])
        unresolved = max(0, int(row["open_sent"]) - int(row["open_filled"]) - inflight - int(row["open_reserved"]))
        have += unresolved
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
                if net_key(row.get("instrument"), held, row.get("hedge")) == key:
                    total += int(row.get("close_reserved") or 0)
        return total

    def _plan_close(self, row, mono, wall):
        target = target_lots(row["status"], row["original"], row["traded"])
        held = opposite(row["side"])
        key = net_key(row["instrument"], held, row["hedge"])
        room = int(self.net.get(key) or 0) - self._close_load(key)
        opening = self._opening(key)
        if room <= 0 and opening <= 0 and int(row["close_filled"]) == 0 and int(row["close_reserved"]) == 0:
            if not self._opening(key):
                row["dead"] = True
            return []
        already = int(row["close_filled"]) + int(row["close_reserved"]) + self._close_inflight(row["id"])
        take = min(target, max(room, 0)) - already
        if take <= 0:
            return []
        action = self._reserve_close(row, take, "close")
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
            "offset": ctp_offset(OPEN if op == "open" else row["offset"], row.get("exchange") or ""),
            "bucket": bucket,
            "key": net_key(row["instrument"], held if op == "close" else side, row["hedge"]),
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
    """Same order-struct scan as the rx000 copier, aimed at rx388."""

    def __init__(self, pid):
        self.pid = pid
        self.handle = None
        self.known = {}
        self.hot = set()
        self.mention = set()
        self.needle = SOURCE.encode("ascii")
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
                if order is None or order.get("account") != SOURCE or not order.get("listed"):
                    continue
                mapped = row_from_memory(order, exchanges)
                if mapped and mapped["order_id"] not in ("", "-1", "0"):
                    found.append(mapped)
                    self.hot.add(base)
        self.known = current
        return found


class Strategy:
    def __init__(self, exchanges):
        self.exchanges = exchanges or {}
        self.book = Book(START_WALL, STATE_PATH)
        self.tail = OrderTail(SOURCE, self.exchanges)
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
            log("rx388 self-check failed, strategy will not send")
            return
        loaded = self.book.load(time.monotonic(), time.time())
        try:
            self.tail.prime()
        except OSError:
            pass
        log(
            "rx388 book loaded=%s history=%s armed=%s start=%s"
            % (loaded, len(self.book.history), self.book.armed, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(START_WALL)))
        )

    def tick(self, client, trader, query_out, wall):
        if self.disabled:
            return False
        mono = time.monotonic()
        try:
            self._consume(trader, mono, wall)
            self._pull(trader, mono)
            return self._ui(client, query_out, wall, mono)
        finally:
            if self.phase == "idle":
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

    def _allow(self, action, wall):
        if wall < START_WALL or not self.book.armed:
            return False
        if action.get("instrument") == "pb2701":
            self._once(action["source"], "pb", "skip pb2701, the night close owns that rx222 position")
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
        return True

    def _once(self, source, kind, msg):
        mark = "%s:%s" % (source, kind)
        if mark in self.skips:
            return
        self.skips.add(mark)
        log(msg)

    def _send(self, trader, action):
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
        log(
            "rx388 %s %s %s %s vol=%s ref=%s ret=%s source=%s"
            % (action["op"], action["instrument"], action["side"], action["bucket"], action["qty"], ref, ret, action["source"])
        )
        if ret != 0:
            self.book.on_report(ref, 0, "rejected", "ret=%s" % ret)

    def _pull(self, trader, mono):
        for ref, item in list(self.book.inflight.items()):
            live = trader.snapshot(ref)
            if live is None:
                continue
            status = live.get("status") or ""
            if status == "sending" and mono - float(item.get("at") or mono) > 3:
                continue
            self.book.on_report(ref, live.get("traded") or 0, status, live.get("message") or "")
            if status in ("1", "3") and mono - float(item.get("at") or mono) > 2:
                trader.cancel(ref, item["instrument"], item["exchange"])

    def _ui(self, client, query_out, wall, mono):
        if wall >= self.next_beat:
            nets = ",".join("%s=%s" % (key, qty) for key, qty in sorted(self.book.net.items()) if qty) or "flat"
            log(
                "rx388 alive phase=%s batches=%s history=%s pending=%s tracked=%s net=%s edit=%s"
                % (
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
            client.set_account(SOURCE, query=self.use_query)
            self.batch_mark = self.tail.batches_seen
            if self.use_query:
                self.phase = "wait-acc"
            else:
                client.click_orders()
                self.phase = "wait-book"
            self.phase_at = wall
            return True
        if self.phase == "wait-acc":
            if self.tail.saw_account(SOURCE) or wall - self.phase_at >= ACC_WAIT:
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
                    log("rx388 order query did not switch, using account query click")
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
        log("rx388 query aborted, account restored")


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
    assert len(actions) == 1 and actions[0]["op"] == "open" and actions[0]["qty"] == 6
    book.mark_sent("r1", actions[0])
    book.on_report("r1", 6, "0", "")
    assert book.net[net_key("m2703", BUY, "1")] == 6

    other = dict(fresh, order_id="3", side=SELL, original=2)
    book2 = Book(start)
    book2.saw_before = True
    book2.armed = True
    assert book2.note_snapshot([fresh, other], 0.0, start + 1) == []
    fired = book2.note_clock(1.0, start + 2)
    assert sorted(item["side"] for item in fired) == ["buy", "sell"]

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
    closing = dict(fresh, order_id="8", side=SELL, offset="1", original=4, status="3")
    sent = close_book.note_snapshot([closing], 5.0, start + 5)
    assert len(sent) == 1 and sent[0]["op"] == "close" and sent[0]["qty"] == 4 and sent[0]["side"] == "sell"
    too_big = dict(closing, order_id="7", original=10)
    close_book.unreserve(sent[0])
    capped = close_book.note_snapshot([too_big], 5.0, start + 5)
    assert capped[0]["qty"] == 6

    old_close = Book(start)
    old_close.saw_before = True
    old_close.armed = True
    ignored = old_close.note_snapshot([dict(closing, order_id="6")], 1.0, start + 1)
    assert ignored == []
    assert old_close.tracked["6"]["dead"] is True

    grown = Book(start)
    grown.saw_before = True
    grown.armed = True
    grown.note_snapshot([dict(fresh, order_id="4", original=10, status="3")], 0.0, start + 1)
    first = grown.note_clock(1.0, start + 2)
    assert first[0]["qty"] == 10
    grown.mark_sent("g", first[0])
    grown.on_report("g", 10, "0", "")
    grown.note_snapshot([dict(fresh, order_id="4", original=15, status="3", traded=10)], 1.2, start + 2.2)
    assert grown.note_clock(1.5, start + 2.5) == []
    more = grown.note_clock(2.2, start + 3.2)
    assert more and more[0]["qty"] == 5

    cut = Book(start)
    cut.saw_before = True
    cut.armed = True
    cut.note_snapshot([dict(fresh, order_id="5", original=6, status="0", traded=6)], 0.0, start + 1)
    opened = cut.note_clock(1.0, start + 2)
    cut.mark_sent("c", opened[0])
    cut.on_report("c", 6, "0", "")
    reduced = cut.note_snapshot([dict(fresh, order_id="5", original=6, status="5", traded=2)], 3.0, start + 4)
    assert reduced and reduced[0]["op"] == "close" and reduced[0]["qty"] == 4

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
    monday_night = time.struct_time((2026, 12, 14, 21, 30, 0, 0, 348, 0))
    assert tradable("m2703", "DCE", friday_night)
    assert not tradable("cu2701", "SHFE", friday_night)
    assert not tradable("m2703", "DCE", friday_day)
    assert tradable("cu2701", "SHFE", monday_night)
    assert not tradable("IF2701", "CFFEX", monday_night)
    book = Book(start, None)
    book.note_snapshot([resting], 0.0, start - 5)
    assert "w" in book.pending
    return True


if __name__ == "__main__":
    ok = self_check()
    print("rx388 self-check %s" % ("ok" if ok else "failed"))
