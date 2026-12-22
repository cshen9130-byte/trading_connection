# -*- coding: utf-8 -*-
"""Close leftover SN2702 shorts at 21:00 with SHFE market IOC.

Buy-to-close only. Each retry first reads the live short, and the close
size is capped at today's leftover so a later open cannot be closed or
reversed. Market order is AnyPrice + IOC + FAK with the upper-limit
protection price. If that order type is rejected, the same close retries
as five-level IOC. No open order is sent.
"""
import os
import re
import sys
import threading
import time
from datetime import datetime

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

ACCOUNT = sys.argv[1] if len(sys.argv) > 1 else ""
CONFIGS = {
    "rx000": r"C:\mom_trading\congfig_rx000.txt",
    "rc20": r"C:\mom_trading\congfig_rc20.txt",
}
CAPS = {"rx000": 8, "rc20": 6}
INSTRUMENT = "sn2702"
TICK = 10.0
START = datetime(2026, 12, 22, 21, 0, 0)
LOGIN_AT = datetime(2026, 12, 22, 20, 59, 0)
STOP = datetime(2026, 12, 23, 1, 0, 0)
NOT_TRADING = "\u4e0d\u662f\u4ea4\u6613\u65f6\u95f4"
CLOSE_WORDS = ("\u5e73\u4ed3", "\u5e73\u4eca", "\u5e73\u6628")

cfg = {}
done = threading.Event()
lock = threading.Lock()
state = {
    "positions": [],
    "orders": {},
    "request_id": 20,
    "order_ref": 9000,
    "front_id": 0,
    "session_id": 0,
    "quote": None,
    "md_error": "",
}


def log(text):
    line = "%s %s %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ACCOUNT, text)
    print(line, flush=True)
    path = r"C:\mom_trading\runtime\close_sn_night_%s.log" % ACCOUNT
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def next_id():
    state["request_id"] += 1
    return state["request_id"]


def next_ref():
    state["order_ref"] += 1
    return str(state["order_ref"])


