# -*- coding: utf-8 -*-
"""Close rx222's wrong m2705/m2709 spread once it is in profit, then open the correct side.

The wrong book is short 50 m2705 at 2842 and long 50 m2709 at 2960. Combined
profit uses those open prices. When that sum is above zero in trading hours,
both legs are closed and the opposite 50/50 is opened: long m2705 and short
m2709. m2703 is left alone.
"""
import json
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

ROOT = r"C:\mom_trading"
CFG_PATH = os.path.join(ROOT, "congfig_rx222.txt")
LOG_PATH = os.path.join(ROOT, "close_flip_m.log")
STATE_PATH = os.path.join(ROOT, "runtime", "close_flip_m.json")
FLOW_TD = os.path.join(ROOT, "flow_close_flip_m")
FLOW_MD = os.path.join(ROOT, "flow_close_flip_m_md")
MD_FRONT = "tcp://101.226.253.150:41213"

LOTS = 50
MULT = 10.0
OPEN_M2705 = 2842.0
OPEN_M2709 = 2960.0
LEG_A = "m2705"
LEG_B = "m2709"
EXCHANGE = "DCE"
TICK = 1.0
REF_BASE = 880000

cfg = load_config(CFG_PATH)
lock = threading.Lock()
quotes = {}
quote_event = threading.Event()


def log(message):
    line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + message
    print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def price_ok(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or abs(number) > 1e100 or number <= 0:
        return 0.0
    return number


def on_tick(price):
    return round(float(price) / TICK) * TICK


def in_session(when=None):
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
    return weekday <= 4 and 21 * 60 <= minutes < 23 * 60


def trade_pnl(last_a, last_b):
    return (OPEN_M2705 - last_a) * MULT * LOTS + (last_b - OPEN_M2709) * MULT * LOTS


def load_state():
    if not os.path.exists(STATE_PATH):
        return {}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError):
        return {}


def save_state(payload):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    os.replace(tmp, STATE_PATH)


class Feed(mdapi.CThostFtdcMdSpi):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.ready = threading.Event()

    def OnFrontConnected(self):
        req = mdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        self.api.ReqUserLogin(req, 1)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        log("md login %s" % error_id)
        if error_id != 0:
            self.ready.set()
            return
        ids = [LEG_A.encode("ascii"), LEG_B.encode("ascii")]
        self.api.SubscribeMarketData(ids, len(ids))
        self.ready.set()

    def OnRtnDepthMarketData(self, data):
        if data is None:
            return
        name = decode_text(data.InstrumentID)
        if name not in (LEG_A, LEG_B):
            return
        quote = {
            "last": price_ok(data.LastPrice),
            "bid": price_ok(data.BidPrice1),
            "ask": price_ok(data.AskPrice1),
            "time": decode_text(data.UpdateTime),
            "at": time.time(),
        }
        with lock:
            quotes[name] = quote
        quote_event.set()


