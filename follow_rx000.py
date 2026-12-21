# -*- coding: utf-8 -*-
"""rx222 does not copy rx000. This process still runs so rx388, rx391, and rx313 can be copied.

Orders already in the book when this process arms are ignored. A later open,
price or volume change is copied. A close is copied only after rx222 has a
filled follow open on that contract and on the side the close reduces. The
single open is three ticks more passive than the tracked price: buys are
lower, sells are higher. A close does not use that offset. It sells the live
bid or buys the live ask, and it is moved if that price leaves the market.
Two opposite opens within fifteen seconds are a
pair, even on different contracts. A pair is not rested. It is sent only
when either leg's live price is three ticks better than that leg's rx000
order, and then both legs go at the live price at that moment. An opposite
open of the same size on one contract within three seconds is a hedge:
both legs are priced to trade immediately, and a one-leg fill is completed
at market or the filled leg is closed.
"""
import json
import math
import os
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

import ctypes

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")

import live_positions as lp
from mirror_lots import DEFAULT_TICKS, load_mirror, scale_lots
from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

ACCOUNT = "rx000"
ROOT = r"C:\mom_trading"
CLIENT_DIR = os.path.join(ROOT, "ronghang")
CLIENT_EXE = os.path.join(CLIENT_DIR, "RohonServerRiskControl.exe")
LOGIN_FILE = os.path.join(ROOT, "RH_risk_client_info.txt")
CONFIG_PATH = os.path.join(ROOT, "congfig_rx222.txt")
FLOW_DIR = os.path.join(ROOT, "flow_follow")
LOG_PATH = os.path.join(ROOT, "follow_rx000.log")
OPENED_PATH = os.path.join(ROOT, "follow_opened.json")
DB_PATH = os.path.join(CLIENT_DIR, "config.dat")
PAIR_WINDOW = 3
SPREAD_WINDOW = 15
MD_FRONT = "tcp://101.226.253.150:41213"

BUY = "\u4e70"
SELL = "\u5356"
OPEN = "\u5f00\u4ed3"
CLOSE = "\u5e73\u4ed3"
FORCE_CLOSE = "\u5f3a\u5e73"
CLOSE_TODAY = "\u5e73\u4eca"
CLOSE_YDAY = "\u5e73\u6628"
ST_FILLED = "\u5168\u90e8\u6210\u4ea4"
ST_PART = "\u90e8\u5206\u6210\u4ea4\u8fd8\u5728\u961f\u5217"
ST_PART_OUT = "\u90e8\u5206\u6210\u4ea4\u4e0d\u5728\u961f\u5217"
ST_QUEUE = "\u672a\u6210\u4ea4\u8fd8\u5728\u961f\u5217"
ST_OUT = "\u672a\u6210\u4ea4\u4e0d\u5728\u961f\u5217"
ST_CANCEL = "\u64a4\u5355"
TERMINAL = {ST_CANCEL, ST_OUT, ST_PART_OUT}
WORKING = {ST_QUEUE, ST_PART}

PANE_ACCOUNT = "\u64cd\u4f5c\u8d26\u6237"
PANE_TRADE = "\u6210\u4ea4\u660e\u7ec6"
PANE_ORDER = "\u6240\u6709\u62a5\u5355"
LABEL_QUERY = "\u67e5\u8be2"
LABEL_REFRESH = "\u5237\u65b0"
LABEL_DETAIL = "\u660e\u7ec6"
LABEL_TOTAL = "\u5408\u8ba1"
LABEL_FORCE = "\u5f3a\u64a4"
LABEL_PULL = "\u5168\u64a4"
LABEL_USER = "\u8d26\u53f7"

WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
WM_SETTEXT = 0x000C
WM_COMMAND = 0x0111
BM_CLICK = 0x00F5
EN_CHANGE = 0x0300
CB_GETCOUNT = 0x0146
CB_GETCURSEL = 0x0147
CB_SETCURSEL = 0x014E
BN_CLICKED = 0
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetDlgCtrlID.argtypes = [wintypes.HWND]
user32.GetDlgCtrlID.restype = ctypes.c_int
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def log(msg):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print("%s %s" % (stamp, msg), flush=True)


def source_key(order):
    oid = str(order.get("order_id") or "")
    if oid and oid not in ("-1", "0"):
        return "id:" + oid
    return "row:%s|%s|%s|%s|%s" % (
        order.get("instrument"),
        order.get("when"),
        order.get("side"),
        order.get("offset"),
        order.get("original"),
    )


def is_close(offset):
    return offset in (CLOSE, FORCE_CLOSE, CLOSE_TODAY, CLOSE_YDAY)


def load_opened():
    try:
        raw = open(OPENED_PATH, "rb").read()
        data = json.loads(raw.decode("utf-8-sig"))
    except (OSError, json.JSONDecodeError, TypeError, UnicodeDecodeError):
        return {}
    rows = data.get("positions") if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        return {}
    token_side = {"buy": BUY, "sell": SELL}
    opened = {}
    for instrument, sides in rows.items():
        if not instrument or not isinstance(sides, list):
            continue
        kept = set()
        for side in sides:
            if side in (BUY, SELL):
                kept.add(side)
            elif side in token_side:
                kept.add(token_side[side])
        if kept:
            opened[str(instrument)] = kept
    return opened


def save_opened(opened):
    token = {BUY: "buy", SELL: "sell"}
    payload = {
        "positions": {
            instrument: sorted(token[side] for side in sides)
            for instrument, sides in sorted(opened.items())
        }
    }
    temp = OPENED_PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    os.replace(temp, OPENED_PATH)


def close_covered(opened, instrument, side):
    held = opened.get(instrument) or set()
    if side == BUY:
        return SELL in held
    if side == SELL:
        return BUY in held
    return False


def wanted(order):
    status = order.get("status")
    if status in TERMINAL:
        return max(0, int(order.get("traded") or 0))
    return max(0, int(order.get("original") or 0))


def clock_seconds(text):
    parts = str(text or "").split(":")
    if len(parts) != 3:
        return None
    try:
        hour, minute, second = (int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60):
        return None
    return hour * 3600 + minute * 60 + second


def seconds_apart(left, right):
    if left is None or right is None:
        return None
    diff = abs(int(left) - int(right))
    if diff > 12 * 3600:
        diff = 86400 - diff
    return diff


def order_shape(order):
    try:
        price = round(float(order.get("price") or 0), 4)
    except (TypeError, ValueError):
        price = 0.0
    try:
        qty = int(order.get("original") or order.get("traded") or 0)
    except (TypeError, ValueError):
        qty = 0
    return (
        order.get("instrument") or "",
        order.get("side") or "",
        order.get("offset") or "",
        price,
        qty,
    )


def product_of(instrument):
    letters = []
    for char in str(instrument or ""):
        if char.isalpha():
            letters.append(char.lower())
        else:
            break
    return "".join(letters)


# Night session length by product. A normal Friday night is open.
# Monday's night is Friday 21:00, not Sunday. Sunday does not trade.
NIGHT_TO_0100 = {"cu", "al", "zn", "pb", "ni", "sn", "ss", "bc", "ao", "ad"}
NIGHT_TO_0230 = {"au", "ag"}


def in_session(instrument, when=None):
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


def preference_ticks() -> int:
    try:
        return int(load_mirror()["ticks"])
    except (TypeError, ValueError, KeyError):
        return DEFAULT_TICKS


def ticks_better(side, source, market, tick, preference=DEFAULT_TICKS):
    """True when the live price is `preference` ticks better than the rx000 order.

    A buy is better when the market is lower. A sell is better when it is higher.
    """
    try:
        source = float(source)
        market = float(market)
        tick = float(tick)
        preference = int(preference)
    except (TypeError, ValueError):
        return False
    if source <= 0 or market <= 0 or tick <= 0 or preference < 0:
        return False
    gap = preference * tick
    if side == BUY:
        return market <= source - gap + 1e-6
    if side == SELL:
        return market >= source + gap - 1e-6
    return False


def better_price(side, price, tick, preference=DEFAULT_TICKS):
    steps = int(math.floor(float(price) / float(tick) + 0.5))
    steps += -int(preference) if side == BUY else int(preference)
    if steps <= 0:
        return None
    value = steps * float(tick)
    if float(tick) >= 1:
        return float(int(round(value)))
    return round(value, 6)


def market_close_price(side, bid, ask, tick):
    """A close buys the ask or sells the bid. No passive offset."""
    try:
        bid = float(bid or 0)
        ask = float(ask or 0)
        tick = float(tick or 0)
    except (TypeError, ValueError):
        return None
    if tick <= 0:
        return None
    if side == BUY:
        raw = ask
    elif side == SELL:
        raw = bid
    else:
        return None
    if raw <= 0:
        return None
    steps = int(math.floor(raw / tick + 0.5))
    if steps <= 0:
        return None
    value = steps * tick
    if tick >= 1:
        return float(int(round(value)))
    return round(value, 6)


def close_still_crossing(side, limit, bid, ask):
    """True while a resting close can still trade against the current book."""
    try:
        limit = float(limit)
        bid = float(bid or 0)
        ask = float(ask or 0)
    except (TypeError, ValueError):
        return False
    if limit <= 0:
        return False
    if side == SELL:
        return bid > 0 and limit <= bid + 1e-6
    if side == BUY:
        return ask > 0 and limit >= ask - 1e-6
    return False