def price_or_zero(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number > 1e100 or number <= 0:
        return 0.0
    return number


def on_tick(value):
    steps = int(round(float(value) / TICK))
    return float(steps * TICK)


def market_front():
    raw = open(CONFIGS[ACCOUNT], "rb").read()
    text = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        text = raw.decode("utf-8", "replace")
    found = re.findall(r"(\d+\.\d+\.\d+\.\d+)\s*[:]\s*(\d+)", text)
    if not found:
        found = re.findall(r"(\d+\.\d+\.\d+\.\d+)\D+(\d{2,5})", text)
    if len(found) >= 2:
        host, port = found[1]
        return "tcp://%s:%s" % (host, port)
    if found:
        host, port = found[0]
        return "tcp://%s:%s" % (host, port)
    return ""


def protect_price():
    with lock:
        quote = dict(state["quote"] or {})
    raw = quote.get("upper") or 0.0
    if raw <= 0:
        return 0.0
    return on_tick(raw)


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

    def OnFrontDisconnected(self, reason):
        state["md_error"] = "md disconnected %s" % reason
        log(state["md_error"])
        self.ready.set()

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        message = "" if info is None else decode_text(info.ErrorMsg)
        log("md login %s %s" % (error_id, message))
        if error_id != 0:
            state["md_error"] = "md login failed %s %s" % (error_id, message)
            self.ready.set()
            return
        self.api.SubscribeMarketData([INSTRUMENT.encode("ascii")], 1)
        self.ready.set()

    def OnRtnDepthMarketData(self, data):
        if data is None or decode_text(data.InstrumentID).lower() != INSTRUMENT:
            return
        quote = {
            "last": price_or_zero(data.LastPrice),
            "bid": price_or_zero(data.BidPrice1),
            "ask": price_or_zero(data.AskPrice1),
            "upper": price_or_zero(data.UpperLimitPrice),
            "lower": price_or_zero(data.LowerLimitPrice),
        }
        with lock:
            state["quote"] = quote


class Spi(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api):
        super().__init__()
        self.api = api

    def OnFrontConnected(self):
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.AppID = cfg["appid"]
        req.AuthCode = cfg["auth_code"]
        self.api.ReqAuthenticate(req, next_id())

    def OnFrontDisconnected(self, reason):
        log("disconnected %s" % reason)
        done.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        log("authenticate %s %s" % (error_id, message))
        if error_id != 0:
            os._exit(1)
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        self.api.ReqUserLogin(req, next_id())

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            log("login failed %s %s" % (error_id, message))
            os._exit(1)
        state["front_id"] = int(field.FrontID)
        state["session_id"] = int(field.SessionID)
        try:
            state["order_ref"] = max(9000, int(decode_text(field.MaxOrderRef) or "9000"))
        except ValueError:
            state["order_ref"] = 9000
        log("login ok day=%s" % decode_text(field.TradingDay))
        done.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        log("settlement %s %s" % (error_id, message))
        done.set()

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            log("position query failed %s %s" % (error_id, message))
        elif position is not None and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            name = "long" if direction == tdapi.THOST_FTDC_PD_Long else "short" if direction == tdapi.THOST_FTDC_PD_Short else direction
            item = {
                "instrument": decode_text(position.InstrumentID).lower(),
                "direction": name,
                "position": int(position.Position),
                "today": int(position.TodayPosition),
                "yd": int(position.YdPosition),
            }
            with lock:
                state["positions"].append(item)
            log(
                "position %s %s pos=%s today=%s yd=%s"
                % (item["instrument"], item["direction"], item["position"], item["today"], item["yd"])
            )
        if is_last:
            done.set()

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef).strip()
        status = decode_text(order.OrderStatus)
        traded = int(order.VolumeTraded)
        message = decode_text(order.StatusMsg)
        log("rtn ref=%s status=%s traded=%s %s" % (ref, status, traded, message))
        with lock:
            tracked = state["orders"].get(ref)
            if tracked is None:
                return
            tracked["status"] = status
            tracked["traded"] = traded
            tracked["message"] = message
            if status in (
                tdapi.THOST_FTDC_OST_AllTraded,
                "0",
                tdapi.THOST_FTDC_OST_Canceled,
                "5",
                tdapi.THOST_FTDC_OST_NoTradeNotQueueing,
                "4",
            ):
                tracked["done"] = True

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        log("insert rejected %s %s %s" % (ref, error_id, message))
        with lock:
            tracked = state["orders"].get(ref)
            if tracked is not None:
                tracked["status"] = "rejected"
                tracked["message"] = message
                tracked["error_id"] = error_id
                tracked["done"] = True

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        log("insert error %s %s %s" % (ref, error_id, message))
        with lock:
            tracked = state["orders"].get(ref)
            if tracked is not None:
                tracked["status"] = "rejected"
                tracked["message"] = message
                tracked["error_id"] = error_id
                tracked["done"] = True

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        offset = decode_text(trade.OffsetFlag)
        log(
            "fill %s vol=%s px=%s offset=%s dir=%s"
            % (
                decode_text(trade.InstrumentID),
                int(trade.Volume),
                trade.Price,
                offset,
                decode_text(trade.Direction),
            )
        )


def wait(timeout=8):
    done.clear()
    return done.wait(timeout)


def wait_until(moment):
    while datetime.now() < moment:
        left = (moment - datetime.now()).total_seconds()
        time.sleep(1.0 if left > 2 else 0.05)


def query_positions(api):
    last = []
    for attempt in range(3):
        time.sleep(1.1)
        with lock:
            state["positions"] = []
        qry = tdapi.CThostFtdcQryInvestorPositionField()
        qry.BrokerID = cfg["broker_id"]
        qry.InvestorID = cfg["userid"]
        api.ReqQryInvestorPosition(qry, next_id())
        if not wait(8):
            log("position query timeout %s" % attempt)
            continue
        with lock:
            last = list(state["positions"])
        if last:
            return last
        log("position query empty %s" % attempt)
    return last