class Trader(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.request_id = 10
        self.order_ref = REF_BASE
        self.front_id = 0
        self.session_id = 0
        self.logged_in = threading.Event()
        self.settlement_ok = threading.Event()
        self.login_error = ""
        self.positions = []
        self.position_event = threading.Event()
        self.orders = {}

    def next_id(self):
        self.request_id += 1
        return self.request_id

    def next_ref(self):
        self.order_ref += 1
        return str(self.order_ref)

    def OnFrontConnected(self):
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.AppID = cfg["appid"]
        req.AuthCode = cfg["auth_code"]
        self.api.ReqAuthenticate(req, self.next_id())

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "authenticate failed %s %s" % (error_id, message)
            log(self.login_error)
            self.logged_in.set()
            return
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        self.api.ReqUserLogin(req, self.next_id())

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
            max_ref = int(decode_text(field.MaxOrderRef) or "0")
        except ValueError:
            max_ref = 0
        if max_ref >= self.order_ref:
            self.order_ref = max_ref + 1
        log("td login ok trading_day=%s" % decode_text(field.TradingDay))
        self.logged_in.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            self.login_error = "settlement failed %s %s" % (error_id, message)
            log(self.login_error)
        self.settlement_ok.set()

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        if position is not None and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            side = "long" if direction == tdapi.THOST_FTDC_PD_Long else "short" if direction == tdapi.THOST_FTDC_PD_Short else direction
            self.positions.append(
                {
                    "instrument": decode_text(position.InstrumentID),
                    "side": side,
                    "pos": int(position.Position),
                    "today": int(position.TodayPosition),
                    "yd": int(position.YdPosition),
                }
            )
        if is_last:
            self.position_event.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        log("insert rejected ref=%s %s %s" % (ref, error_id, message))
        with lock:
            item = self.orders.get(ref)
            if item is not None:
                item["status"] = "rejected"
                item["message"] = message

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        log("insert error ref=%s %s %s" % (ref, error_id, message))
        with lock:
            item = self.orders.get(ref)
            if item is not None:
                item["status"] = "rejected"
                item["message"] = message

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef).strip()
        with lock:
            item = self.orders.get(ref)
            if item is None:
                return
            item["status"] = decode_text(order.OrderStatus)
            item["traded"] = int(order.VolumeTraded)
            item["sys_id"] = decode_text(order.OrderSysID).strip()
            item["message"] = decode_text(order.StatusMsg)
        log(
            "order ref=%s %s status=%s traded=%s/%s px=%s %s"
            % (
                ref,
                item["instrument"],
                item["status"],
                item["traded"],
                item["volume"],
                item["price"],
                item["message"],
            )
        )

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        log(
            "fill %s vol=%s px=%s ref=%s"
            % (
                decode_text(trade.InstrumentID),
                int(trade.Volume),
                trade.Price,
                decode_text(trade.OrderRef).strip(),
            )
        )

    def query_positions(self):
        self.positions = []
        self.position_event.clear()
        qry = tdapi.CThostFtdcQryInvestorPositionField()
        qry.BrokerID = cfg["broker_id"]
        qry.InvestorID = cfg["userid"]
        ret = self.api.ReqQryInvestorPosition(qry, self.next_id())
        if ret != 0:
            log("position query ret=%s" % ret)
            return []
        self.position_event.wait(8)
        time.sleep(1.1)
        return list(self.positions)

    def send(self, instrument, side, offset, price, volume):
        ref = self.next_ref()
        item = {
            "instrument": instrument,
            "side": side,
            "offset": offset,
            "price": float(price),
            "volume": int(volume),
            "status": "sending",
            "traded": 0,
            "sys_id": "",
            "message": "",
        }
        with lock:
            self.orders[ref] = item
        req = tdapi.CThostFtdcInputOrderField()
        req.BrokerID = cfg["broker_id"]
        req.InvestorID = cfg["userid"]
        req.UserID = cfg["userid"]
        req.InstrumentID = instrument
        req.ExchangeID = EXCHANGE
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
        log(
            "insert %s %s offset=%s vol=%s px=%s ref=%s ret=%s"
            % (instrument, side, offset, volume, price, ref, ret)
        )
        if ret != 0:
            item["status"] = "rejected"
            item["message"] = "ret=%s" % ret
        return ref

    def cancel(self, ref):
        with lock:
            item = dict(self.orders.get(ref) or {})
        if not item:
            return
        req = tdapi.CThostFtdcInputOrderActionField()
        req.BrokerID = cfg["broker_id"]
        req.InvestorID = cfg["userid"]
        req.UserID = cfg["userid"]
        req.OrderRef = ref
        req.FrontID = self.front_id
        req.SessionID = self.session_id
        req.InstrumentID = item["instrument"]
        req.ExchangeID = EXCHANGE
        req.ActionFlag = tdapi.THOST_FTDC_AF_Delete
        ret = self.api.ReqOrderAction(req, self.next_id())
        log("cancel ref=%s ret=%s" % (ref, ret))


def current_quotes():
    with lock:
        a = dict(quotes.get(LEG_A) or {})
        b = dict(quotes.get(LEG_B) or {})
    return a, b


def quotes_ready(a, b):
    now = time.time()
    for quote in (a, b):
        if not quote:
            return False
        if quote.get("last", 0) <= 0 or quote.get("bid", 0) <= 0 or quote.get("ask", 0) <= 0:
            return False
        if now - float(quote.get("at") or 0) > 5:
            return False
    return True


