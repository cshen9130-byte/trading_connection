# -*- coding: utf-8 -*-
"""Send one open or one close for a signal the desk already accepted.

The process logs in during the minute before the clock. From 21:00 to 21:01
both legs are priced through the live book: a buy is the ask plus one tick,
a sell is the bid minus one tick. An order that has not filled in 3 seconds
is cancelled and sent again at the new book. One leg may fill before the
other. At 21:01, if either leg is still short of its target, the working
orders are cancelled and any fills are closed. After 21:01 a new open is
not sent. Every close, including the 14:55 close and a 21:01 flatten of
an unfinished open, is a SHFE market IOC with a protection price. If that
market order is rejected, the same close retries as a five-level IOC. The
14:55 close keeps retrying until the legs are flat or 15:00. Tonight the
same open login starts the leftover SN2702 close at 21:00 together with
the ZN/PB open, so both can trade at once on one account.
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
# SHFE futures market orders cannot exceed 60 lots. Limit opens can.
MARKET_MAX_LOTS = 60
# Today's missed SN close is still open. Tonight's ZN/PB open uses the same
# account login, so this worker closes that leftover short in parallel from 21:00.
LEFTOVER_SN_DATE = "2026-12-23"
LEFTOVER_SN = "sn2702"
LEFTOVER_SN_TICK = 10.0
LEFTOVER_SN_CAP = {"rx000": 8, "rc20": 6}
LEFTOVER_SN_STOP = datetime(2026, 12, 23, 1, 0, 0)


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
        self.api_lock = threading.RLock()
        self.query_lock = threading.Lock()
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
        with self.api_lock:
            self.request_id += 1
            return self.request_id

    def next_ref(self) -> str:
        with self.api_lock:
            self.order_ref += 1
            return str(self.order_ref)

    def OnFrontConnected(self):
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.AppID = self.cfg["appid"]
        req.AuthCode = self.cfg["auth_code"]
        with self.api_lock:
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
        with self.api_lock:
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
                "yd": int(position.YdPosition),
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
        with self.api_lock:
            self.api.ReqSettlementInfoConfirm(req, self.next_id())

    def query_positions(self) -> list[dict]:
        with self.query_lock:
            time.sleep(1.0)
            self.position_event.clear()
            with self.lock:
                self.positions.clear()
            req = tdapi.CThostFtdcQryInvestorPositionField()
            req.BrokerID = self.cfg["broker_id"]
            req.InvestorID = self.cfg["userid"]
            with self.api_lock:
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
        with self.api_lock:
            ret = self.api.ReqOrderInsert(req, self.next_id())
        if ret != 0:
            self._mark(ref, status="rejected", message="ret=%s" % ret)
        return ref

    def send_close_ioc(self, instrument, side, offset, volume, style="market", protect=0.0) -> str:
        """Close with SHFE market IOC, or five-level IOC if market is rejected."""
        if offset == tdapi.THOST_FTDC_OF_Open:
            raise RuntimeError("close refused an open offset")
        ref = self.next_ref()
        price_type = tdapi.THOST_FTDC_OPT_AnyPrice if style == "market" else tdapi.THOST_FTDC_OPT_FiveLevelPrice
        limit_price = float(protect) if style == "market" else 0.0
        with self.lock:
            self.orders[ref] = {
                "instrument": instrument,
                "side": side,
                "offset": offset,
                "price": limit_price,
                "volume": int(volume),
                "status": "sending",
                "traded": 0,
                "message": "",
                "style": style,
            }
        req = tdapi.CThostFtdcInputOrderField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.InstrumentID = instrument
        req.ExchangeID = "SHFE"
        req.OrderRef = ref
        req.OrderPriceType = price_type
        req.Direction = tdapi.THOST_FTDC_D_Buy if side == "buy" else tdapi.THOST_FTDC_D_Sell
        req.CombOffsetFlag = offset
        req.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
        req.LimitPrice = limit_price
        req.VolumeTotalOriginal = int(volume)
        req.TimeCondition = tdapi.THOST_FTDC_TC_IOC
        req.VolumeCondition = tdapi.THOST_FTDC_VC_AV
        req.MinVolume = 1
        req.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
        req.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
        req.IsAutoSuspend = 0
        req.UserForceClose = 0
        with self.api_lock:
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
        with self.api_lock:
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
            "upper": _price(data.UpperLimitPrice),
            "lower": _price(data.LowerLimitPrice),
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


def _held_split(rows: list[dict], instrument: str, direction: str) -> tuple[int, int, int]:
    total = 0
    today = 0
    yd = 0
    for row in rows:
        if row["instrument"] != instrument or row["direction"] != direction:
            continue
        total += int(row["position"])
        today += int(row.get("today") or 0)
        yd += int(row.get("yd") or 0)
    if today == 0 and yd == 0 and total > 0:
        today = total
    return today, yd, total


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
        "offset": (
            "open"
            if order.get("offset") == tdapi.THOST_FTDC_OF_Open
            else "close-yesterday"
            if order.get("offset") == tdapi.THOST_FTDC_OF_CloseYesterday
            else "close-today"
        ),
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
    """Close a partial open with market IOC. Five-level IOC only if market is rejected."""
    if qty is None:
        qty = int(plan.get("filled") or 0)
    left = int(qty)
    if left <= 0:
        return ""
    side = "sell" if plan["side"] == "buy" else "buy"
    style = "market"
    got = 0
    deadline = time.time() + 20
    while left > 0 and time.time() < deadline:
        quote = feed.snapshot().get(plan["instrument"])
        protect = 0.0
        if style == "market":
            price = _protect_price(side, quote, float(plan["tick"]))
            if price is None:
                if time.time() + 3 >= deadline:
                    style = "five"
                time.sleep(0.2)
                continue
            protect = price
        ref = session.send_close_ioc(
            plan["instrument"],
            side,
            tdapi.THOST_FTDC_OF_CloseToday,
            min(left, MARKET_MAX_LOTS),
            style,
            protect,
        )
        session.wait_refs([ref], 1)
        if style == "market" and _market_rejected(session, [ref]):
            style = "five"
            continue
        filled = session.traded(ref)
        got += filled
        left -= filled
        if left > 0:
            time.sleep(0.5)
    if left > 0:
        return "%s 单腿平掉 %s，还剩 %s，请立刻处理" % (plan["instrument"], got, left)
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
        today, yd, qty = _held_split(positions, instrument, direction)
        other = "short" if direction == "long" else "long"
        backwards = _held(positions, instrument, other)
        if backwards and qty == 0:
            notes.append("%s 方向和信号相反，没动" % leg["display"])
            continue
        use = min(qty, int(leg["lots"]))
        if use <= 0:
            continue
        close_today = min(today, use)
        close_yd = min(yd, use - close_today)
        if close_today == 0 and close_yd == 0:
            close_today = use
        legs.append(
            {
                "instrument": instrument,
                "side": side,
                "lots": use,
                "today": close_today,
                "yd": close_yd,
                "tick": leg["tick"],
            }
        )
    note = "；".join(notes)
    return legs, note


def _query_close_positions(session: Session) -> list[dict]:
    rows = session.query_positions()
    if rows:
        return rows
    time.sleep(1.1)
    return session.query_positions()


def _close_detail(started: list[dict], positions: list[dict]) -> tuple[str, bool]:
    bits = []
    ok = True
    for leg in started:
        direction = "long" if leg["side"] == "sell" else "short"
        left = min(_held(positions, leg["instrument"], direction), int(leg["lots"]))
        filled = max(0, int(leg["lots"]) - left)
        side = "买" if leg["side"] == "buy" else "卖"
        bits.append("市价IOC %s %s %s 手，成 %s" % (side, leg["instrument"], leg["lots"], filled))
        if left > 0:
            ok = False
    text = "；".join(bits) if bits else "这两腿没有可平的仓"
    if not ok:
        text += "。还有没平完的，请在风控端核对"
    return text, ok


def _close_chunks(volume: int) -> list[int]:
    left = int(volume)
    chunks = []
    while left > 0:
        take = min(left, MARKET_MAX_LOTS)
        chunks.append(take)
        left -= take
    return chunks


def _leftover_sn_cap(account: str, signal: dict) -> int:
    if str(signal.get("trade_date") or "") != LEFTOVER_SN_DATE:
        return 0
    legs = {
        str((signal.get("long") or {}).get("instrument") or ""),
        str((signal.get("short") or {}).get("instrument") or ""),
    }
    if LEFTOVER_SN in legs:
        return 0
    return int(LEFTOVER_SN_CAP.get(account) or 0)


def _sn_close_plan(today: int, yd: int, total: int, cap_left: int) -> list[tuple[str, int]]:
    use = min(int(total), int(cap_left))
    if use <= 0:
        return []
    close_yd = min(int(yd), use)
    close_today = min(int(today), use - close_yd)
    if close_yd == 0 and close_today == 0:
        close_yd = use
    legs = []
    if close_yd:
        legs.append((tdapi.THOST_FTDC_OF_CloseYesterday, close_yd))
    if close_today:
        legs.append((tdapi.THOST_FTDC_OF_CloseToday, close_today))
    return legs


def _close_leftover_sn(session: Session, feed: Feed, cap: int, deadline: datetime, cancel: Path) -> str:
    """Buy-close leftover SN2702 only. Never open, and never close more than the cap."""
    start_short = None
    target = 0
    closed = 0
    style = "market"
    while datetime.now() < deadline and not _cancelled(cancel):
        try:
            positions = _query_close_positions(session)
        except RuntimeError:
            time.sleep(1.0)
            continue
        today, yd, total = _held_split(positions, LEFTOVER_SN, "short")
        long_pos = _held_split(positions, LEFTOVER_SN, "long")[2]
        if long_pos:
            return "sn2702 有多仓，未平空仓"
        if start_short is None:
            start_short = total
            target = min(start_short, int(cap))
            if target <= 0:
                return "没有 leftover sn2702 空仓"
        if total > start_short:
            return "sn2702 空仓从 %s 升到 %s，停止平仓以免平到新开仓" % (start_short, total)
        if total <= start_short:
            closed = max(closed, start_short - total)
        if closed >= target or total <= 0:
            time.sleep(1.1)
            try:
                positions = session.query_positions()
            except RuntimeError:
                continue
            today, yd, total = _held_split(positions, LEFTOVER_SN, "short")
            if total <= start_short:
                closed = max(closed, start_short - total)
            if closed >= target or total <= 0:
                return "sn2702 leftover 已平 %s 手" % closed
            continue
        need = min(total, target - closed)
        legs = _sn_close_plan(today, yd, total, need)
        if not legs:
            time.sleep(1.0)
            continue
        protect = 0.0
        if style == "market":
            price = _protect_price("buy", feed.snapshot().get(LEFTOVER_SN), LEFTOVER_SN_TICK)
            if price is None:
                time.sleep(0.2)
                continue
            protect = price
        refs = []
        for offset, volume in legs:
            if offset == tdapi.THOST_FTDC_OF_Open:
                return "sn2702 平仓拒绝开仓方向"
            for chunk in _close_chunks(volume):
                refs.append(
                    session.send_close_ioc(LEFTOVER_SN, "buy", offset, chunk, style, protect)
                )
        if refs:
            session.wait_refs(refs, 1)
            if style == "market" and _market_rejected(session, refs):
                style = "five"
        time.sleep(1.0)
    if start_short is None:
        return "sn2702 leftover 未查到持仓"
    left = max(0, target - closed)
    if left <= 0:
        return "sn2702 leftover 已平 %s 手" % closed
    return "sn2702 leftover 还剩 %s 手未平" % left


def _join_note(note: str, detail: str) -> str:
    if note and detail:
        return note + "。" + detail
    return note or detail


def _start_leftover_sn(session: Session, feed: Feed, sn_cap: int, cancel: Path) -> tuple[threading.Thread | None, dict]:
    """Start the leftover SN close at once. The open keeps the main thread."""
    box = {"note": ""}
    if not sn_cap:
        return None, box

    def run() -> None:
        try:
            box["note"] = _close_leftover_sn(session, feed, sn_cap, LEFTOVER_SN_STOP, cancel)
        except Exception as exc:
            box["note"] = "sn2702 leftover 平仓出错：%s" % exc

    worker = threading.Thread(target=run, name="leftover-sn-close", daemon=False)
    worker.start()
    return worker, box


def _finish_leftover_sn(worker: threading.Thread | None, box: dict, detail: str) -> str:
    if worker is not None:
        worker.join()
    return _join_note(str(box.get("note") or ""), detail)


def _after_open_leftover_sn(session: Session, feed: Feed, sn_cap: int, open_at: datetime, cancel: Path, detail: str) -> str:
    """Used when there is no open to run beside the leftover SN close."""
    if not sn_cap or _cancelled(cancel):
        return detail
    if datetime.now() < open_at and not _wait_until(open_at, cancel):
        return detail
    if datetime.now() >= LEFTOVER_SN_STOP:
        return detail
    worker, box = _start_leftover_sn(session, feed, sn_cap, cancel)
    return _finish_leftover_sn(worker, box, detail)


def _protect_price(side: str, quote: dict | None, tick: float) -> float | None:
    if not quote:
        return None
    raw = quote.get("upper") if side == "buy" else quote.get("lower")
    if not raw:
        return None
    return rules.align_tick(float(raw), tick)


def _market_rejected(session: Session, refs: list[str]) -> bool:
    for ref in refs:
        order = session.snapshot(ref) or {}
        if order.get("style") != "market":
            continue
        if order.get("status") != "rejected":
            continue
        message = str(order.get("message") or "")
        if "交易时间" in message or "平仓" in message or "平今" in message or "平昨" in message:
            continue
        return True
    return False


def _work_close(session: Session, feed: Feed, signal: dict, close_at: datetime, cancel: Path, sent_path: Path) -> dict:
    deadline = rules.close_retry_until(close_at)
    started = None
    note = ""
    sent = False
    style = "market"
    positions: list[dict] = []
    while datetime.now() < deadline:
        if _cancelled(cancel):
            if not sent:
                return {"ok": True, "sent": False, "cancelled": True, "detail": "平仓前已停下"}
            break
        try:
            positions = _query_close_positions(session)
        except RuntimeError as exc:
            time.sleep(1.0)
            if datetime.now() >= deadline:
                return {"ok": False, "sent": sent, "finished": True, "detail": "%s，平仓未完成" % exc, "orders": _describe(session)}
            continue
        legs, note = _close_legs(signal, positions)
        if not legs:
            time.sleep(1.1)
            try:
                positions = session.query_positions()
            except RuntimeError:
                continue
            legs, note = _close_legs(signal, positions)
        if started is None and legs:
            started = [dict(leg) for leg in legs]
        if not legs:
            detail, ok = _close_detail(started or [], positions)
            if note:
                detail = note + "。" + detail
            return {"ok": True, "sent": sent, "finished": True, "detail": detail, "orders": _describe(session)}
        if not sent:
            sent_path.write_text("sent", encoding="utf-8")
            sent = True
        refs = []
        quotes = feed.snapshot()
        for leg in legs:
            protect = 0.0
            if style == "market":
                price = _protect_price(leg["side"], quotes.get(leg["instrument"]), float(leg["tick"]))
                if price is None:
                    refs = []
                    break
                protect = price
            if int(leg.get("today") or 0) > 0:
                for chunk in _close_chunks(int(leg["today"])):
                    refs.append(
                        session.send_close_ioc(
                            leg["instrument"],
                            leg["side"],
                            tdapi.THOST_FTDC_OF_CloseToday,
                            chunk,
                            style,
                            protect,
                        )
                    )
            if int(leg.get("yd") or 0) > 0:
                for chunk in _close_chunks(int(leg["yd"])):
                    refs.append(
                        session.send_close_ioc(
                            leg["instrument"],
                            leg["side"],
                            tdapi.THOST_FTDC_OF_CloseYesterday,
                            chunk,
                            style,
                            protect,
                        )
                    )
        if refs:
            session.wait_refs(refs, 1)
            if style == "market" and _market_rejected(session, refs):
                style = "five"
    try:
        positions = _query_close_positions(session)
    except RuntimeError:
        positions = positions or []
    detail, ok = _close_detail(started or [], positions)
    if note:
        detail = note + "。" + detail
    if not started:
        detail = note or "这两腿没有可平的仓"
        ok = True
    return {"ok": ok, "sent": sent, "finished": True, "detail": detail, "orders": _describe(session)}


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
    sn_cap = _leftover_sn_cap(account, signal) if action == "open" else 0
    quote_instruments = list(instruments)
    if sn_cap and LEFTOVER_SN not in quote_instruments:
        quote_instruments.append(LEFTOVER_SN)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(str(md_flow) + os.sep)
    feed = Feed(md, cfg, quote_instruments)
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
        positions = session.query_positions() if action == "open" else _query_close_positions(session)
    except RuntimeError as exc:
        return {"ok": False, "sent": False, "detail": "%s，未报单" % exc}

    if action == "open":
        long_have = _held(positions, signal["long"]["instrument"], "long")
        short_have = _held(positions, signal["short"]["instrument"], "short")
        long_lots = int(signal["long"]["lots"])
        short_lots = int(signal["short"]["lots"])
        if long_have >= long_lots and short_have >= short_lots:
            detail = _after_open_leftover_sn(
                session, feed, sn_cap, open_at, cancel, "这对仓已经在，不再开仓"
            )
            return {"ok": True, "sent": False, "already": True, "finished": True, "detail": detail, "orders": []}
        if long_have or short_have:
            detail = _after_open_leftover_sn(
                session,
                feed,
                sn_cap,
                open_at,
                cancel,
                "持仓和信号不一致，不追加开仓，也不会自动平",
            )
            return {
                "ok": False,
                "sent": False,
                "finished": True,
                "skip_close": True,
                "detail": detail,
                "orders": [],
            }
        if not _wait_until(open_at, cancel):
            return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下"}
        if _cancelled(cancel):
            return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下"}
        sn_worker, sn_box = _start_leftover_sn(session, feed, sn_cap, cancel)
        quotes = None
        got_at = None
        deadline = open_at + rules.OPEN_LATE
        while datetime.now() <= deadline:
            if _cancelled(cancel):
                detail = _finish_leftover_sn(sn_worker, sn_box, "开仓前已停下")
                return {"ok": True, "sent": False, "cancelled": True, "detail": detail}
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
            detail = _finish_leftover_sn(sn_worker, sn_box, "21:01 前没有两腿行情，未开仓")
            return {"ok": False, "sent": False, "finished": True, "detail": detail, "orders": []}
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
        open_detail = detail
        detail = _finish_leftover_sn(sn_worker, sn_box, detail)
        if not sent:
            if _cancelled(cancel):
                return {"ok": True, "sent": False, "cancelled": True, "detail": "开仓前已停下", "orders": []}
            return {"ok": False, "sent": False, "finished": True, "detail": detail, "orders": []}
        orders = _describe(session)
        held = all(int(plan["kept"]) > 0 for plan in plans)
        stuck = any(word in open_detail for word in ("还剩", "单腿还在", "平不掉"))
        return {"ok": held and not stuck, "sent": True, "finished": True, "detail": detail, "orders": orders}

    legs, note = _close_legs(signal, positions)
    if not legs:
        detail = note or "这两腿没有可平的仓"
        return {"ok": True, "sent": False, "finished": True, "detail": detail, "orders": []}
    start = close_at - rules.CLOSE_EARLY
    if datetime.now() < start and not _wait_until(start, cancel):
        return {"ok": True, "sent": False, "cancelled": True, "detail": "平仓前已停下"}
    if _cancelled(cancel):
        return {"ok": True, "sent": False, "cancelled": True, "detail": "平仓前已停下"}
    if not rules.initial_close_allowed(datetime.now(), close_at):
        return {"ok": False, "sent": False, "finished": True, "detail": "已过 15:00 平仓窗口，未平仓", "orders": []}
    return _work_close(session, feed, signal, close_at, cancel, sent_path)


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