def sn_short(rows):
    today = 0
    yd = 0
    total = 0
    long_pos = 0
    for item in rows:
        if item["instrument"] != INSTRUMENT:
            continue
        if item["direction"] == "long":
            long_pos += item["position"]
            continue
        if item["direction"] != "short":
            continue
        today += item["today"]
        yd += item["yd"]
        total += item["position"]
    if today == 0 and yd == 0 and total > 0:
        yd = total
    return today, yd, total, long_pos


def send_close_ioc(api, offset, volume, style, protect):
    if volume <= 0:
        return ""
    if offset == tdapi.THOST_FTDC_OF_Open:
        log("refused open offset")
        return ""
    if style == "market" and protect <= 0:
        log("market close skipped, no protection price")
        return ""
    ref = next_ref()
    price_type = tdapi.THOST_FTDC_OPT_AnyPrice if style == "market" else tdapi.THOST_FTDC_OPT_FiveLevelPrice
    limit_price = float(protect) if style == "market" else 0.0
    with lock:
        state["orders"][ref] = {
            "ref": ref,
            "status": "sending",
            "traded": 0,
            "volume": int(volume),
            "done": False,
            "offset": offset,
            "style": style,
            "message": "",
            "error_id": 0,
        }
    order = tdapi.CThostFtdcInputOrderField()
    order.BrokerID = cfg["broker_id"]
    order.InvestorID = cfg["userid"]
    order.UserID = cfg["userid"]
    order.InstrumentID = INSTRUMENT
    order.ExchangeID = "SHFE"
    order.OrderRef = ref
    order.OrderPriceType = price_type
    order.Direction = tdapi.THOST_FTDC_D_Buy
    order.CombOffsetFlag = offset
    order.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
    order.LimitPrice = limit_price
    order.VolumeTotalOriginal = int(volume)
    order.TimeCondition = tdapi.THOST_FTDC_TC_IOC
    order.VolumeCondition = tdapi.THOST_FTDC_VC_AV
    order.MinVolume = 1
    order.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
    order.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
    order.IsAutoSuspend = 0
    order.UserForceClose = 0
    ret = api.ReqOrderInsert(order, next_id())
    log(
        "buy close %s ioc vol=%s offset=%s protect=%s ref=%s ret=%s"
        % (style, volume, offset, limit_price, ref, ret)
    )
    if ret != 0:
        with lock:
            state["orders"][ref]["status"] = "rejected"
            state["orders"][ref]["message"] = "ret=%s" % ret
            state["orders"][ref]["done"] = True
    return ref