def held(positions, instrument, side):
    total = 0
    today = 0
    yd = 0
    for row in positions:
        if row["instrument"] == instrument and row["side"] == side:
            total += row["pos"]
            today += row["today"]
            yd += row["yd"]
    return total, today, yd


def book_kind(positions):
    short_a, _, _ = held(positions, LEG_A, "short")
    long_a, _, _ = held(positions, LEG_A, "long")
    long_b, _, _ = held(positions, LEG_B, "long")
    short_b, _, _ = held(positions, LEG_B, "short")
    if short_a == LOTS and long_a == 0 and long_b == LOTS and short_b == 0:
        return "wrong"
    if long_a == LOTS and short_a == 0 and short_b == LOTS and long_b == 0:
        return "correct"
    if short_a == 0 and long_a == 0 and long_b == 0 and short_b == 0:
        return "flat"
    return "other:%s/%s %s/%s" % (long_a, short_a, long_b, short_b)


def wait_login(trader):
    if not trader.logged_in.wait(15) or trader.login_error:
        raise RuntimeError(trader.login_error or "login timeout")
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    trader.api.ReqSettlementInfoConfirm(req, trader.next_id())
    if not trader.settlement_ok.wait(10) or trader.login_error:
        raise RuntimeError(trader.login_error or "settlement timeout")
    time.sleep(1.0)


def close_offset(today, yd):
    if today > 0 and yd <= 0:
        return tdapi.THOST_FTDC_OF_CloseToday
    return tdapi.THOST_FTDC_OF_Close


def live_price(instrument, side):
    a, b = current_quotes()
    quote = a if instrument == LEG_A else b
    if side == "buy":
        price = quote.get("ask") or quote.get("last") or 0
    else:
        price = quote.get("bid") or quote.get("last") or 0
    if price <= 0:
        return 0.0
    return on_tick(price)


def order_done(item):
    status = str(item.get("status") or "")
    traded = int(item.get("traded") or 0)
    volume = int(item.get("volume") or 0)
    if traded >= volume > 0:
        return True
    return status in ("0", "5", "rejected", tdapi.THOST_FTDC_OST_AllTraded, tdapi.THOST_FTDC_OST_Canceled)


def chase(trader, instrument, side, offset, volume):
    left = int(volume)
    filled = 0
    deadline = time.time() + 40
    while left > 0 and time.time() < deadline:
        price = live_price(instrument, side)
        if price <= 0:
            time.sleep(0.2)
            continue
        ref = trader.send(instrument, side, offset, price, left)
        until = time.time() + 2.0
        while time.time() < until:
            with lock:
                item = dict(trader.orders.get(ref) or {})
            if order_done(item):
                break
            time.sleep(0.1)
        with lock:
            item = dict(trader.orders.get(ref) or {})
        traded = int(item.get("traded") or 0)
        filled += traded
        left -= traded
        status = str(item.get("status") or "")
        if left > 0 and status not in ("5", "rejected", tdapi.THOST_FTDC_OST_Canceled):
            trader.cancel(ref)
            time.sleep(0.4)
            with lock:
                item = dict(trader.orders.get(ref) or {})
            extra = int(item.get("traded") or 0) - traded
            if extra > 0:
                filled += extra
                left -= extra
        if str(item.get("status") or "") == "rejected":
            log("chase rejected %s %s %s" % (instrument, side, item.get("message")))
            time.sleep(0.5)
    return filled