def order_side(side):
    """Buy or sell for an order sent to the exchange.

    This process names the sides 买 and 卖. The account-follow books pass
    0 and 1, and the market path passes buy and sell. Any of those must
    keep the same direction. An unknown side is rejected by the caller.
    """
    text = str(side or "").strip()
    if text in (BUY, "0", "buy", "Buy", "BUY"):
        return "buy"
    if text in (SELL, "1", "sell", "Sell", "SELL"):
        return "sell"
    return ""


def side_en(side):
    mapped = order_side(side)
    if mapped:
        return mapped
    return str(side)


def offset_en(offset):
    return {
        OPEN: "open",
        CLOSE: "close",
        FORCE_CLOSE: "force-close",
        CLOSE_TODAY: "close-today",
        CLOSE_YDAY: "close-yesterday",
    }.get(offset, str(offset))


def load_login(path):
    raw = open(path, "rb").read()
    text = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        text = raw.decode("utf-8", "replace")
    account = password = ""
    for line in text.splitlines():
        if ":" not in line and "\uff1a" not in line:
            continue
        key, value = line.split(":", 1) if ":" in line else line.split("\uff1a", 1)
        key = key.strip().lower()
        value = value.strip()
        if key in ("account", "user", "userid"):
            account = value
        elif key in ("pass", "password", "pwd"):
            password = value
    if not account or not password:
        raise SystemExit("login file is missing account or pass")
    return account, password


def load_contracts():
    ticks = {}
    exchanges = {}
    path = Path(DB_PATH)
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        for name, tick, exch in con.execute(
            "select InstrumentName, PriceTick, ExchangeID from Instrument"
        ):
            if isinstance(name, bytes):
                name = name.decode("gbk", "replace")
            if isinstance(exch, bytes):
                exch = exch.decode("ascii", "replace")
            if not name:
                continue
            if tick:
                ticks[str(name)] = float(tick)
            if exch:
                exchanges[str(name)] = str(exch).strip()
    finally:
        con.close()
    return ticks, exchanges


