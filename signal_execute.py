# -*- coding: utf-8 -*-
"""Send one open or one close for a signal the desk already accepted.

The process logs in during the minute before the clock. From 21:00 to 21:01
both legs are priced through the live book: a buy is the ask plus one tick,
a sell is the bid minus one tick. An order that has not filled in 3 seconds
is cancelled and sent again at the new book. One leg may fill before the
other. At 21:01, if either leg is still short of its target, the working
orders are cancelled and any fills are closed. After 21:01 a new open is
not sent. A close still goes out at 14:55.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi

from query_balance import decode_text, load_config, rsp_message
import signal_rules as rules

HERE = Path(__file__).resolve().parent


def _result(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _market_front(path: Path) -> str:
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        text = raw.decode("utf-8", "replace")
    section = ""
    for line in text.splitlines():
        if "行情地址" in line:
            section = "md"
            continue
        if "交易地址" in line:
            section = "trade"
            continue
        if section != "md":
            continue
        found = re.search(r"(\d+\.\d+\.\d+\.\d+)\s*[:：]\s*(\d+)", line)
        if found:
            return "tcp://%s:%s" % (found.group(1), found.group(2))
    return ""


def _price(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number > 1e100 or number <= 0:
        return 0.0
    return number


class Session(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.lock = threading.Lock()
        self.logged_in = threading.Event()
        self.settlement_ok = threading.Event()
        self.position_event = threading.Event()
        self.login_error = ""
        self.request_id = 0
        self.order_ref = 1000
        self.front_id = 0
        self.session_id = 0
        self.orders = {}
        self.positions = []

    def next_id(self) -> int:
        self.request_id += 1
        return self.request_id

    def next_ref(self) -> str:
        self.order_ref += 1
        return str(self.order_ref)

    def OnFrontConnected(self):
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.AppID = self.cfg["appid"]
        req.AuthCode = self.cfg["auth_code"]
        self.api.ReqAuthenticate(req, self.next_id())

    def OnFrontDisconnected(self, reason):
        self.login_error = "交易前置断开 %s" % reason
        self.logged_in.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "认证失败 %s %s" % (error_id, message)
            self.logged_in.set()
            return
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        self.api.ReqUserLogin(req, self.next_id())

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "登录失败 %s %s" % (error_id, message)
            self.logged_in.set()
            return
        self.front_id = int(field.FrontID)
        self.session_id = int(field.SessionID)
        try:
            self.order_ref = int(decode_text(field.MaxOrderRef) or "1000")
        except ValueError:
            self.order_ref = 1000
        self.logged_in.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "结算确认失败 %s %s" % (error_id, message)
        self.settlement_ok.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef) if order is not None else ""
        self._mark(ref, status="rejected", message="%s %s" % (error_id, message))

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef) if order is not None else ""
        self._mark(ref, status="rejected", message="%s %s" % (error_id, message))

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef)
        self._mark(
            ref,
            status=decode_text(order.OrderStatus),
            traded=int(order.VolumeTraded),
            message=decode_text(order.StatusMsg),
        )

    def OnRtnTrade(self, trade):
        return

    def OnRspOrderAction(self, action, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id == 0 or action is None:
            return
        ref = decode_text(action.OrderRef)
        self._mark(ref, message="撤单 %s %s" % (error_id, message))

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id == 0 and position is not None and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            if direction == tdapi.THOST_FTDC_PD_Long:
                name = "long"
            elif direction == tdapi.THOST_FTDC_PD_Short:
                name = "short"
            else:
                name = direction
            hedge = decode_text(position.HedgeFlag)
            item = {
                "instrument": decode_text(position.InstrumentID).lower(),
                "direction": name,
                "position": int(position.Position),
                "today": int(position.TodayPosition),
                "hedge": hedge,
            }
            with self.lock:
                self.positions.append(item)
        if is_last:
            self.position_event.set()
        if error_id != 0:
            self.login_error = self.login_error or ("持仓查询失败 %s %s" % (error_id, message))

    def _mark(self, ref, status=None, traded=None, message=None):
        with self.lock:
            order = self.orders.get(ref)
            if order is None:
                return
            if status:
                order["status"] = status
            if traded is not None:
                order["traded"] = int(traded)
            if message:
                order["message"] = message

    def confirm(self) -> None:
        time.sleep(0.4)
        req = tdapi.CThostFtdcSettlementInfoConfirmField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        self.api.ReqSettlementInfoConfirm(req, self.next_id())

    def query_positions(self) -> list[dict]:
        time.sleep(1.0)
        self.position_event.clear()
        with self.lock:
            self.positions.clear()
        req = tdapi.CThostFtdcQryInvestorPositionField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        ret = self.api.ReqQryInvestorPosition(req, self.next_id())
        if ret != 0 or not self.position_event.wait(8):
            raise RuntimeError("持仓查询没有返回")
        if self.login_error:
            raise RuntimeError(self.login_error)
        with self.lock:
            rows = list(self.positions)
        return [row for row in rows if row.get("hedge") in ("", "1", tdapi.THOST_FTDC_HF_Speculation)]

    def send(self, instrument, side, offset, price, volume) -> str:
        ref = self.next_ref()
        with self.lock:
            self.orders[ref] = {
                "instrument": instrument,
                "side": side,
                "offset": offset,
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
        req.ExchangeID = "SHFE"
        req.OrderRef = ref
        req.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
        req.Direction = tdapi.THOST_FTDC_D_Buy if side == "buy" else tdapi.THOST_FTDC_D_Sell
        req.CombOffsetFlag = offset
        req.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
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
        if ret != 0:
            self._mark(ref, status="rejected", message="ret=%s" % ret)
        return ref

    def cancel(self, ref: str) -> None:
        with self.lock:
            order = self.orders.get(ref)
        if order is None:
            return
        req = tdapi.CThostFtdcInputOrderActionField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.OrderRef = ref
        req.FrontID = self.front_id
        req.SessionID = self.session_id
        req.InstrumentID = order["instrument"]
        req.ExchangeID = "SHFE"
        req.ActionFlag = tdapi.THOST_FTDC_AF_Delete
        self.api.ReqOrderAction(req, self.next_id())

    def snapshot(self, ref: str) -> dict | None:
        with self.lock:
            order = self.orders.get(ref)
            return dict(order) if order else None

    def traded(self, ref: str) -> int:
        order = self.snapshot(ref)
        return 0 if order is None else int(order.get("traded") or 0)

    def finished(self, ref: str) -> bool:
        order = self.snapshot(ref)
        if order is None:
            return True
        return order.get("status") in (
            tdapi.THOST_FTDC_OST_AllTraded,
            tdapi.THOST_FTDC_OST_Canceled,
            tdapi.THOST_FTDC_OST_NoTradeNotQueueing,
            tdapi.THOST_FTDC_OST_PartTradedNotQueueing,
            "rejected",
        )

    def wait_refs(self, refs: list[str], seconds: float) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if refs and all(self.finished(ref) for ref in refs):
                return
            time.sleep(0.05)


class Feed(mdapi.CThostFtdcMdSpi):
    def __init__(self, api, cfg, instruments):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.instruments = instruments
        self.logged_in = threading.Event()
        self.error = ""
        self.lock = threading.Lock()
        self.quotes = {}

    def OnFrontConnected(self):
        req = mdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        self.api.ReqUserLogin(req, 1)

    def OnFrontDisconnected(self, reason):
        self.error = "行情断开 %s" % reason
        self.logged_in.set()

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        message = "" if info is None else decode_text(info.ErrorMsg)
        if error_id != 0:
            self.error = "行情登录失败 %s %s" % (error_id, message)
            self.logged_in.set()
            return
        encoded = [item.encode("ascii") for item in self.instruments]
        self.api.SubscribeMarketData(encoded, len(encoded))
        self.logged_in.set()

    def OnRtnDepthMarketData(self, data):
        if data is None:
            return
        quote = {
            "instrument": decode_text(data.InstrumentID).lower(),
            "last": _price(data.LastPrice),
            "bid": _price(data.BidPrice1),
            "ask": _price(data.AskPrice1),
        }
        with self.lock:
            self.quotes[quote["instrument"]] = quote

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.quotes)


def _held(rows: list[dict], instrument: str, direction: str) -> int:
    total = 0
    today = 0
    for row in rows:
        if row["instrument"] != instrument or row["direction"] != direction:
            continue
        total += int(row["position"])
        today += int(row["today"])
    if today > 0:
        return today
    return total


def _cancelled(path: Path) -> bool:
    return path.exists()


def _wait_until(moment: datetime, cancel: Path) -> bool:
    while datetime.now() < moment:
        if _cancelled(cancel):
            return False
        time.sleep(0.05)
    return not _cancelled(cancel)


def _quote_ready(feed: Feed, instrument: str) -> dict | None:
    quote = feed.snapshot().get(instrument)
    if quote is None:
        return None
    if quote["bid"] or quote["ask"] or quote["last"]:
        return quote
    return None


def _record(session: Session, ref: str) -> dict:
    order = session.snapshot(ref) or {}
    return {
        "instrument": order.get("instrument", ""),
        "side": order.get("side", ""),
        "offset": "open" if order.get("offset") == tdapi.THOST_FTDC_OF_Open else "close-today",
        "lots": order.get("volume", 0),
        "price": order.get("price", 0),
        "traded": order.get("traded", 0),
        "message": order.get("message", ""),
    }


def _fire_pair(session: Session, plans: list[dict], offset) -> list[str]:
    refs = []
    for plan in plans:
        ref = session.send(plan["instrument"], plan["side"], offset, plan["price"], plan["lots"])
        plan["ref"] = ref
        refs.append(ref)
    return refs


def _replace_once(session: Session, plans: list[dict], offset) -> None:
    """One more tick from the original touch, for whatever is still short."""
    again = []
    for plan in plans:
        left = int(plan["lots"]) - session.traded(plan["ref"])
        if left <= 0:
            continue
        price = rules.limit_price(plan["side"], plan["touch"], plan["tick"], 2)
        if price is None:
            continue
        again.append(
            {
                "instrument": plan["instrument"],
                "side": plan["side"],
                "lots": left,
                "price": price,
                "touch": plan["touch"],
                "tick": plan["tick"],
            }
        )
    if not again:
        return
    refs = _fire_pair(session, again, offset)
    session.wait_refs(refs, 3)
    for plan in again:
        if session.traded(plan["ref"]) < plan["lots"] and not session.finished(plan["ref"]):
            session.cancel(plan["ref"])
    session.wait_refs([plan["ref"] for plan in again], 2)
    for plan in plans:
        extra = 0
        for item in again:
            if item["instrument"] == plan["instrument"] and item["side"] == plan["side"]:
                extra += session.traded(item["ref"])
        plan["filled"] = session.traded(plan["ref"]) + extra


def _filled(session: Session, plans: list[dict]) -> None:
    for plan in plans:
        if "filled" not in plan:
            plan["filled"] = session.traded(plan["ref"])


def _flatten(session: Session, plan: dict, feed: Feed, qty: int | None = None) -> str:
    if qty is None:
        qty = int(plan.get("filled") or 0)
    qty = int(qty)
    if qty <= 0:
        return ""
    side = "sell" if plan["side"] == "buy" else "buy"
    quote = _quote_ready(feed, plan["instrument"])
    if quote is None:
        return "%s 有成交但没有行情，单腿还在" % plan["instrument"]
    price = rules.market_price(side, quote["bid"], quote["ask"], plan["tick"])
    if price is None:
        return "%s 平不掉，没有对手价" % plan["instrument"]
    ref = session.send(plan["instrument"], side, tdapi.THOST_FTDC_OF_CloseToday, price, qty)
    session.wait_refs([ref], 3)
    got = session.traded(ref)
    if got < qty and not session.finished(ref):
        session.cancel(ref)
        session.wait_refs([ref], 2)
        got = session.traded(ref)
        left = qty - got
        price2 = rules.limit_price(side, price, plan["tick"], 2) if left else None
        if left and price2 is not None:
            ref2 = session.send(plan["instrument"], side, tdapi.THOST_FTDC_OF_CloseToday, price2, left)
            session.wait_refs([ref2], 3)
            got += session.traded(ref2)
            if session.traded(ref2) < left and not session.finished(ref2):
                session.cancel(ref2)
    if got < qty:
        return "%s 单腿平掉 %s，还剩 %s，请立刻处理" % (plan["instrument"], got, qty - got)
    return "%s 单腿已平" % plan["instrument"]


# An open that has not filled by then is cancelled and sent at the new book.
OPEN_CHASE = 3.0


def _plan_filled(session: Session, plan: dict) -> int:
    return sum(session.traded(ref) for ref in plan.get("refs") or [])


def _live_open(session: Session, plan: dict) -> str | None:
    for ref in reversed(plan.get("refs") or []):
        if not session.finished(ref):
            return ref
    return None


def _refresh_fills(session: Session, plans: list[dict]) -> None:
    for plan in plans:
        plan["filled"] = _plan_filled(session, plan)


def _stop_opens(session: Session, plans: list[dict]) -> None:
    refs = []
    for plan in plans:
        live = _live_open(session, plan)
        if live is None:
            continue
        session.cancel(live)
        refs.append(live)
    if refs:
        session.wait_refs(refs, 2)


def _chase_opens(session: Session, plans: list[dict], feed: Feed, deadline: datetime, cancel: Path, sent: bool, sent_path: Path) -> bool:
    """Cancel a resting open and send the remainder at the current book."""
    for plan in plans:
        if _cancelled(cancel) or datetime.now() > deadline:
            break
        filled = _plan_filled(session, plan)
        plan["filled"] = filled
        left = int(plan["lots"]) - filled
        if left <= 0:
            continue
        live = _live_open(session, plan)
        if live is not None:
            session.cancel(live)
            session.wait_refs([live], 2)
            if not session.finished(live):
                continue
            filled = _plan_filled(session, plan)
            plan["filled"] = filled
            left = int(plan["lots"]) - filled
            if left <= 0 or datetime.now() > deadline or _cancelled(cancel):
                continue
        quote = _quote_ready(feed, plan["instrument"])
        price = None
        if quote is not None:
            price = rules.open_limit(plan["side"], quote["bid"], quote["ask"], plan["tick"])
        if price is None or left <= 0:
            continue
        if not sent:
            sent_path.write_text("sent", encoding="utf-8")
            sent = True
        ref = session.send(plan["instrument"], plan["side"], tdapi.THOST_FTDC_OF_Open, price, left)
        plan.setdefault("refs", []).append(ref)
        plan["ref"] = ref
    return sent


def _finish_open(session: Session, plans: list[dict], feed: Feed) -> str:
    """Keep the pair when both targets are filled. Otherwise flatten every fill."""
    complete = all(int(plan["filled"]) >= int(plan["lots"]) for plan in plans)
    notes = []
    if not complete:
        notes.append("到 21:01 未建满，撤单平仓")
        for plan in plans:
            filled = int(plan["filled"])
            plan["kept"] = 0
            if filled <= 0:
                continue
            note = _flatten(session, plan, feed, filled)
            if note.endswith("单腿已平"):
                note = "%s 平掉 %s 手" % (plan["instrument"], filled)
            elif note:
                plan["kept"] = filled
            if note:
                notes.append(note)
    else:
        for plan in plans:
            plan["kept"] = int(plan["filled"])
    bits = []
    for plan in plans:
        side = "买" if plan["side"] == "buy" else "卖"
        bits.append("%s %s %s 手，成 %s" % (side, plan["instrument"], plan["lots"], plan["filled"]))
    bits.extend(notes)
    return "；".join(bit for bit in bits if bit)


def _targets_met(plans: list[dict]) -> bool:
    return all(int(plan["filled"]) >= int(plan["lots"]) for plan in plans)


def _work_open(session: Session, plans: list[dict], feed: Feed, deadline: datetime, cancel: Path, sent_path: Path) -> tuple[str, bool]:
    """Chase both legs until 21:01. A few seconds on one leg is left in place."""
    sent = False
    while datetime.now() <= deadline and not _cancelled(cancel):
        _refresh_fills(session, plans)
        if _targets_met(plans):
            break
        sent = _chase_opens(session, plans, feed, deadline, cancel, sent, sent_path)
        slice_end = time.time() + OPEN_CHASE
        while time.time() < slice_end and datetime.now() <= deadline and not _cancelled(cancel):
            _refresh_fills(session, plans)
            if _targets_met(plans):
                break
            time.sleep(0.05)
        if _targets_met(plans):
            break
    _stop_opens(session, plans)
    _refresh_fills(session, plans)
    if not sent:
        return "21:01 前没有可成交的盘口，未开仓", False
    return _finish_open(session, plans, feed), True


def _manage_close(session: Session, plans: list[dict]) -> str:
    refs = [plan["ref"] for plan in plans]
    session.wait_refs(refs, 3)
    for plan in plans:
        if session.traded(plan["ref"]) < plan["lots"] and not session.finished(plan["ref"]):
            session.cancel(plan["ref"])
    session.wait_refs(refs, 2)
    _filled(session, plans)
    if any(plan["filled"] < plan["lots"] for plan in plans):
        _replace_once(session, plans, tdapi.THOST_FTDC_OF_CloseToday)
    bits = []
    ok = True
    for plan in plans:
        side = "买" if plan["side"] == "buy" else "卖"
        bits.append("平今 %s %s %s 手，成 %s" % (side, plan["instrument"], plan["lots"], plan["filled"]))
        if plan["filled"] < plan["lots"]:
            ok = False
    text = "；".join(bits)
    if not ok:
        text += "。还有没平完的，请在风控端核对"
    return text


def _plans_from_quotes(legs: list[dict], quotes: dict, immediate: bool = False) -> tuple[list[dict], str]:
    plans = []
    for leg in legs:
        quote = quotes.get(leg["instrument"])
        if quote is None:
            return [], "没有 %s 的行情，未报单" % leg["instrument"]
        if immediate:
            price = rules.market_price(leg["side"], quote["bid"], quote["ask"], leg["tick"])
            if price is None:
                return [], "%s 没有对手价，未平仓" % leg["instrument"]
            touch = price
        else:
            touch = rules.touch_price(leg["side"], quote["bid"], quote["ask"], quote["last"])
            price = rules.limit_price(leg["side"], touch, leg["tick"], 1)
            if price is None or not rules.limit_allowed(price, touch, leg["tick"]):
                return [], "%s 的价格越过 3 跳，未报单" % leg["instrument"]
        plans.append(
            {
                "instrument": leg["instrument"],
                "side": leg["side"],
                "lots": int(leg["lots"]),
                "tick": float(leg["tick"]),
                "touch": touch,
                "price": price,
            }
        )
    return plans, ""


def _open_legs(signal: dict) -> list[dict]:
    return [
        {
            "instrument": signal["long"]["instrument"],
            "side": "buy",
            "lots": signal["long"]["lots"],
            "tick": signal["long"]["tick"],
        },
        {
            "instrument": signal["short"]["instrument"],
            "side": "sell",
            "lots": signal["short"]["lots"],
            "tick": signal["short"]["tick"],
        },
    ]


def _close_legs(signal: dict, positions: list[dict]) -> tuple[list[dict], str]:
    legs = []
    notes = []
    for key, direction, side in (("long", "long", "sell"), ("short", "short", "buy")):
        leg = signal[key]
        instrument = leg["instrument"]
        qty = _held(positions, instrument, direction)
        other = "short" if direction == "long" else "long"
        backwards = _held(positions, instrument, other)
        if backwards and qty == 0:
            notes.append("%s 方向和信号相反，没动" % leg["display"])
            continue
        use = min(qty, int(leg["lots"]))
        if use <= 0:
            continue
        legs.append(
            {
                "instrument": instrument,
                "side": side,
                "lots": use,
                "tick": leg["tick"],
            }
        )
    note = "；".join(notes)
    return legs, note


def _describe(session: Session) -> list[dict]:
    with session.lock:
        refs = list(session.orders)
    return [_record(session, ref) for ref in refs]


def execute(job: dict) -> dict:
    account = job["account"]
    action = job["action"]
    signal = job["signal"]
    cancel = Path(job["cancel"])
    sent_path = Path(job["sent"])
    config_path = Path(job["config"])
    open_at = rules.parse_when(signal["open_at"])
    close_at = rules.parse_when(signal["close_at"])
    trade_date = datetime.strptime(signal["trade_date"], "%Y-%m-%d").date()
    fresh_open, fresh_close = rules.schedule_for(trade_date)
    if fresh_open != open_at or fresh_close != close_at:
        return {"ok": False, "sent": False, "detail": "信号时间和交易日对不上，未报单"}
    if action not in ("open", "close"):
        return {"ok": False, "sent": False, "detail": "不知道要开还是平"}
    cfg = load_config(str(config_path))
    if cfg.get("userid") != account or not cfg.get("password") or not cfg.get("trade_front"):
        return {"ok": False, "sent": False, "detail": "%s 的交易配置不完整，未报单" % account}
    front = _market_front(config_path)
    if not front:
        return {"ok": False, "sent": False, "detail": "没有行情地址，未报单"}

    flow = HERE / "runtime" / "flow" / account
    td_flow = flow / "td"
    md_flow = flow / "md"
    td_flow.mkdir(parents=True, exist_ok=True)
    md_flow.mkdir(parents=True, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(str(td_flow) + os.sep)
    session = Session(api, cfg)
    api.RegisterSpi(session)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.SubscribePublicTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    instruments = [signal["long"]["instrument"], signal["short"]["instrument"]]
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(str(md_flow) + os.sep)
    feed = Feed(md, cfg, instruments)
    md.RegisterSpi(feed)
    md.RegisterFront(front)
    md.Init()

    if not session.logged_in.wait(20) or session.login_error:
        return {"ok": False, "sent": False, "detail": session.login_error or "登录超时，未报单"}
    session.confirm()
    if not session.settlement_ok.wait(15) or session.login_error:
        return {"ok": False, "sent": False, "detail": session.login_error or "结算确认超时，未报单"}
    if not feed.logged_in.wait(15) or feed.error:
        return {"ok": False, "sent": False, "detail": feed.error or "行情登录超时，未报单"}
    try:
        positions = session.query_positions()
    except RuntimeError as exc:
        return {"ok": False, "sent": False, "detail": "%s，未报单" % exc}

    if action == "open":
        long_have = _held(positions, signal["long"]["instrument"], "long")
        short_have = _held(positions, signal["short"]["instrument"], "short")
        long_lots = int(signal["long"]["lots"])
        short_lots = int(signal["short"]["lots"])
        if long_have >= long_lots and short_have >= short_lots:
            return {"ok": True, "sent": False, "already": True, "finished": True, "detail": "这对仓已经在，不再开仓", "orders": []}
        if long_have or short_have:
            return {
                "ok": False,
                "sent": False,
                "finished": True,
                "skip_close": True,
                "detail": "持仓和信号不一致，不追加开仓，也不会自动平",
                "orders": [],
            }
        if not _wait_until(open_at, cancel):
            return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下"}
        if _cancelled(cancel):
            return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下"}
        quotes = None
        got_at = None
        deadline = open_at + rules.OPEN_LATE
        while datetime.now() <= deadline:
            if _cancelled(cancel):
                return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下"}
            got = {item: _quote_ready(feed, item) for item in instruments}
            if all(got.values()):
                quotes = got
                got_at = datetime.now()
                break
            time.sleep(0.02)
        if (
            quotes is None
            or got_at is None
            or not rules.initial_open_allowed(got_at, open_at)
            or not rules.initial_open_allowed(datetime.now(), open_at)
        ):
            return {"ok": False, "sent": False, "finished": True, "detail": "21:01 前没有两腿行情，未开仓", "orders": []}
        plans = []
        for leg in _open_legs(signal):
            plans.append(
                {
                    "instrument": leg["instrument"],
                    "side": leg["side"],
                    "lots": int(leg["lots"]),
                    "tick": float(leg["tick"]),
                    "refs": [],
                    "filled": 0,
                    "kept": 0,
                }
            )
        detail, sent = _work_open(session, plans, feed, deadline, cancel, sent_path)
        if not sent:
            if _cancelled(cancel):
                return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下", "orders": []}
            return {"ok": False, "sent": False, "finished": True, "detail": detail, "orders": []}
        orders = _describe(session)
        held = all(int(plan["kept"]) > 0 for plan in plans)
        stuck = any(word in detail for word in ("还剩", "单腿还在", "平不掉"))
        return {"ok": held and not stuck, "sent": True, "finished": True, "detail": detail, "orders": orders}

    legs, note = _close_legs(signal, positions)
    if not legs:
        detail = note or "这两腿没有可平的仓"
        return {"ok": True, "sent": False, "finished": True, "detail": detail, "orders": []}
    start = close_at - rules.CLOSE_EARLY
    if not _wait_until(start, cancel):
        return {"ok": True, "sent": False, "cancelled": True, "detail": "平仓前已停下"}
    quotes = None
    while datetime.now() <= close_at:
        if _cancelled(cancel):
            return {"ok": True, "sent": False, "cancelled": True, "detail": "平仓前已停下"}
        got = {item["instrument"]: _quote_ready(feed, item["instrument"]) for item in legs}
        if all(got.values()):
            quotes = got
            break
        time.sleep(0.02)
    now = datetime.now()
    if quotes is None or not rules.initial_close_allowed(now, close_at):
        return {"ok": False, "sent": False, "finished": True, "detail": "14:55 前没有行情，未平仓", "orders": []}
    plans, why = _plans_from_quotes(legs, quotes, immediate=True)
    if not plans:
        return {"ok": False, "sent": False, "finished": True, "detail": why, "orders": []}
    if not rules.initial_close_allowed(datetime.now(), close_at):
        return {"ok": False, "sent": False, "finished": True, "detail": "已过 14:55 平仓窗口，未平仓", "orders": []}
    sent_path.write_text("sent", encoding="utf-8")
    _fire_pair(session, plans, tdapi.THOST_FTDC_OF_CloseToday)
    detail = _manage_close(session, plans)
    if note:
        detail = note + "。" + detail
    orders = _describe(session)
    full = all(int(plan["filled"]) >= int(plan["lots"]) for plan in plans)
    return {"ok": full, "sent": True, "finished": True, "detail": detail, "orders": orders}


def main() -> int:
    job_path = ""
    if "--job" in sys.argv:
        job_path = sys.argv[sys.argv.index("--job") + 1]
    if not job_path:
        print("missing job", flush=True)
        return 2
    path = Path(job_path)
    job = json.loads(path.read_text(encoding="utf-8"))
    result_path = Path(job["result"])
    try:
        result = execute(job)
    except Exception as exc:
        result = {"ok": False, "sent": False, "detail": "报单过程出错：%s" % exc, "orders": []}
    _result(result_path, result)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