def connect_trader():
    os.makedirs(FLOW_TD, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(FLOW_TD + os.sep)
    trader = Trader(api)
    api.RegisterSpi(trader)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.SubscribePublicTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    wait_login(trader)
    trader.api = api
    return trader


def execute_flip():
    trader = connect_trader()
    positions = trader.query_positions()
    kind = book_kind(positions)
    log("book before %s %s" % (kind, positions))
    if kind == "correct":
        save_state({"done": True, "result": "already correct", "when": time.strftime("%Y-%m-%d %H:%M:%S")})
        return True
    if kind != "wrong":
        log("refuse flip, unexpected book %s" % kind)
        return False

    short_a, today_a, yd_a = held(positions, LEG_A, "short")
    long_b, today_b, yd_b = held(positions, LEG_B, "long")
    filled_close_a = chase(trader, LEG_A, "buy", close_offset(today_a, yd_a), short_a)
    filled_close_b = chase(trader, LEG_B, "sell", close_offset(today_b, yd_b), long_b)
    log("closed m2705=%s m2709=%s" % (filled_close_a, filled_close_b))
    time.sleep(1.1)
    positions = trader.query_positions()
    kind = book_kind(positions)
    log("book after close %s %s" % (kind, positions))
    if kind == "correct":
        save_state({"done": True, "result": "already correct after close", "when": time.strftime("%Y-%m-%d %H:%M:%S")})
        return True
    if kind != "flat":
        short_a, today_a, yd_a = held(positions, LEG_A, "short")
        long_b, today_b, yd_b = held(positions, LEG_B, "long")
        if short_a:
            filled_close_a += chase(trader, LEG_A, "buy", close_offset(today_a, yd_a), short_a)
        if long_b:
            filled_close_b += chase(trader, LEG_B, "sell", close_offset(today_b, yd_b), long_b)
        time.sleep(1.1)
        positions = trader.query_positions()
        kind = book_kind(positions)
        log("book after close retry %s %s" % (kind, positions))
    if kind != "flat":
        log("close incomplete, flip not opened")
        save_state({"done": False, "result": "close incomplete", "book": kind, "when": time.strftime("%Y-%m-%d %H:%M:%S")})
        return False

    filled_open_a = chase(trader, LEG_A, "buy", tdapi.THOST_FTDC_OF_Open, LOTS)
    filled_open_b = chase(trader, LEG_B, "sell", tdapi.THOST_FTDC_OF_Open, LOTS)
    log("opened m2705=%s m2709=%s" % (filled_open_a, filled_open_b))
    time.sleep(1.1)
    positions = trader.query_positions()
    kind = book_kind(positions)
    log("book after flip %s %s" % (kind, positions))
    if kind == "correct":
        save_state({"done": True, "result": "flipped", "when": time.strftime("%Y-%m-%d %H:%M:%S")})
        log("flip done; rx388 closes of the copied m2705/m2709 lots will be followed")
        return True
    if filled_open_a < LOTS:
        chase(trader, LEG_A, "buy", tdapi.THOST_FTDC_OF_Open, LOTS - filled_open_a)
    if filled_open_b < LOTS:
        chase(trader, LEG_B, "sell", tdapi.THOST_FTDC_OF_Open, LOTS - filled_open_b)
    time.sleep(1.1)
    positions = trader.query_positions()
    kind = book_kind(positions)
    log("book after open retry %s %s" % (kind, positions))
    done = kind == "correct"
    save_state(
        {
            "done": done,
            "result": "flipped" if done else "open incomplete",
            "book": kind,
            "when": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    if done:
        log("flip done; rx388 closes of the copied m2705/m2709 lots will be followed")
    return done


def main():
    state = load_state()
    if state.get("done"):
        log("already done %s" % state)
        return 0
    os.makedirs(FLOW_MD, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(FLOW_MD + os.sep)
    feed = Feed(md)
    md.RegisterSpi(feed)
    md.RegisterFront(MD_FRONT)
    md.Init()
    if not feed.ready.wait(12):
        log("md login timeout")
        return 1
    log(
        "watching wrong book short %s %s @ %s long %s %s @ %s; flip when combined profit > 0"
        % (LOTS, LEG_A, OPEN_M2705, LOTS, LEG_B, OPEN_M2709)
    )
    last_log = 0.0
    while True:
        state = load_state()
        if state.get("done"):
            log("done %s" % state)
            return 0
        quote_event.wait(1.0)
        quote_event.clear()
        a, b = current_quotes()
        if not quotes_ready(a, b):
            continue
        pnl = trade_pnl(a["last"], b["last"])
        now = time.time()
        if now - last_log >= 20:
            log(
                "watch last %s=%s %s=%s spread=%s pnl=%.0f session=%s"
                % (LEG_A, a["last"], LEG_B, b["last"], a["last"] - b["last"], pnl, in_session())
            )
            last_log = now
        if pnl <= 0 or not in_session():
            continue
        log("profit %.0f > 0, closing wrong book and flipping" % pnl)
        try:
            if execute_flip():
                return 0
        except Exception as exc:
            log("flip failed %s" % exc)
        time.sleep(2)


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except Exception:
        log(traceback.format_exc())
        sys.exit(1)