class Trader(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.lock = threading.Lock()
        self.logged_in = threading.Event()
        self.settlement_ok = threading.Event()
        self.login_error = ""
        self.ever_connected = False
        self.disconnects = 0
        self.request_id = 0
        self.order_ref = 1000
        self.front_id = 0
        self.session_id = 0
        self.orders = {}

    def next_id(self):
        self.request_id += 1
        return self.request_id

    def next_ref(self):
        self.order_ref += 1
        return str(self.order_ref)

    def OnFrontConnected(self):
        self.ever_connected = True
        self.login_error = ""
        log("rx222 trade front connected")
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.AppID = self.cfg["appid"]
        req.AuthCode = self.cfg["auth_code"]
        ret = self.api.ReqAuthenticate(req, self.next_id())
        log("rx222 authenticate sent ret=%s" % ret)

    def OnFrontDisconnected(self, reason):
        self.disconnects += 1
        self.login_error = "disconnected %s" % reason
        log("rx222 trade front disconnected reason=%s" % reason)
        if not self.ever_connected:
            os._exit(1)
        self.logged_in.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "authenticate failed %s %s" % (error_id, message)
            log(self.login_error)
            self.logged_in.set()
            return
        self.request_login()

    def request_login(self):
        self.login_error = ""
        self.logged_in.clear()
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        ret = self.api.ReqUserLogin(req, self.next_id())
        log("rx222 login sent ret=%s" % ret)
        return ret

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "login failed %s %s" % (error_id, message)
            log(self.login_error)
            self.logged_in.set()
            return
        self.front_id = int(field.FrontID)
        self.session_id = int(field.SessionID)
        try:
            self.order_ref = int(decode_text(field.MaxOrderRef) or "1000")
        except ValueError:
            self.order_ref = 1000
        log(
            "rx222 login ok trading_day=%s front=%s session=%s"
            % (decode_text(field.TradingDay), self.front_id, self.session_id)
        )
        self.logged_in.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "settlement confirm failed %s %s" % (error_id, message)
            log(self.login_error)
        else:
            log("rx222 settlement confirmed")
        self.settlement_ok.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef) if order is not None else ""
        log("rx222 insert rejected ref=%s %s %s" % (ref, error_id, message))
        self._mark(ref, status="rejected", message="%s %s" % (error_id, message))

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef) if order is not None else ""
        log("rx222 insert error ref=%s %s %s" % (ref, error_id, message))
        self._mark(ref, status="rejected", message="%s %s" % (error_id, message))

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef)
        status = decode_text(order.OrderStatus)
        message = decode_text(order.StatusMsg)
        traded = int(order.VolumeTraded)
        sys_id = decode_text(order.OrderSysID).strip()
        log("rx222 order ref=%s status=%s traded=%s %s" % (ref, status, traded, message))
        self._mark(ref, status=status, traded=traded, message=message, sys_id=sys_id)

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        ref = decode_text(trade.OrderRef)
        log(
            "rx222 fill ref=%s %s vol=%s px=%s"
            % (ref, decode_text(trade.InstrumentID), int(trade.Volume), trade.Price)
        )

    def OnRspOrderAction(self, action, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(action.OrderRef) if action is not None else ""
        if error_id != 0:
            log("rx222 cancel rejected ref=%s %s %s" % (ref, error_id, message))
            self._mark(ref, message="cancel %s %s" % (error_id, message))

    def _mark(self, ref, status=None, traded=None, message=None, sys_id=None):
        with self.lock:
            order = self.orders.get(ref)
            if order is None:
                return
            if status:
                order["status"] = status
            if traded is not None:
                order["traded"] = traded
            if message:
                order["message"] = message
            text = str(sys_id or "").strip()
            if text and text not in ("-1", "0"):
                order["sys_id"] = text

    def confirm(self):
        time.sleep(1.0)
        req = tdapi.CThostFtdcSettlementInfoConfirmField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        ret = self.api.ReqSettlementInfoConfirm(req, self.next_id())
        log("rx222 settlement confirm sent ret=%s" % ret)
        return ret

    def snapshot(self, ref):
        with self.lock:
            order = self.orders.get(ref)
            return dict(order) if order else None

    def send(self, instrument, exchange, side, offset, hedge, price, volume):
        ref = self.next_ref()
        with self.lock:
            self.orders[ref] = {
                "instrument": instrument,
                "price": float(price),
                "volume": int(volume),
                "status": "sending",
                "traded": 0,
                "message": "",
            }
        req = tdapi.CThostFtdcInputOrderField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.InstrumentID = instrument
        req.ExchangeID = exchange
        req.OrderRef = ref
        req.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
        mapped = order_side(side)
        if mapped not in ("buy", "sell"):
            log("rx222 insert refused, bad side %s %s ref=%s" % (instrument, side, ref))
            self._mark(ref, status="rejected", message="bad side")
            return ref, -1
        req.Direction = tdapi.THOST_FTDC_D_Buy if mapped == "buy" else tdapi.THOST_FTDC_D_Sell
        req.CombOffsetFlag = offset
        req.CombHedgeFlag = hedge
        req.LimitPrice = float(price)
        req.VolumeTotalOriginal = int(volume)
        req.TimeCondition = tdapi.THOST_FTDC_TC_GFD
        req.VolumeCondition = tdapi.THOST_FTDC_VC_AV
        req.MinVolume = 1
        req.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
        req.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
        req.IsAutoSuspend = 0
        req.UserForceClose = 0
        ret = self.api.ReqOrderInsert(req, self.next_id())
        log(
            "rx222 insert %s %s %s vol=%s px=%s ref=%s ret=%s"
            % (instrument, side_en(side), offset, volume, price, ref, ret)
        )
        if ret != 0:
            self._mark(ref, status="rejected", message="ret=%s" % ret)
        return ref, ret

    def send_market(self, instrument, exchange, side, offset, hedge, volume, style="any"):
        """IOC market order. SHFE and INE use five-level; other exchanges use any-price."""
        ref = self.next_ref()
        with self.lock:
            self.orders[ref] = {
                "instrument": instrument,
                "price": 0.0,
                "volume": int(volume),
                "status": "sending",
                "traded": 0,
                "message": "",
            }
        if style == "five" or exchange in ("SHFE", "INE"):
            price_type = tdapi.THOST_FTDC_OPT_FiveLevelPrice
        else:
            price_type = tdapi.THOST_FTDC_OPT_AnyPrice
        req = tdapi.CThostFtdcInputOrderField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.InstrumentID = instrument
        req.ExchangeID = exchange
        req.OrderRef = ref
        req.OrderPriceType = price_type
        mapped = order_side(side)
        if mapped not in ("buy", "sell"):
            log("rx222 market refused, bad side %s %s ref=%s" % (instrument, side, ref))
            self._mark(ref, status="rejected", message="bad side")
            return ref, -1
        req.Direction = tdapi.THOST_FTDC_D_Buy if mapped == "buy" else tdapi.THOST_FTDC_D_Sell
        req.CombOffsetFlag = offset
        req.CombHedgeFlag = hedge
        req.LimitPrice = 0.0
        req.VolumeTotalOriginal = int(volume)
        req.TimeCondition = tdapi.THOST_FTDC_TC_IOC
        req.VolumeCondition = tdapi.THOST_FTDC_VC_AV
        req.MinVolume = 1
        req.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
        req.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
        req.IsAutoSuspend = 0
        req.UserForceClose = 0
        ret = self.api.ReqOrderInsert(req, self.next_id())
        log(
            "rx222 market %s %s %s vol=%s ref=%s ret=%s style=%s"
            % (instrument, mapped, offset, volume, ref, ret, price_type)
        )
        if ret != 0:
            self._mark(ref, status="rejected", message="ret=%s" % ret)
        return ref, ret

    def cancel(self, ref, instrument, exchange):
        req = tdapi.CThostFtdcInputOrderActionField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.OrderRef = ref
        req.FrontID = self.front_id
        req.SessionID = self.session_id
        req.InstrumentID = instrument
        req.ExchangeID = exchange
        req.ActionFlag = tdapi.THOST_FTDC_AF_Delete
        ret = self.api.ReqOrderAction(req, self.next_id())
        log("rx222 cancel ref=%s ret=%s" % (ref, ret))
        return ret


def window_text(hwnd):
    n = user32.SendMessageW(hwnd, WM_GETTEXTLENGTH, 0, 0)
    buf = ctypes.create_unicode_buffer(max(int(n), 0) + 1)
    user32.SendMessageW(hwnd, WM_GETTEXT, n + 1, ctypes.addressof(buf))
    return buf.value


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(160)
    user32.GetClassNameW(hwnd, buf, 160)
    return buf.value


def set_text(hwnd, text):
    buf = ctypes.create_unicode_buffer(text)
    user32.SendMessageW(hwnd, WM_SETTEXT, 0, ctypes.addressof(buf))


def children(parent):
    found = []
    child = user32.FindWindowExW(parent, None, None, None)
    while child:
        found.append(child)
        child = user32.FindWindowExW(parent, child, None, None)
    return found


def descendants(hwnd):
    found = []
    for child in children(hwnd):
        found.append(child)
        found.extend(descendants(child))
    return found


def click_button(button):
    dialog = user32.GetParent(button)
    cid = user32.GetDlgCtrlID(button)
    user32.SendMessageW(button, BM_CLICK, 0, 0)
    if dialog:
        user32.SendMessageW(dialog, WM_COMMAND, (BN_CLICKED << 16) | (cid & 0xFFFF), button)


def find_login_dialog():
    found = []

    def walk(hwnd, _):
        if class_name(hwnd) == "#32770":
            for child in children(hwnd):
                if class_name(child) == "Static" and window_text(child).startswith(LABEL_USER):
                    found.append(hwnd)
                    break
        return True

    user32.EnumWindows(WNDENUMPROC(walk), 0)
    return found[0] if found else None


def top_windows(pid):
    found = []

    def walk(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(walk), 0)
    return found


def client_windows(pid):
    found = []
    for root in top_windows(pid):
        found.append(root)
        found.extend(descendants(root))
    return found


def container_title(hwnd):
    current = hwnd
    seen = 0
    while current and seen < 12:
        if class_name(current) == "RohonDockingPaneTabbedContainer":
            return window_text(current)
        current = user32.GetParent(current)
        seen += 1
    return ""


class OrderLog:
    """Tail QryOrder batches for the followed account."""

    def __init__(self):
        self.pos = {}
        self.rest = {}
        self.batches = {}
        self.batch_account = {}
        self.ready = []
        self.other_accounts = set()

    def _files(self):
        day = time.strftime("%Y-%m-%d")
        year, month, _day = day.split("-")
        directory = os.path.join(CLIENT_DIR, "log_files", "logfiles-%s" % year, month, day)
        found = []
        if not os.path.isdir(directory):
            return found
        for name in os.listdir(directory):
            if name.endswith(".log"):
                found.append(os.path.join(directory, name))
        return found

    def prime(self):
        for path in self._files():
            try:
                self.pos[path] = os.path.getsize(path)
            except OSError:
                self.pos[path] = 0

    def _commit(self, req, empty_ok):
        account = self.batch_account.get(req)
        rows = self.batches.pop(req, None)
        if account != ACCOUNT or rows is None:
            return
        if not rows and not empty_ok:
            return
        kept = [row for row in rows if row.get("account") == ACCOUNT]
        self.ready.append(kept)

    def _line(self, line):
        req = lp._QRY_REQ.search(line)
        if req is not None:
            ident, account = req.group(1), req.group(2)
            self.batches[ident] = []
            self.batch_account[ident] = account
            if account != ACCOUNT and account not in self.other_accounts:
                self.other_accounts.add(account)
                log("order refresh queried %s" % account)
            return
        row = lp._QRY_ROW.search(line)
        if row is not None:
            ident, account = row.group(1), row.group(2)
            self.batch_account[ident] = account
            if account == ACCOUNT:
                self.batches.setdefault(ident, []).append(lp._order_from_log(row))
            return
        done = lp._QRY_DONE.search(line)
        if done is not None:
            self._commit(done.group(1), empty_ok=True)
            return
        err = lp._QRY_ERR.search(line)
        if err is not None:
            ident = err.group(1)
            self.batches.setdefault(ident, [])
            self._commit(ident, empty_ok=True)

    def poll(self):
        for path in self._files():
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            offset = self.pos.get(path)
            if offset is None:
                offset = 0
            if size < offset:
                offset = 0
                self.rest[path] = b""
            if size == offset:
                continue
            try:
                with open(path, "rb") as handle:
                    handle.seek(offset)
                    chunk = handle.read()
                    self.pos[path] = handle.tell()
            except OSError:
                continue
            data = self.rest.get(path, b"") + chunk
            if data and not data.endswith(b"\n"):
                cut = data.rfind(b"\n")
                if cut < 0:
                    self.rest[path] = data
                    continue
                self.rest[path] = data[cut + 1 :]
                data = data[:cut]
            else:
                self.rest[path] = b""
            if not data:
                continue
            for line in data.decode("gbk", "replace").splitlines():
                if "QryOrder" in line or "OnRspQryOrder" in line:
                    self._line(line)
        snaps = self.ready
        self.ready = []
        return snaps


class RiskClient:
    def __init__(self):
        self.pid = 0
        self.order_refresh = None
        self.logbook = OrderLog()

    def start(self, user, password):
        log("starting risk client")
        subprocess.run(["taskkill", "/F", "/IM", "RohonServerRiskControl.exe"], capture_output=True)
        time.sleep(1)
        proc = subprocess.Popen([CLIENT_EXE], cwd=CLIENT_DIR)
        self.pid = proc.pid
        log("risk client pid=%s" % self.pid)
        dialog = None
        for _ in range(40):
            dialog = find_login_dialog()
            if dialog:
                break
            time.sleep(0.5)
        if dialog is None:
            raise SystemExit("login dialog did not appear")
        edits, buttons, combos = [], [], []
        for child in children(dialog):
            cls = class_name(child)
            if cls == "Edit":
                edits.append(child)
            elif cls == "Button":
                buttons.append(child)
            elif cls == "ComboBox":
                combos.append(child)
        if len(edits) < 2:
            raise SystemExit("login dialog has no account and password fields")
        set_text(edits[0], user)
        set_text(edits[1], password)
        if combos:
            for _ in range(20):
                if user32.SendMessageW(combos[-1], CB_GETCOUNT, 0, 0) > 0:
                    break
                time.sleep(0.25)
            if user32.SendMessageW(combos[-1], CB_GETCURSEL, 0, 0) < 0:
                user32.SendMessageW(combos[-1], CB_SETCURSEL, 0, 0)
        login_button = None
        for button in buttons:
            if user32.GetDlgCtrlID(button) == 1005:
                login_button = button
                break
        if login_button is None and buttons:
            login_button = buttons[0]
        if login_button is None:
            raise SystemExit("login button was not found")
        click_button(login_button)
        log("risk login clicked for %s" % user)
        deadline = time.time() + 40
        ready = False
        while time.time() < deadline:
            titles = [container_title(hwnd) or window_text(hwnd) for hwnd in client_windows(self.pid)]
            if any(title.startswith(PANE_ACCOUNT) for title in titles) and any(
                title.startswith(PANE_TRADE) for title in titles
            ):
                ready = True
                break
            time.sleep(1)
        if not ready:
            for hwnd in top_windows(self.pid):
                log("top %s %s" % (class_name(hwnd), window_text(hwnd).encode("ascii", "backslashreplace").decode()))
            raise SystemExit("risk client panes did not appear")
        self._bind_controls()
        self._select_account()
        self.logbook.prime()
        click_button(self.order_refresh)
        log("order refresh clicked")
        time.sleep(0.3)
        if self.trade_refresh:
            click_button(self.trade_refresh)
            log("trade refresh clicked")

    def _bind_controls(self):
        self.query_edit = None
        self.query_button = None
        self.trade_refresh = None
        self.order_refresh = None
        self.account_report = None
        deadline = time.time() + 20
        while time.time() < deadline:
            windows = client_windows(self.pid)
            for hwnd in windows:
                if class_name(hwnd) != "Button":
                    continue
                label = window_text(hwnd)
                parent = user32.GetParent(hwnd)
                sibling_labels = [window_text(item) for item in children(parent)]
                pane = container_title(hwnd)
                if label == LABEL_QUERY and pane.startswith(PANE_ACCOUNT):
                    self.query_button = hwnd
                    for item in children(parent):
                        if class_name(item) == "Edit":
                            self.query_edit = item
                if (
                    label == LABEL_REFRESH
                    and pane.startswith(PANE_TRADE)
                    and LABEL_DETAIL in sibling_labels
                    and LABEL_TOTAL in sibling_labels
                ):
                    self.trade_refresh = hwnd
                if label == LABEL_REFRESH and (
                    pane.startswith(PANE_ORDER)
                    or (LABEL_FORCE in sibling_labels and LABEL_PULL in sibling_labels)
                ):
                    self.order_refresh = hwnd
            for hwnd in windows:
                if (
                    class_name(hwnd) == "RohonReport"
                    and user32.GetDlgCtrlID(hwnd) == 5
                    and container_title(hwnd).startswith(PANE_ACCOUNT)
                ):
                    self.account_report = hwnd
            if self.query_edit and self.query_button and self.order_refresh:
                log(
                    "controls query=%s trade_refresh=%s order_refresh=%s"
                    % (bool(self.query_button), bool(self.trade_refresh), bool(self.order_refresh))
                )
                return
            time.sleep(0.5)
        labels = []
        for hwnd in client_windows(self.pid):
            label = window_text(hwnd)
            if label:
                labels.append(
                    "%s %s %s"
                    % (
                        class_name(hwnd),
                        user32.GetDlgCtrlID(hwnd),
                        label.encode("ascii", "backslashreplace").decode(),
                    )
                )
        for line in labels[:60]:
            log("control %s" % line)
        raise SystemExit("order refresh button was not found")

    def _select_account(self):
        set_text(self.query_edit, ACCOUNT)
        cid = user32.GetDlgCtrlID(self.query_edit)
        user32.SendMessageW(
            user32.GetParent(self.query_edit),
            WM_COMMAND,
            (EN_CHANGE << 16) | cid,
            self.query_edit,
        )
        click_button(self.query_button)
        time.sleep(0.8)
        if self.account_report:
            packed = (80 << 16) | 40
            user32.PostMessageW(self.account_report, WM_LBUTTONDOWN, MK_LBUTTON, packed)
            user32.PostMessageW(self.account_report, WM_LBUTTONUP, 0, packed)
            time.sleep(0.4)
        log("selected %s" % ACCOUNT)

    def account_text(self):
        if not self.query_edit:
            return ""
        return window_text(self.query_edit)

    def set_account(self, account, query=False):
        if not self.query_edit:
            return False
        current = window_text(self.query_edit)
        changed = current != account
        if changed:
            set_text(self.query_edit, account)
            cid = user32.GetDlgCtrlID(self.query_edit)
            user32.SendMessageW(
                user32.GetParent(self.query_edit),
                WM_COMMAND,
                (EN_CHANGE << 16) | cid,
                self.query_edit,
            )
        if query and self.query_button:
            click_button(self.query_button)
        if changed or query:
            log("account edit %s query=%s" % (account, int(bool(query and self.query_button))))
        return changed or bool(query and self.query_button)

    def click_orders(self):
        if self.order_refresh:
            click_button(self.order_refresh)

    def alive(self):
        handle = lp.kernel32.OpenProcess(0x1000, False, self.pid)
        if not handle:
            return False
        lp.kernel32.CloseHandle(handle)
        return True


class MemoryBook:
    def __init__(self, pid):
        self.pid = pid
        self.handle = lp.kernel32.OpenProcess(0x0410, False, pid)
        if not self.handle:
            raise SystemExit("OpenProcess failed %s" % ctypes.get_last_error())
        self.known = {}
        self.hot = set()
        self.mention = set()
        self.needle = ACCOUNT.encode("ascii")

    def close(self):
        if self.handle:
            lp.kernel32.CloseHandle(self.handle)
            self.handle = None

    def poll(self):
        current = {base: size for base, size in lp.regions(self.handle)}
        if not self.known:
            chosen = list(current.items())
        else:
            chosen = []
            for base, size in current.items():
                if (
                    base in self.hot
                    or base in self.mention
                    or base not in self.known
                    or self.known.get(base) != size
                ):
                    chosen.append((base, size))
        trades = {}
        orders = {}
        for base, size in chosen:
            data = lp.read(self.handle, base, size)
            if len(data) < 220:
                continue
            if self.needle in data:
                self.mention.add(base)
            self._parse(data, base, trades, orders)
        self.known = current
        return trades, orders

    def _parse(self, data, base, trades, orders):
        start = 0
        while True:
            at = data.find(self.needle, start)
            if at < 0:
                break
            start = at + 1
            trade_at = at + 202
            if trade_at + 9 <= len(data):
                try:
                    trade = lp.parse_trade(data, trade_at)
                except (UnicodeDecodeError, ValueError):
                    trade = None
                if trade is not None and trade["account"] == ACCOUNT:
                    trade["_addr"] = base + trade_at
                    ident = (trade["trade_id"], trade["when"])
                    prev = trades.get(ident)
                    if prev is None or trade["_addr"] > prev["_addr"]:
                        trades[ident] = trade
                        self.hot.add(base)
            order_at = at + 326
            if order_at + 36 <= len(data):
                try:
                    order = lp.parse_order(data, order_at)
                except (UnicodeDecodeError, ValueError):
                    order = None
                if order is not None and order["account"] == ACCOUNT and order.get("listed"):
                    order["_addr"] = base + order_at
                    ident = source_key(order)
                    prev = orders.get(ident)
                    if prev is None or order.get("updated", "") > prev.get("updated", "") or (
                        order.get("updated", "") == prev.get("updated", "") and order["_addr"] > prev["_addr"]
                    ):
                        orders[ident] = order
                        self.hot.add(base)


class Quotes(mdapi.CThostFtdcMdSpi):
    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.lock = threading.Lock()
        self.book = {}
        self.want = set()
        self.live = set()
        self.online = False

    def OnFrontConnected(self):
        req = mdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        self.api.ReqUserLogin(req, 1)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        log("md login %s" % error_id)
        if error_id != 0:
            return
        self.online = True
        self._flush()

    def watch(self, instrument):
        if not instrument:
            return
        with self.lock:
            if instrument in self.want:
                return
            self.want.add(instrument)
            online = self.online
        if online:
            self._send([instrument])

    def _flush(self):
        with self.lock:
            pending = [name for name in self.want if name not in self.live]
        if pending:
            self._send(pending)

    def _send(self, names):
        self.api.SubscribeMarketData([name.encode("ascii") for name in names], len(names))
        with self.lock:
            self.live.update(names)
        log("md watch %s" % ",".join(names))

    def OnRtnDepthMarketData(self, data):
        if data is None:
            return
        instrument = decode_text(data.InstrumentID)

        def clean(value):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return 0.0
            if number != number or number > 1e100 or number <= 0:
                return 0.0
            return number

        quote = {
            "bid": clean(data.BidPrice1),
            "ask": clean(data.AskPrice1),
            "last": clean(data.LastPrice),
            "at": time.time(),
        }
        with self.lock:
            self.book[instrument] = quote

    def touch(self, instrument, side):
        with self.lock:
            quote = self.book.get(instrument)
        if not quote or time.time() - quote["at"] > 3:
            return 0.0
        if side == BUY:
            return quote["ask"] or quote["last"]
        if side == SELL:
            return quote["bid"] or quote["last"]
        return 0.0

    def sides(self, instrument):
        with self.lock:
            quote = self.book.get(instrument)
        if not quote or time.time() - float(quote.get("at") or 0) > 3:
            return 0.0, 0.0
        return float(quote.get("bid") or 0), float(quote.get("ask") or 0)


class Follower:
    def __init__(self, trader, ticks, exchanges, quotes):
        self.trader = trader
        self.ticks = ticks
        self.exchanges = exchanges
        self.quotes = quotes
        self.baseline_ids = set()
        self.baseline_keys = set()
        self.baseline_shapes = {}
        self.seen_trades = set()
        self.followed = {}
        self.fp_to_key = {}
        self.armed = False
        self.arm_until = 0.0
        self.need_order_baseline = True
        self.book_keeps_dead = False
        self.missing = {}
        self.skip_logged = set()
        self.opened = load_opened()
        self.last_poll_ms = 0.0
        self.last_query_ms = 0.0
        self.query_samples = []

    def baseline_memory(self, trades, orders):
        for trade in trades.values():
            oid = str(trade.get("order_id") or "")
            if oid and oid not in ("-1", "0"):
                self.baseline_ids.add(oid)
            self.seen_trades.add((trade["trade_id"], trade["when"]))
        for order in orders.values():
            self._baseline_order(order)
        log(
            "memory baseline trades=%s orders=%s ids=%s"
            % (len(self.seen_trades), len(orders), len(self.baseline_ids))
        )

    def baseline_orders(self, rows):
        counts = {}
        for order in rows:
            self._baseline_order(order)
            status = order.get("status") or "?"
            counts[status] = counts.get(status, 0) + 1
            if status in TERMINAL or status == ST_FILLED:
                self.book_keeps_dead = True
        self.need_order_baseline = False
        log(
            "order baseline rows=%s dead_rows_kept=%s statuses=%s"
            % (len(rows), self.book_keeps_dead, counts)
        )

    def _baseline_order(self, order):
        oid = str(order.get("order_id") or "")
        if oid and oid not in ("-1", "0"):
            self.baseline_ids.add(oid)
        self.baseline_keys.add(source_key(order))
        shape = order_shape(order)
        stamp = clock_seconds(order.get("when"))
        if shape[0] and shape[4] > 0 and stamp is not None:
            self.baseline_shapes.setdefault(shape, set()).add(stamp)

    def same_as_old(self, order):
        shape = order_shape(order)
        stamp = clock_seconds(order.get("when"))
        if stamp is None:
            return False
        for known in self.baseline_shapes.get(shape, ()):
            gap = seconds_apart(stamp, known)
            if gap is not None and gap <= 2:
                return True
        return False

    def known_order(self, oid):
        if not oid or oid in ("-1", "0"):
            return False
        if oid in self.baseline_ids:
            return True
        if len(oid) < 8:
            return False
        for known in self.baseline_ids:
            if len(known) > len(oid) and known.startswith(oid):
                return True
        return False

    def ignored(self, order):
        if self.known_order(str(order.get("order_id") or "")):
            return True
        if source_key(order) in self.baseline_keys:
            return True
        return self.same_as_old(order)

    def remember_open(self, instrument, side):
        if side not in (BUY, SELL) or not instrument:
            return
        held = self.opened.setdefault(instrument, set())
        if side in held:
            return
        held.add(side)
        save_opened(self.opened)
        log("opened %s %s" % (instrument, side_en(side)))

    def forget_open(self, instrument, side):
        held = self.opened.get(instrument)
        if not held or side not in held:
            return
        held.discard(side)
        if not held:
            self.opened.pop(instrument, None)
        save_opened(self.opened)
        log("flat %s %s" % (instrument, side_en(side)))

    def resolve_key(self, order):
        key = source_key(order)
        fp = (
            order.get("instrument"),
            order.get("when"),
            order.get("side"),
            order.get("offset"),
            order.get("original"),
        )
        prev = self.fp_to_key.get(fp)
        if prev and prev != key and prev in self.followed and key not in self.followed:
            self.followed[key] = self.followed.pop(prev)
            log("linked %s -> %s" % (prev, key))
        self.fp_to_key[fp] = key
        return key

    def apply_trades(self, trades):
        grouped = {}
        for trade in trades.values():
            ident = (trade["trade_id"], trade["when"])
            if ident in self.seen_trades:
                continue
            self.seen_trades.add(ident)
            oid = str(trade.get("order_id") or "")
            if not oid or oid in ("-1", "0") or self.known_order(oid):
                continue
            if ("id:" + oid) in self.followed:
                continue
            bucket = grouped.setdefault(oid, [])
            bucket.append(trade)
        for oid, rows in grouped.items():
            if ("id:" + oid) in self.followed:
                continue
            volume = sum(int(row["volume"]) for row in rows)
            first = rows[0]
            synthetic = {
                "account": ACCOUNT,
                "instrument": first["instrument"],
                "side": first["side"],
                "offset": first["offset"],
                "price": first["price"],
                "hedge": first["hedge"],
                "traded": volume,
                "order_id": oid,
                "status": ST_FILLED,
                "remain": 0,
                "original": volume,
                "when": first["when"],
            }
            self.apply(synthetic, "trade")

    def apply(self, order, origin):
        if not self.armed or self.ignored(order):
            return
        # rx222 does not copy rx000. Record it so a later restart cannot treat it as new.
        self._baseline_order(order)
        return
        if time.time() < self.arm_until:
            self._baseline_order(order)
            return
        key = self.resolve_key(order)
        if key in self.baseline_keys:
            return
        if origin != "log" and key not in self.followed:
            return
        settings = load_mirror()
        if settings["paused"]:
            if key not in self.followed:
                self._baseline_order(order)
            return
        if not in_session(order.get("instrument")):
            mark = "hours:%s" % order.get("instrument")
            if mark not in self.skip_logged:
                log("skip %s, not trading hours" % order.get("instrument"))
                self.skip_logged.add(mark)
            self._baseline_order(order)
            return
        if is_close(order.get("offset")) and not close_covered(
            self.opened, order.get("instrument"), order.get("side")
        ):
            mark = "%s:%s" % (order.get("instrument"), order.get("side"))
            if mark not in self.skip_logged:
                log(
                    "skip close %s %s, rx222 has no followed open on that side"
                    % (order.get("instrument"), side_en(order.get("side")))
                )
                self.skip_logged.add(mark)
            self._baseline_order(order)
            return
        self.missing[key] = 0
        source_want = wanted(order)
        price = float(order.get("price") or 0)
        state = self.followed.get(key)
        if state is None:
            multiple = settings["multiple"]
        else:
            multiple = int(state.get("multiple") or settings["multiple"])
            if source_want != int(state.get("src_want") or -1):
                multiple = settings["multiple"]
        want = scale_lots(source_want, multiple)
        order["_src_want"] = source_want
        order["_multiple"] = multiple
        if state is None and want <= 0:
            self.followed[key] = {
                "phase": "done",
                "want": 0,
                "traded": 0,
                "banked": 0,
                "ref": None,
                "src_price": price,
                "src_status": order.get("status"),
                "replace": False,
                "retries": 0,
                "cooldown": 0,
            }
            return
        unchanged = (
            state is not None
            and abs(state.get("src_price", 0) - price) < 1e-4
            and state.get("want") == want
            and state.get("src_status") == order.get("status")
        )
        if unchanged and state.get("phase") != "rejected":
            return
        if unchanged and time.time() < state.get("cooldown", 0):
            return
        changed = state is not None and (
            abs(state.get("src_price", 0) - price) >= 1e-4 or state.get("want") != want
        )
        if state is None:
            log(
                "new %s %s %s %s src=%s vol=%s status=%s via=%s"
                % (
                    key,
                    order.get("instrument"),
                    side_en(order.get("side")),
                    offset_en(order.get("offset")),
                    price,
                    want,
                    order.get("status"),
                    origin,
                )
            )
        elif changed:
            log(
                "adjust %s %s src=%s -> %s vol=%s -> %s status=%s via=%s"
                % (
                    key,
                    order.get("instrument"),
                    state.get("src_price"),
                    price,
                    state.get("want"),
                    want,
                    order.get("status"),
                    origin,
                )
            )
        if order.get("offset") == OPEN and self._has_partner(order, key):
            order["_aggressive"] = True
        self._ensure(key, order, want, price)

    def note_snapshot(self, rows):
        present = set()
        for order in rows:
            if self.ignored(order):
                continue
            present.add(self.resolve_key(order))
            self.apply(order, "log")
        if not self.book_keeps_dead:
            return
        for key, state in list(self.followed.items()):
            if key in present or state.get("phase") in ("done", "rejected"):
                self.missing[key] = 0
                continue
            if state.get("src_status") == ST_FILLED:
                continue
            count = self.missing.get(key, 0) + 1
            self.missing[key] = count
            if count < 2 or not state.get("ref"):
                continue
            order = dict(state.get("order") or {})
            order["status"] = ST_CANCEL
            order["traded"] = order.get("traded") or 0
            order["remain"] = 0
            log("source left the book %s, cancel follow" % key)
            source_want = wanted(order)
            multiple = int(state.get("multiple") or load_mirror()["multiple"])
            order["_src_want"] = source_want
            order["_multiple"] = multiple
            copied = scale_lots(source_want, multiple) if source_want else 0
            self._ensure(key, order, copied, float(order.get("price") or state.get("src_price") or 0))

    def _ensure(self, key, order, want, price):
        state = self.followed.get(key)
        if state is None:
            state = {
                "phase": "idle",
                "want": want,
                "traded": 0,
                "banked": 0,
                "ref": None,
                "placed": 0,
                "limit": None,
                "src_price": price,
                "src_status": order.get("status"),
                "replace": False,
                "retries": 0,
                "cooldown": 0,
                "reject_price": None,
                "reject_need": None,
                "order": order,
                "instrument": order.get("instrument"),
                "side": order.get("side"),
                "offset": order.get("offset"),
                "hedge": order.get("hedge"),
                "seen_at": time.time(),
                "clock": clock_seconds(order.get("when")),
                "aggressive": False,
                "pair": None,
                "src_want": int(order.get("_src_want") or want),
                "multiple": int(order.get("_multiple") or 1),
            }
            self.followed[key] = state
        if "seen_at" not in state:
            state["seen_at"] = time.time()
            state["clock"] = clock_seconds(order.get("when"))
        state["order"] = order
        state["src_price"] = price
        state["src_status"] = order.get("status")
        state["want"] = want
        if order.get("_src_want") is not None:
            state["src_want"] = int(order.get("_src_want") or 0)
            state["multiple"] = int(order.get("_multiple") or 1)
        state["instrument"] = order.get("instrument")
        state["side"] = order.get("side")
        state["offset"] = order.get("offset")
        state["hedge"] = order.get("hedge")
        if order.get("_aggressive"):
            state["aggressive"] = True
        if state.get("aggressive"):
            order["_aggressive"] = True
        if self.quotes is not None and (
            state.get("offset") == OPEN or is_close(state.get("offset"))
        ):
            self.quotes.watch(state.get("instrument"))
        self._pull(state)
        need = want - int(state["traded"])
        if need <= 0:
            state["replace"] = False
            if state.get("ref") and state.get("phase") in ("sent", "working"):
                self._cancel(state, "source done")
            elif not state.get("ref"):
                state["phase"] = "done"
            return
        if time.time() < state.get("cooldown", 0):
            return
        if state.get("spread"):
            return
        if (
            state.get("offset") == OPEN
            and not state.get("pair")
            and not state.get("lone")
            and not state.get("ref")
            and time.time() - float(state.get("seen_at") or time.time()) < SPREAD_WINDOW
        ):
            return
        limit = self._limit(order, price)
        if limit is None:
            return
        if (
            is_close(order.get("offset"))
            and state.get("ref")
            and state.get("phase") in ("sent", "working")
            and state.get("placed") == need
            and self._close_still_working(order.get("side"), order.get("instrument"), state.get("limit"))
        ):
            return
        if (
            state.get("phase") == "rejected"
            and state.get("reject_price") == limit
            and state.get("reject_need") == need
        ):
            close_like = order.get("offset") in (CLOSE, FORCE_CLOSE, CLOSE_TODAY, CLOSE_YDAY)
            allowance = 3 if close_like else 1
            if state.get("retries", 0) >= allowance:
                return
        if state.get("ref") and state.get("phase") in ("sent", "working", "canceling"):
            if state.get("limit") == limit and state.get("placed") == need and state.get("phase") != "canceling":
                state["replace"] = False
                return
            state["replace"] = True
            state["limit_next"] = limit
            if state.get("phase") != "canceling":
                self._cancel(state, "adjust")
            return
        self._insert(state, limit, need)

    def _market_close(self, side, instrument):
        if self.quotes is not None:
            self.quotes.watch(instrument)
        tick = self.ticks.get(instrument) or 0
        bid, ask = self.quotes.sides(instrument) if self.quotes is not None else (0.0, 0.0)
        return market_close_price(side, bid, ask, tick)

    def _close_still_working(self, side, instrument, limit):
        if self.quotes is None:
            return True
        bid, ask = self.quotes.sides(instrument)
        if bid <= 0 and ask <= 0:
            return True
        return close_still_crossing(side, limit, bid, ask)

    def _limit(self, order, price):
        instrument = order.get("instrument")
        if is_close(order.get("offset")):
            limit = self._market_close(order.get("side"), instrument)
            mark = "close-quote:%s" % instrument
            if limit is None:
                if mark not in self.skip_logged:
                    log("wait close %s, no live bid or ask yet" % instrument)
                    self.skip_logged.add(mark)
            else:
                self.skip_logged.discard(mark)
            return limit
        tick = self.ticks.get(instrument) or 0
        if tick <= 0:
            if instrument not in self.skip_logged:
                log("skip %s, no price tick" % instrument)
                self.skip_logged.add(instrument)
            return None
        if order.get("_aggressive"):
            limit = self._cross(order.get("side"), instrument, price, tick)
        else:
            limit = better_price(order.get("side"), price, tick, preference_ticks())
        if limit is None:
            log("skip %s, price %s cannot move %s ticks" % (instrument, price, preference_ticks()))
            return None
        return limit

    def _cross(self, side, instrument, source, tick):
        raw = self.quotes.touch(instrument, side) if self.quotes is not None else 0.0
        if raw <= 0:
            raw = float(source or 0)
        if raw <= 0 or tick <= 0:
            return None
        steps = int(math.floor(float(raw) / float(tick) + 0.5))
        if steps <= 0:
            return None
        value = steps * float(tick)
        if float(tick) >= 1:
            return float(int(round(value)))
        return round(value, 6)

    def _has_partner(self, order, key):
        if order.get("offset") != OPEN:
            return False
        qty = int(order.get("_src_want") or order.get("original") or order.get("traded") or 0)
        if qty < 1:
            return False
        opposite = SELL if order.get("side") == BUY else BUY
        clock = clock_seconds(order.get("when"))
        now = time.time()
        for other_key, other in self.followed.items():
            if other_key == key or other.get("offset") != OPEN:
                continue
            if other.get("instrument") != order.get("instrument") or other.get("side") != opposite:
                continue
            if int(other.get("src_want") or other.get("want") or 0) != qty:
                continue
            if other.get("pair") not in (None, key):
                continue
            gap = seconds_apart(clock, other.get("clock"))
            if gap is None:
                gap = abs(now - float(other.get("seen_at") or now))
            if gap <= PAIR_WINDOW:
                return True
        return False

    def link_pairs(self):
        return
        opens = [
            (key, state)
            for key, state in self.followed.items()
            if state.get("offset") == OPEN and not state.get("pair")
        ]
        for index, (key, state) in enumerate(opens):
            if state.get("pair"):
                continue
            for other_key, other in opens[index + 1 :]:
                if other.get("pair") or not self._same_pair(state, other):
                    continue
                state["pair"] = other_key
                other["pair"] = key
                state["aggressive"] = True
                other["aggressive"] = True
                log(
                    "pair %s %s/%s vol=%s within %ss"
                    % (
                        state.get("instrument"),
                        side_en(state.get("side")),
                        side_en(other.get("side")),
                        state.get("want"),
                        PAIR_WINDOW,
                    )
                )
                self._retarget(state)
                self._retarget(other)
                break
        opens = [
            (key, state)
            for key, state in self.followed.items()
            if state.get("offset") == OPEN and not state.get("pair")
        ]
        for index, (key, state) in enumerate(opens):
            if state.get("pair"):
                continue
            for other_key, other in opens[index + 1 :]:
                if other.get("pair") or not self._spread_partner(state, other):
                    continue
                state["pair"] = other_key
                other["pair"] = key
                state["spread"] = True
                other["spread"] = True
                if self.quotes is not None:
                    self.quotes.watch(state.get("instrument"))
                    self.quotes.watch(other.get("instrument"))
                log(
                    "spread %s %s / %s %s, wait until either leg is %s ticks better than rx000"
                    % (
                        state.get("instrument"),
                        side_en(state.get("side")),
                        other.get("instrument"),
                        side_en(other.get("side")),
                        preference_ticks(),
                    )
                )
                break

    def _spread_partner(self, left, right):
        if left.get("side") not in (BUY, SELL) or right.get("side") not in (BUY, SELL):
            return False
        if left.get("side") == right.get("side"):
            return False
        gap = seconds_apart(left.get("clock"), right.get("clock"))
        if gap is None:
            gap = abs(float(left.get("seen_at") or 0) - float(right.get("seen_at") or 0))
        return gap <= SPREAD_WINDOW

    def drive_spreads(self):
        return
        now = time.time()
        for state in list(self.followed.values()):
            if state.get("offset") != OPEN or state.get("pair") or state.get("lone"):
                continue
            if now - float(state.get("seen_at") or now) < SPREAD_WINDOW:
                continue
            state["lone"] = True
            if state.get("ref") or state.get("phase") in ("sent", "working", "done", "canceling"):
                continue
            order = state.get("order") or {}
            limit = self._limit(order, float(state.get("src_price") or 0))
            need = int(state.get("want") or 0) - int(state.get("traded") or 0)
            if limit and need > 0:
                self._insert(state, limit, need)
        seen = set()
        for key, state in list(self.followed.items()):
            other_key = state.get("pair")
            if not state.get("spread") or not other_key or key in seen:
                continue
            other = self.followed.get(other_key)
            if other is None:
                continue
            seen.add(key)
            seen.add(other_key)
            if state.get("spread_sent") or other.get("spread_sent"):
                continue
            if time.time() < float(state.get("cooldown") or 0) or time.time() < float(other.get("cooldown") or 0):
                continue
            self._pull(state)
            self._pull(other)
            if self._filled(state) and self._filled(other):
                continue
            left_px = self._live_price(state)
            right_px = self._live_price(other)
            if left_px <= 0 or right_px <= 0:
                continue
            left_tick = self.ticks.get(state.get("instrument")) or 0
            right_tick = self.ticks.get(other.get("instrument")) or 0
            preference = preference_ticks()
            if not (
                ticks_better(state.get("side"), state.get("src_price"), left_px, left_tick, preference)
                or ticks_better(other.get("side"), other.get("src_price"), right_px, right_tick, preference)
            ):
                continue
            log(
                "spread fire %s %s live=%s src=%s and %s %s live=%s src=%s"
                % (
                    state.get("instrument"),
                    side_en(state.get("side")),
                    left_px,
                    state.get("src_price"),
                    other.get("instrument"),
                    side_en(other.get("side")),
                    right_px,
                    other.get("src_price"),
                )
            )
            self._take_live(state, left_px)
            self._take_live(other, right_px)
            sent = ("sent", "working")
            if state.get("phase") in sent and other.get("phase") in sent:
                state["spread_sent"] = True
                other["spread_sent"] = True

    def _live_price(self, state):
        if self.quotes is None:
            return 0.0
        return float(self.quotes.touch(state.get("instrument"), state.get("side")) or 0)

    def _take_live(self, state, price):
        state["aggressive"] = True
        need = int(state.get("want") or 0) - int(state.get("traded") or 0)
        if need <= 0 or price <= 0:
            return
        if state.get("ref") and state.get("phase") in ("sent", "working", "canceling"):
            if state.get("limit") == price and state.get("phase") != "canceling":
                return
            state["replace"] = True
            state["limit_next"] = price
            if state.get("phase") != "canceling":
                self._cancel(state, "spread")
            return
        self._insert(state, price, need)

    def _same_pair(self, left, right):
        if left.get("instrument") != right.get("instrument"):
            return False
        if left.get("side") not in (BUY, SELL) or right.get("side") not in (BUY, SELL):
            return False
        if left.get("side") == right.get("side"):
            return False
        qty = int(left.get("src_want") or left.get("want") or 0)
        if qty < 1 or qty != int(right.get("src_want") or right.get("want") or 0):
            return False
        gap = seconds_apart(left.get("clock"), right.get("clock"))
        if gap is None:
            gap = abs(float(left.get("seen_at") or 0) - float(right.get("seen_at") or 0))
        return gap <= PAIR_WINDOW

    def _retarget(self, state):
        if not state.get("aggressive") or state.get("offset") != OPEN:
            return
        need = int(state.get("want") or 0) - int(state.get("traded") or 0)
        if need <= 0 or state.get("flat_started"):
            return
        tick = self.ticks.get(state.get("instrument")) or 0
        limit = self._cross(state.get("side"), state.get("instrument"), state.get("src_price") or 0, tick)
        if limit is None:
            return
        if state.get("ref") and state.get("phase") in ("sent", "working", "canceling"):
            if state.get("limit") == limit and state.get("phase") != "canceling":
                return
            state["replace"] = True
            state["limit_next"] = limit
            if state.get("phase") != "canceling":
                self._cancel(state, "pair")
            return
        if state.get("phase") == "canceling":
            state["replace"] = True
            state["limit_next"] = limit
            return
        self._insert(state, limit, need)

    def rescue_pairs(self):
        return
        seen = set()
        for key, state in list(self.followed.items()):
            other_key = state.get("pair")
            if not other_key or key in seen or other_key in seen:
                continue
            seen.add(key)
            seen.add(other_key)
            other = self.followed.get(other_key)
            if other is None:
                continue
            self._pull(state)
            self._pull(other)
            self._balance(state, other)

    def _filled(self, state):
        want = int(state.get("want") or 0)
        return want > 0 and int(state.get("traded") or 0) >= want

    def _balance(self, left, right):
        left_done = self._filled(left)
        right_done = self._filled(right)
        if left_done and right_done:
            return
        if left.get("flat_started") or right.get("flat_started"):
            return
        if not left_done and not right_done:
            self._retarget(left)
            self._retarget(right)
            return
        filled, missing = (left, right) if left_done else (right, left)
        if not missing.get("market_at"):
            log(
                "pair one leg filled, market %s %s"
                % (missing.get("instrument"), side_en(missing.get("side")))
            )
            missing["aggressive"] = True
            missing["market_at"] = time.time()
            self._retarget(missing)
            return
        if time.time() - float(missing.get("market_at") or 0) < 1:
            self._retarget(missing)
            return
        if missing.get("ref") and missing.get("phase") in ("sent", "working", "canceling"):
            if missing.get("phase") != "canceling":
                self._cancel(missing, "pair one leg")
            return
        naked = int(filled.get("traded") or 0) - int(missing.get("traded") or 0)
        if naked > 0:
            self._flatten(filled, naked)

    def _flatten(self, state, qty):
        if state.get("flat_started"):
            return
        instrument = state.get("instrument")
        if not in_session(instrument):
            log("skip flatten %s, not trading hours" % instrument)
            return
        exchange = self.exchanges.get(instrument, "")
        tick = self.ticks.get(instrument) or 0
        if not exchange or tick <= 0:
            log("pair flatten skipped %s" % instrument)
            return
        close_side = SELL if state.get("side") == BUY else BUY
        price = self._cross(close_side, instrument, state.get("src_price") or 0, tick)
        if price is None:
            return
        offset = (
            tdapi.THOST_FTDC_OF_CloseToday
            if exchange in ("SHFE", "INE")
            else tdapi.THOST_FTDC_OF_Close
        )
        hedge = {
            "\u6295\u673a": tdapi.THOST_FTDC_HF_Speculation,
            "\u5957\u5229": tdapi.THOST_FTDC_HF_Arbitrage,
            "\u5957\u4fdd": tdapi.THOST_FTDC_HF_Hedge,
        }.get(state.get("hedge"), tdapi.THOST_FTDC_HF_Speculation)
        ref, ret = self.trader.send(instrument, exchange, close_side, offset, hedge, price, int(qty))
        state["flat_started"] = True
        state["flat_ref"] = ref
        log(
            "pair flatten %s %s vol=%s px=%s ref=%s ret=%s"
            % (instrument, side_en(close_side), qty, price, ref, ret)
        )
        if ret == 0:
            self.forget_open(instrument, state.get("side"))

    def _insert(self, state, limit, qty):
        instrument = state["instrument"]
        exchange = self.exchanges.get(instrument, "")
        if not exchange:
            if instrument not in self.skip_logged:
                log("skip %s, no exchange" % instrument)
                self.skip_logged.add(instrument)
            return
        if not in_session(instrument):
            mark = "hours:%s" % instrument
            if mark not in self.skip_logged:
                log("skip %s, not trading hours" % instrument)
                self.skip_logged.add(mark)
            state["phase"] = "rejected"
            state["retries"] = 99
            state["cooldown"] = time.time() + 3600
            return
        offset = {
            OPEN: tdapi.THOST_FTDC_OF_Open,
            CLOSE: tdapi.THOST_FTDC_OF_Close,
            FORCE_CLOSE: tdapi.THOST_FTDC_OF_Close,
            CLOSE_TODAY: tdapi.THOST_FTDC_OF_CloseToday,
            CLOSE_YDAY: tdapi.THOST_FTDC_OF_CloseYesterday,
        }.get(state["offset"])
        if state["offset"] in (CLOSE, FORCE_CLOSE) and exchange in ("SHFE", "INE"):
            offset = tdapi.THOST_FTDC_OF_CloseToday
        hedge = {
            "\u6295\u673a": tdapi.THOST_FTDC_HF_Speculation,
            "\u5957\u5229": tdapi.THOST_FTDC_HF_Arbitrage,
            "\u5957\u4fdd": tdapi.THOST_FTDC_HF_Hedge,
        }.get(state["hedge"], tdapi.THOST_FTDC_HF_Speculation)
        if offset is None or qty < 1:
            log("skip %s, offset=%s qty=%s" % (instrument, state["offset"], qty))
            return
        ref, ret = self.trader.send(
            instrument, exchange, state["side"], offset, hedge, limit, qty
        )
        state["ref"] = ref
        state["placed"] = qty
        state["limit"] = limit
        state["replace"] = False
        state["phase"] = "sent" if ret == 0 else "rejected"
        if ret != 0:
            state["retries"] = state.get("retries", 0) + 1
            state["reject_price"] = limit
            state["reject_need"] = qty
            state["cooldown"] = time.time() + 2
            state["ref"] = None

    def _cancel(self, state, reason):
        if not state.get("ref"):
            return
        exchange = self.exchanges.get(state["instrument"], "")
        log("cancel follow %s ref=%s reason=%s" % (state["instrument"], state["ref"], reason))
        self.trader.cancel(state["ref"], state["instrument"], exchange)
        state["phase"] = "canceling"

    def _pull(self, state):
        if not state.get("ref"):
            return
        live = self.trader.snapshot(state["ref"])
        if live is None:
            return
        state["traded"] = int(state.get("banked") or 0) + int(live.get("traded") or 0)
        if state.get("offset") == OPEN and int(state.get("traded") or 0) > 0:
            self.remember_open(state.get("instrument"), state.get("side"))
        status = live.get("status")
        if status in (
            tdapi.THOST_FTDC_OST_AllTraded,
            tdapi.THOST_FTDC_OST_Canceled,
            tdapi.THOST_FTDC_OST_NoTradeNotQueueing,
            tdapi.THOST_FTDC_OST_PartTradedNotQueueing,
            "rejected",
        ):
            state["banked"] = state["traded"]
            state["ref"] = None
            if status == "rejected" and not state.get("replace"):
                state["phase"] = "rejected"
                state["retries"] = state.get("retries", 0) + 1
                state["reject_price"] = state.get("limit")
                state["reject_need"] = state.get("placed")
                message = live.get("message") or ""
                if "\u4ea4\u6613\u65f6\u95f4" in message:
                    state["retries"] = 99
                    state["cooldown"] = time.time() + 3600
                    order = state.get("order")
                    if order:
                        self._baseline_order(order)
                else:
                    state["cooldown"] = time.time() + 2
                return
            if state.get("replace") and state["want"] > state["traded"]:
                limit = state.get("limit_next") or state.get("limit")
                need = state["want"] - state["traded"]
                state["phase"] = "idle"
                if limit:
                    self._insert(state, limit, need)
            else:
                state["phase"] = "done"
        elif status in (
            tdapi.THOST_FTDC_OST_NoTradeQueueing,
            tdapi.THOST_FTDC_OST_PartTradedQueueing,
        ):
            state["phase"] = "working"

    def sync(self):
        return
        for state in list(self.followed.values()):
            self._pull(state)

    def heartbeat(self):
        working = sum(1 for state in self.followed.values() if state.get("phase") in ("sent", "working", "canceling"))
        sample = ""
        if self.query_samples:
            ordered = sorted(self.query_samples)
            sample = " query_ms=%s" % ordered[len(ordered) // 2]
        log(
            "alive followed=%s working=%s poll_ms=%.1f%s"
            % (len(self.followed), working, self.last_poll_ms, sample)
        )


_copy_fail_until = {}


def copy_source_names():
    try:
        import mirror_lots
        names = [name for name in mirror_lots.load_config()["sources"] if name not in ("rx000", "rx222")]
    except Exception:
        log("copy source list not read")
        log(traceback.format_exc())
        return ["rx388", "rx391", "rx313"]
    return names or ["rx388", "rx391", "rx313"]


def ensure_copy_books(books, exchanges, ticks, module):
    """Start a book for every saved source. Existing books are left alone."""
    have = {book.source for book in books}
    now = time.time()
    for name in copy_source_names():
        if name in have or _copy_fail_until.get(name, 0) > now:
            continue
        try:
            if name == "rx388":
                books.append(module.Strategy(exchanges, ticks=ticks))
                log("rx388 follow loaded. rx222 copies rx388 fills from 21:00, one second after they trade. A spread is copied when follow-SP is on, and it is not delayed unless SP delay is on. Pending orders are not copied. rx222 does not copy rx000")
            else:
                books.append(module.strategy_for(exchanges, name, time.time(), ticks=ticks))
                log("%s follow loaded. rx222 copies new fills one second after they trade, same rules as rx388. A spread is copied when follow-SP is on, and it is not delayed unless SP delay is on. Pending orders are not copied. The current book is the baseline" % name)
            have.add(name)
        except Exception:
            _copy_fail_until[name] = now + 30
            log("%s follow not loaded" % name)
            log(traceback.format_exc())


def main():
    sell = better_price(SELL, 93880, 10)
    buy = better_price(BUY, 15425, 5)
    if sell != 93910 or buy != 15410:
        raise SystemExit("price check failed sell=%s buy=%s" % (sell, buy))
    if market_close_price(SELL, 15545, 15550, 5) != 15545:
        raise SystemExit("close sell must hit the bid")
    if market_close_price(BUY, 15545, 15550, 5) != 15550:
        raise SystemExit("close buy must lift the ask")
    if market_close_price(SELL, 0, 15550, 5) is not None or market_close_price(BUY, 15545, 0, 5) is not None:
        raise SystemExit("close must not invent a price without the opposite quote")
    if not close_still_crossing(SELL, 15545, 15545, 15550) or close_still_crossing(SELL, 15575, 15545, 15550):
        raise SystemExit("close chase check failed")
    if not ticks_better(BUY, 15425, 15410, 5) or ticks_better(BUY, 15425, 15415, 5):
        raise SystemExit("spread buy check failed")
    if not ticks_better(SELL, 93880, 93910, 10) or ticks_better(SELL, 93880, 93900, 10):
        raise SystemExit("spread sell check failed")
    if (
        order_side("0") != "buy"
        or order_side("1") != "sell"
        or order_side("buy") != "buy"
        or order_side("sell") != "sell"
        or order_side(BUY) != "buy"
        or order_side(SELL) != "sell"
        or order_side("") != ""
    ):
        raise SystemExit("side map check failed")
    if seconds_apart(clock_seconds("14:22:57"), clock_seconds("14:23:00")) != 3:
        raise SystemExit("pair window check failed")
    thursday = time.struct_time((2026, 12, 10, 15, 38, 0, 3, 344, 0))
    if in_session("rb2701", thursday) or in_session("cu2701", thursday):
        raise SystemExit("session check failed: afternoon")
    if not in_session("rb2701", time.struct_time((2026, 12, 10, 14, 30, 0, 3, 344, 0))):
        raise SystemExit("session check failed: day")
    if not in_session("rb2701", time.struct_time((2026, 12, 10, 21, 30, 0, 3, 344, 0))):
        raise SystemExit("session check failed: rb night")
    if in_session("rb2701", time.struct_time((2026, 12, 10, 23, 30, 0, 3, 344, 0))):
        raise SystemExit("session check failed: rb after 23:00")
    if not in_session("cu2701", time.struct_time((2026, 12, 10, 23, 30, 0, 3, 344, 0))):
        raise SystemExit("session check failed: cu night")
    friday_night = time.struct_time((2026, 12, 11, 21, 30, 0, 4, 345, 0))
    if not in_session("pb2701", friday_night) or not in_session("rb2701", friday_night):
        raise SystemExit("session check failed: friday night")
    if not in_session("pb2701", time.struct_time((2026, 12, 12, 0, 30, 0, 5, 346, 0))):
        raise SystemExit("session check failed: friday night after midnight")
    if in_session("rb2701", time.struct_time((2026, 12, 12, 0, 30, 0, 5, 346, 0))):
        raise SystemExit("session check failed: rb saturday morning")
    if in_session("pb2701", time.struct_time((2026, 12, 13, 21, 30, 0, 6, 347, 0))):
        raise SystemExit("session check failed: sunday night")
    old = {"instrument": "rb2701", "side": BUY, "offset": OPEN, "price": 3051, "original": 1, "when": "14:22:56"}
    ghost = {"instrument": "rb2701", "side": BUY, "offset": OPEN, "price": 3051, "original": 1, "when": "14:22:57"}
    later = {"instrument": "rb2701", "side": BUY, "offset": OPEN, "price": 3051, "original": 1, "when": "21:05:00"}
    if order_shape(old) != order_shape(ghost) or order_shape(old) != order_shape(later):
        raise SystemExit("shape check failed")
    if seconds_apart(clock_seconds(old["when"]), clock_seconds(ghost["when"])) > 2:
        raise SystemExit("old-order match check failed")
    if seconds_apart(clock_seconds(old["when"]), clock_seconds(later["when"])) <= 2:
        raise SystemExit("new-order match check failed")
    log("price check sell 93880+3ticks=%s buy 15425-3ticks=%s" % (sell, buy))
    cfg = load_config(CONFIG_PATH)
    if cfg["userid"] != "rx222" or not cfg["password"] or not cfg["trade_front"]:
        raise SystemExit("rx222 trade config is incomplete")
    user, password = load_login(LOGIN_FILE)
    log("follow %s with %s front=%s" % (ACCOUNT, cfg["userid"], cfg["trade_front"]))
    log("risk user=%s" % user)
    ticks, exchanges = load_contracts()
    log("contracts ticks=%s exchanges=%s" % (len(ticks), len(exchanges)))
    os.makedirs(FLOW_DIR, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(FLOW_DIR + os.sep)
    trader = Trader(api, cfg)
    api.RegisterSpi(trader)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.SubscribePublicTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    client = RiskClient()
    try:
        ui_deadline = time.time() + 3 * 60 * 60
        while True:
            try:
                client.start(user, password)
                break
            except SystemExit as exc:
                if time.time() >= ui_deadline:
                    raise
                log("risk client not ready (%s), retrying" % exc)
                time.sleep(30)
        logged_in = False
        give_up = time.time() + 3 * 60 * 60
        while time.time() < give_up:
            if trader.logged_in.wait(20) and not trader.login_error:
                logged_in = True
                break
            reason = trader.login_error or "timeout"
            if "未初始化" not in reason and not reason.startswith("disconnected") and reason != "timeout":
                raise SystemExit(reason)
            log("rx222 login not ready (%s), retrying" % reason)
            trader.request_login()
        if not logged_in:
            raise SystemExit(trader.login_error or "rx222 login timed out")
        trader.confirm()
        if not trader.settlement_ok.wait(15) or trader.login_error:
            raise SystemExit(trader.login_error or "settlement confirm timed out")
        book = MemoryBook(client.pid)
        md_flow = os.path.join(ROOT, "flow_follow_md")
        os.makedirs(md_flow, exist_ok=True)
        md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
        quotes = Quotes(md, cfg)
        md.RegisterSpi(quotes)
        md.RegisterFront(MD_FRONT)
        md.Init()
        follower = Follower(trader, ticks, exchanges, quotes)
        deadline = time.time() + 40
        first = None
        trades, orders = {}, {}
        while time.time() < deadline:
            trades, orders = book.poll()
            snaps = client.logbook.poll()
            if snaps:
                first = snaps[-1]
                break
            time.sleep(0.2)
        follower.baseline_memory(trades, orders)
        if first is not None:
            follower.baseline_orders(first)
        else:
            log("order query did not return before arm; the first snapshot will be the baseline")
        follower.arm_until = time.time() + 2
        follower.armed = True
        held = ", ".join(
            "%s %s" % (name, "+".join(side_en(side) for side in sorted(sides)))
            for name, sides in sorted(follower.opened.items())
        ) or "none"
        preference = preference_ticks()
        log(
            "ARMED %s -> %s. rx222 does not copy rx000. Existing rx000 orders are only a baseline. Held: %s"
            % (ACCOUNT, cfg["userid"], held)
        )
        rx_books = []
        extra_turn = 0
        try:
            import follow_rx388
        except Exception:
            follow_rx388 = None
            log("account follow module not loaded")
            log(traceback.format_exc())
        if follow_rx388 is not None:
            ensure_copy_books(rx_books, exchanges, ticks, follow_rx388)
        next_sources = time.time() + 1
        query_out = False
        click_at = 0.0
        next_beat = time.time() + 30
        while True:
            if not client.alive():
                log("risk client exited")
                return 1
            started = time.perf_counter()
            try:
                trades, orders = book.poll()
            except Exception:
                log(traceback.format_exc())
                time.sleep(0.2)
                continue
            follower.last_poll_ms = (time.perf_counter() - started) * 1000
            if not follower.need_order_baseline:
                for order in orders.values():
                    follower.apply(order, "memory")
                follower.apply_trades(trades)
            for snap in client.logbook.poll():
                if follower.need_order_baseline:
                    follower.baseline_orders(snap)
                    query_out = False
                    continue
                if click_at:
                    elapsed = (time.perf_counter() - click_at) * 1000
                    follower.last_query_ms = elapsed
                    follower.query_samples = (follower.query_samples + [elapsed])[-20:]
                    log("order query %.0fms rows=%s" % (elapsed, len(snap)))
                follower.note_snapshot(snap)
                query_out = False
            follower.sync()
            follower.link_pairs()
            follower.drive_spreads()
            follower.rescue_pairs()
            if follow_rx388 is not None and time.time() >= next_sources:
                next_sources = time.time() + 1
                try:
                    ensure_copy_books(rx_books, exchanges, ticks, follow_rx388)
                except Exception:
                    log(traceback.format_exc())
            hold = False
            if rx_books and not follower.need_order_baseline and time.time() >= follower.arm_until:
                try:
                    hold, extra_turn = follow_rx388.tick_books(
                        rx_books, extra_turn, client, trader, query_out, time.time()
                    )
                except Exception:
                    log(traceback.format_exc())
                    hold = False
                    try:
                        client.set_account(ACCOUNT, query=False)
                    except Exception:
                        log(traceback.format_exc())
            if not query_out and not hold:
                client.click_orders()
                query_out = True
                click_at = time.perf_counter()
            elif not hold and click_at and time.perf_counter() - click_at > 8:
                log("order query still waiting, clicking again")
                query_out = False
            if time.time() >= next_beat:
                follower.heartbeat()
                next_beat = time.time() + 30
            time.sleep(0.02)
    except SystemExit:
        raise
    except Exception:
        log(traceback.format_exc())
        return 1
    finally:
        password = ""
        cfg["password"] = ""


if __name__ == "__main__":
    sys.exit(main() or 0)
