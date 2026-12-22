# -*- coding: utf-8 -*-
"""Buy-close remaining rx000 SN2702 short. Does not open, and does not touch other legs."""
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

cfg = load_config(r"C:\mom_trading\congfig_rx000.txt")
INSTRUMENT = "sn2702"
TICK = 10.0
THROUGH = 8
done = threading.Event()
lock = threading.Lock()
state = {
    "positions": [],
    "orders": [],
    "front_id": 0,
    "session_id": 0,
    "order_ref": 8000,
    "request_id": 20,
    "closes": {},
    "cancels": {},
}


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
    return steps * TICK


def market_front():
    raw = open(r"C:\mom_trading\congfig_rx000.txt", "rb").read()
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
    return "tcp://101.226.253.150:41213"


class Feed(mdapi.CThostFtdcMdSpi):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.ready = threading.Event()
        self.quote = None

    def OnFrontConnected(self):
        req = mdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        self.api.ReqUserLogin(req, 1)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        print("md login", error_id, flush=True)
        if error_id != 0:
            self.ready.set()
            return
        self.api.SubscribeMarketData([INSTRUMENT.encode("ascii")], 1)

    def OnRtnDepthMarketData(self, data):
        if data is None or decode_text(data.InstrumentID).lower() != INSTRUMENT:
            return
        self.quote = {
            "last": price_or_zero(data.LastPrice),
            "bid": price_or_zero(data.BidPrice1),
            "ask": price_or_zero(data.AskPrice1),
            "lower": price_or_zero(data.LowerLimitPrice),
            "upper": price_or_zero(data.UpperLimitPrice),
        }
        self.ready.set()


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
        print("disconnected", reason, flush=True)
        done.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("authenticate", error_id, message, flush=True)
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
            print("login failed", error_id, message, flush=True)
            os._exit(1)
        state["front_id"] = int(field.FrontID)
        state["session_id"] = int(field.SessionID)
        try:
            state["order_ref"] = max(8000, int(decode_text(field.MaxOrderRef) or "8000"))
        except ValueError:
            state["order_ref"] = 8000
        print("login ok", decode_text(field.TradingDay), "maxref", state["order_ref"], flush=True)
        done.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("settlement", error_id, message, flush=True)
        done.set()

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print("position query failed", error_id, message, flush=True)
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
            print(
                "position %s %s pos=%s today=%s yd=%s"
                % (item["instrument"], item["direction"], item["position"], item["today"], item["yd"]),
                flush=True,
            )
        if is_last:
            done.set()

    def OnRspQryOrder(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print("order query failed", error_id, message, flush=True)
        elif order is not None and decode_text(order.InstrumentID).lower() == INSTRUMENT:
            item = {
                "sys_id": decode_text(order.OrderSysID).strip(),
                "ref": decode_text(order.OrderRef).strip(),
                "direction": decode_text(order.Direction),
                "offset": decode_text(order.CombOffsetFlag)[:1],
                "price": price_or_zero(order.LimitPrice),
                "remain": int(order.VolumeTotal),
                "status": decode_text(order.OrderStatus),
            }
            with lock:
                state["orders"].append(item)
            print(
                "order sys=%s dir=%s offset=%s px=%s remain=%s status=%s"
                % (item["sys_id"], item["direction"], item["offset"], item["price"], item["remain"], item["status"]),
                flush=True,
            )
        if is_last:
            done.set()

    def OnRspOrderAction(self, action, info, request_id, is_last):
        error_id, message = rsp_message(info)
        sys_id = decode_text(action.OrderSysID).strip() if action is not None else ""
        print("cancel rsp", sys_id, error_id, message, flush=True)

    def OnRtnOrder(self, order):
        if order is None:
            return
        sys_id = decode_text(order.OrderSysID).strip()
        ref = decode_text(order.OrderRef).strip()
        status = decode_text(order.OrderStatus)
        traded = int(order.VolumeTraded)
        print(
            "rtn ref=%s sys=%s status=%s traded=%s %s"
            % (ref, sys_id, status, traded, decode_text(order.StatusMsg)),
            flush=True,
        )
        if status in (tdapi.THOST_FTDC_OST_Canceled, "5"):
            with lock:
                state["cancels"][sys_id] = "canceled"
        with lock:
            tracked = state["closes"].get(ref)
        if tracked is not None:
            tracked["status"] = status
            tracked["traded"] = traded
            tracked["sys_id"] = sys_id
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
        print("insert rejected", ref, error_id, message, flush=True)
        with lock:
            tracked = state["closes"].get(ref)
            if tracked is not None:
                tracked["status"] = "rejected"
                tracked["message"] = message
                tracked["done"] = True

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        print("insert error", ref, error_id, message, flush=True)
        with lock:
            tracked = state["closes"].get(ref)
            if tracked is not None:
                tracked["status"] = "rejected"
                tracked["message"] = message
                tracked["done"] = True

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        print(
            "fill %s vol=%s px=%s offset=%s"
            % (decode_text(trade.InstrumentID), int(trade.Volume), trade.Price, decode_text(trade.OffsetFlag)),
            flush=True,
        )


def wait(timeout=8):
    done.clear()
    return done.wait(timeout)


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
            print("position query timeout", attempt, flush=True)
            continue
        with lock:
            last = list(state["positions"])
        if last:
            return last
        print("position query empty", attempt, flush=True)
    return last


def query_orders(api):
    with lock:
        state["orders"] = []
    qry = tdapi.CThostFtdcQryOrderField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    qry.InstrumentID = INSTRUMENT
    api.ReqQryOrder(qry, next_id())
    wait(8)
    with lock:
        return list(state["orders"])


def working_orders():
    with lock:
        rows = list(state["orders"])
    return [item for item in rows if item["remain"] > 0 and item["status"] in ("1", "3", "a")]


def sn_short(rows):
    today = 0
    yd = 0
    total = 0
    for item in rows:
        if item["instrument"] != INSTRUMENT or item["direction"] != "short":
            continue
        today += item["today"]
        yd += item["yd"]
        total += item["position"]
    if today == 0 and yd == 0 and total > 0:
        today = total
    return today, yd, total


def close_price(quote):
    raw = quote.get("ask") or quote.get("last") or 0
    price = raw + THROUGH * TICK
    ceiling = quote.get("upper") or 0
    if ceiling and price > ceiling:
        price = ceiling
    if price <= 0:
        return 0
    return on_tick(price)


def send_close(api, offset, price, volume):
    ref = next_ref()
    with lock:
        state["closes"][ref] = {"ref": ref, "status": "sending", "traded": 0, "volume": volume, "done": False}
    order = tdapi.CThostFtdcInputOrderField()
    order.BrokerID = cfg["broker_id"]
    order.InvestorID = cfg["userid"]
    order.UserID = cfg["userid"]
    order.InstrumentID = INSTRUMENT
    order.ExchangeID = "SHFE"
    order.OrderRef = ref
    order.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
    order.Direction = tdapi.THOST_FTDC_D_Buy
    order.CombOffsetFlag = offset
    order.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
    order.LimitPrice = float(price)
    order.VolumeTotalOriginal = int(volume)
    order.TimeCondition = tdapi.THOST_FTDC_TC_GFD
    order.VolumeCondition = tdapi.THOST_FTDC_VC_AV
    order.MinVolume = 1
    order.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
    order.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
    order.IsAutoSuspend = 0
    order.UserForceClose = 0
    ret = api.ReqOrderInsert(order, next_id())
    print("buy close vol=%s px=%s offset=%s ref=%s ret=%s" % (volume, price, offset, ref, ret), flush=True)
    return ref, ret


def cancel_ref(api, ref, sys_id=""):
    action = tdapi.CThostFtdcInputOrderActionField()
    action.BrokerID = cfg["broker_id"]
    action.InvestorID = cfg["userid"]
    action.UserID = cfg["userid"]
    action.InstrumentID = INSTRUMENT
    action.ExchangeID = "SHFE"
    action.ActionFlag = tdapi.THOST_FTDC_AF_Delete
    if sys_id:
        action.OrderSysID = sys_id
    else:
        action.OrderRef = ref
        action.FrontID = state["front_id"]
        action.SessionID = state["session_id"]
    ret = api.ReqOrderAction(action, next_id())
    print("cancel ref=%s sys=%s ret=%s" % (ref, sys_id, ret), flush=True)


def still_open(now=None):
    now = now or datetime.now()
    minutes = now.hour * 60 + now.minute
    return minutes < 15 * 60


def main():
    print("start", datetime.now().strftime("%H:%M:%S"), "account", cfg.get("userid"), flush=True)
    if cfg.get("userid") != "rx000":
        print("config is not rx000", flush=True)
        os._exit(1)
    front = market_front()
    if not front:
        print("no market front", flush=True)
        os._exit(1)

    md_flow = r"C:\mom_trading\flow_flat_rx000_sn_md"
    os.makedirs(md_flow, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
    feed = Feed(md)
    md.RegisterSpi(feed)
    md.RegisterFront(front)
    md.Init()

    flow = r"C:\mom_trading\flow_flat_rx000_sn"
    os.makedirs(flow, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not wait(15):
        print("login timeout", flush=True)
        os._exit(1)
    time.sleep(0.4)
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, next_id())
    if not wait(8):
        print("settlement timeout", flush=True)
        os._exit(1)
    time.sleep(1.0)

    rows = query_positions(api)
    today, yd, total = sn_short(rows)
    print("sn short today=%s yd=%s total=%s" % (today, yd, total), flush=True)
    if total <= 0:
        print("sn already flat", flush=True)
        os._exit(0)

    time.sleep(1.0)
    query_orders(api)
    pending = working_orders()
    print("working", len(pending), flush=True)
    for item in pending:
        cancel_ref(api, item["ref"], item["sys_id"])
    if pending:
        time.sleep(1.0)
        time.sleep(1.0)
        rows = query_positions(api)
        today, yd, total = sn_short(rows)
        print("after cancel sn short today=%s yd=%s total=%s" % (today, yd, total), flush=True)

    if not feed.ready.wait(8) or not feed.quote:
        print("no quote", flush=True)
        os._exit(1)

    deadline = time.time() + 50
    while time.time() < deadline:
        quote = feed.quote or {}
        print("quote", quote, flush=True)
        rows = query_positions(api)
        today, yd, total = sn_short(rows)
        print("sn short today=%s yd=%s total=%s" % (today, yd, total), flush=True)
        if total <= 0:
            time.sleep(1.1)
            confirm = query_positions(api)
            today, yd, total = sn_short(confirm)
            print("confirm sn short today=%s yd=%s total=%s" % (today, yd, total), flush=True)
            if total <= 0 and confirm == []:
                print("sn closed", flush=True)
                os._exit(0)
            if total <= 0:
                print("sn closed", flush=True)
                os._exit(0)
            continue
        legs = []
        if today:
            legs.append((tdapi.THOST_FTDC_OF_CloseToday, today))
        if yd:
            legs.append((tdapi.THOST_FTDC_OF_CloseYesterday, yd))
        if not legs:
            print("no closeable sn lots", flush=True)
            os._exit(1)
        price = close_price(quote)
        if price <= 0:
            print("refuse price", price, flush=True)
            time.sleep(0.4)
            continue
        refs = []
        for offset, volume in legs:
            ref, ret = send_close(api, offset, price, volume)
            if ret != 0:
                print("insert ret", ret, flush=True)
            refs.append(ref)
        wait_until = time.time() + 2.5
        while time.time() < wait_until:
            with lock:
                finished = all(state["closes"].get(ref, {}).get("done") for ref in refs)
            if finished:
                break
            time.sleep(0.05)
        with lock:
            leftover = [ref for ref in refs if not state["closes"].get(ref, {}).get("done")]
            snapshot = {ref: dict(state["closes"].get(ref) or {}) for ref in refs}
        print("round", snapshot, flush=True)
        for ref in leftover:
            cancel_ref(api, ref, snapshot.get(ref, {}).get("sys_id") or "")
        if leftover:
            time.sleep(0.6)
        time.sleep(1.0)

    rows = query_positions(api)
    today, yd, total = sn_short(rows)
    print("final sn short today=%s yd=%s total=%s" % (today, yd, total), flush=True)
    os._exit(0 if total <= 0 else 2)


if __name__ == "__main__":
    main()