def wait_refs(refs, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        with lock:
            finished = all(state["orders"].get(ref, {}).get("done") for ref in refs)
        if refs and finished:
            return
        time.sleep(0.05)


def market_type_failed(refs):
    with lock:
        tracked = [dict(state["orders"].get(ref) or {}) for ref in refs]
    for order in tracked:
        if order.get("style") != "market":
            continue
        if order.get("status") != "rejected":
            continue
        message = str(order.get("message") or "")
        if NOT_TRADING in message:
            continue
        if any(word in message for word in CLOSE_WORDS):
            continue
        return True
    return False


def close_plan(today, yd, total, cap_left):
    use = min(total, cap_left)
    if use <= 0:
        return []
    close_yd = min(yd, use)
    close_today = min(today, use - close_yd)
    if close_yd == 0 and close_today == 0:
        close_yd = use
    legs = []
    if close_yd:
        legs.append((tdapi.THOST_FTDC_OF_CloseYesterday, close_yd))
    if close_today:
        legs.append((tdapi.THOST_FTDC_OF_CloseToday, close_today))
    return legs


def wait_protect(seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        price = protect_price()
        if price > 0:
            return price
        time.sleep(0.05)
    return protect_price()


def main():
    global cfg
    if ACCOUNT not in CONFIGS:
        print("usage: _close_sn_night.py rx000|rc20", flush=True)
        return 2
    cfg = load_config(CONFIGS[ACCOUNT])
    if cfg.get("userid") != ACCOUNT:
        log("config is not %s" % ACCOUNT)
        return 1
    cap = CAPS[ACCOUNT]
    log("armed leftover close cap=%s start=%s style=AnyPrice+IOC+protect fallback=five-level" % (cap, START.strftime("%H:%M:%S")))
    wait_until(LOGIN_AT)

    flow = r"C:\mom_trading\flow_close_sn_night_%s" % ACCOUNT
    md_flow = r"C:\mom_trading\flow_close_sn_night_md_%s" % ACCOUNT
    os.makedirs(flow, exist_ok=True)
    os.makedirs(md_flow, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    front = market_front()
    md = None
    feed = None
    if front:
        md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
        feed = Feed(md)
        md.RegisterSpi(feed)
        md.RegisterFront(front)
        md.Init()
        log("md front %s" % front)
    else:
        log("no md front, market close will fall back if needed")
    if not wait(15):
        log("login timeout")
        return 1
    time.sleep(0.4)
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, next_id())
    if not wait(8):
        log("settlement timeout")
        return 1
    if feed is not None:
        feed.ready.wait(10)

    wait_until(START)
    start_short = None
    target = 0
    closed = 0
    style = "market"
    if wait_protect(15.0) <= 0:
        style = "five"
        log("no protection price at open, falling back to five-level ioc")
    while datetime.now() < STOP and (start_short is None or closed < target):
        rows = query_positions(api)
        today, yd, total, long_pos = sn_short(rows)
        if start_short is None:
            start_short = total
            target = min(start_short, cap)
            log("start short=%s target=%s cap=%s" % (start_short, target, cap))
            if target <= 0:
                log("no leftover sn to close")
                return 0
        if total > start_short and closed < target:
            log("short rose from %s to %s, stop so a new open is not closed" % (start_short, total))
            return 2
        if total <= start_short:
            closed = max(closed, start_short - total)
        log(
            "sn short today=%s yd=%s total=%s long=%s closed=%s target=%s style=%s"
            % (today, yd, total, long_pos, closed, target, style)
        )
        if closed >= target or (total <= 0 and start_short <= cap):
            time.sleep(1.1)
            rows = query_positions(api)
            today, yd, total, long_pos = sn_short(rows)
            if total <= start_short:
                closed = max(closed, start_short - total)
            log("confirm sn short total=%s closed=%s target=%s" % (total, closed, target))
            if closed >= target or total <= 0:
                log("leftover sn closed")
                return 0
            continue
        need = min(total, target - closed)
        legs = close_plan(today, yd, total, need)
        if not legs:
            log("no closeable leftover lots")
            time.sleep(1.0)
            continue
        protect = 0.0
        if style == "market":
            protect = wait_protect(3.0)
            if protect <= 0:
                log("no upper limit yet, retry market next second")
                time.sleep(1.0)
                continue
        refs = []
        for offset, volume in legs:
            if offset == tdapi.THOST_FTDC_OF_Open:
                log("refused open offset")
                return 1
            ref = send_close_ioc(api, offset, volume, style, protect)
            if ref:
                refs.append(ref)
        if not refs:
            time.sleep(1.0)
            continue
        wait_refs(refs, 1.0)
        if style == "market" and market_type_failed(refs):
            style = "five"
            log("market order rejected, falling back to five-level ioc")
        time.sleep(1.0)
        closed_now = 0
        with lock:
            for ref in refs:
                closed_now += int(state["orders"].get(ref, {}).get("traded") or 0)
        closed += closed_now
        log("round traded=%s closed=%s style=%s" % (closed_now, closed, style))

    rows = query_positions(api)
    today, yd, total, long_pos = sn_short(rows)
    if start_short is not None and total <= start_short:
        closed = max(closed, start_short - total)
    log("stopped sn short total=%s closed=%s target=%s" % (total, closed, target))
    return 0 if target <= 0 or closed >= target else 2


if __name__ == "__main__":
    sys.exit(main())
