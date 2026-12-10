# -*- coding: utf-8 -*-
"""Buy-close the cu2701 short only below its 93930 sale."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
OPEN_PX = 93930.0
TICK = 10.0
INSTRUMENT = "cu2701"
MD_FRONT = "tcp://101.226.253.150:41213"
done = threading.Event()
lock = threading.Lock()
state = {
    "orders": [],
    "positions": [],
    "front_id": 0,
    "session_id": 0,
    "request_id": 10,
    "closes": {},
}


def next_id():
    state["request_id"] += 1
    return state["request_id"]


def price_or_zero(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number > 1e100 or number <= 0:
        return 0.0
    return number


def close_price(quote):
    ask = quote["ask"] if quote else 0.0
    if 0 < ask < OPEN_PX:
        stepped = int(ask / TICK) * TICK
        if 0 < stepped < OPEN_PX:
            return stepped
    return OPEN_PX - TICK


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
        if data is None or decode_text(data.InstrumentID) != INSTRUMENT:
            return
        self.quote = {
            "last": price_or_zero(data.LastPrice),
            "bid": price_or_zero(data.BidPrice1),
            "ask": price_or_zero(data.AskPrice1),
        }
        print("quote", self.quote, flush=True)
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
        print("login ok", decode_text(field.TradingDay), flush=True)
        done.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("settlement", error_id, message, flush=True)
        done.set()

    def OnRspQryOrder(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print("order query failed", error_id, message, flush=True)
        elif order is not None and decode_text(order.InstrumentID) == INSTRUMENT:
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

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print("position query failed", error_id, message, flush=True)
        elif position is not None and decode_text(position.InstrumentID) == INSTRUMENT and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            name = "long" if direction == tdapi.THOST_FTDC_PD_Long else "short" if direction == tdapi.THOST_FTDC_PD_Short else direction
            item = {
                "direction": name,
                "position": int(position.Position),
                "today": int(position.TodayPosition),
            }
            with lock:
                state["positions"].append(item)
            print("position", item, flush=True)
        if is_last:
            done.set()

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef).strip()
        print(
            "rtn ref=%s status=%s traded=%s %s"
            % (ref, decode_text(order.OrderStatus), int(order.VolumeTraded), decode_text(order.StatusMsg)),
            flush=True,
        )
        with lock:
            tracked = state["closes"].get(ref)
        if tracked is not None:
            tracked["status"] = decode_text(order.OrderStatus)
            tracked["traded"] = int(order.VolumeTraded)
            if tracked["status"] in (tdapi.THOST_FTDC_OST_AllTraded, tdapi.THOST_FTDC_OST_Canceled, "0", "5"):
                done.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("insert rejected", error_id, message, flush=True)
        done.set()

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        print("insert error", error_id, message, flush=True)
        done.set()

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        print(
            "fill %s vol=%s px=%s" % (decode_text(trade.InstrumentID), int(trade.Volume), trade.Price),
            flush=True,
        )


def wait(timeout=8):
    done.clear()
    return done.wait(timeout)


def main():
    md_flow = r"C:\mom_trading\flow_flat_cu_md"
    os.makedirs(md_flow, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
    feed = Feed(md)
    md.RegisterSpi(feed)
    md.RegisterFront(MD_FRONT)
    md.Init()
    if not feed.ready.wait(12) or not feed.quote:
        print("no quote", flush=True)
        os._exit(1)
    price = close_price(feed.quote)
    if not (0 < price < OPEN_PX):
        print("refuse price", price, flush=True)
        os._exit(1)
    print("close price", price, "quote", feed.quote, flush=True)

    flow = r"C:\mom_trading\flow_flat_cu"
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
    time.sleep(1.0)
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, next_id())
    if not wait(10):
        print("settlement timeout", flush=True)
        os._exit(1)
    time.sleep(1.0)
    qry = tdapi.CThostFtdcQryInvestorPositionField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    qry.InstrumentID = INSTRUMENT
    api.ReqQryInvestorPosition(qry, next_id())
    wait(8)
    time.sleep(1.0)
    order_qry = tdapi.CThostFtdcQryOrderField()
    order_qry.BrokerID = cfg["broker_id"]
    order_qry.InvestorID = cfg["userid"]
    order_qry.InstrumentID = INSTRUMENT
    api.ReqQryOrder(order_qry, next_id())
    wait(8)

    short = 0
    for item in state["positions"]:
        if item["direction"] == "short":
            short += item["today"] or item["position"]
    working = [
        item for item in state["orders"]
        if item["direction"] == tdapi.THOST_FTDC_D_Buy
        and item["offset"] in (tdapi.THOST_FTDC_OF_CloseToday, tdapi.THOST_FTDC_OF_Close)
        and item["status"] in ("1", "3")
        and item["remain"] > 0
        and item["price"] < OPEN_PX
    ]
    print("short", short, "working closes", len(working), flush=True)
    if short < 1:
        print("no short to close", flush=True)
        os._exit(0)
    if working:
        print("close already working", working, flush=True)
        os._exit(0)

    ref = "8201"
    state["closes"][ref] = {"status": "sending", "traded": 0}
    order = tdapi.CThostFtdcInputOrderField()
    order.BrokerID = cfg["broker_id"]
    order.InvestorID = cfg["userid"]
    order.UserID = cfg["userid"]
    order.InstrumentID = INSTRUMENT
    order.ExchangeID = "SHFE"
    order.OrderRef = ref
    order.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
    order.Direction = tdapi.THOST_FTDC_D_Buy
    order.CombOffsetFlag = tdapi.THOST_FTDC_OF_CloseToday
    order.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
    order.LimitPrice = float(price)
    order.VolumeTotalOriginal = int(short)
    order.TimeCondition = tdapi.THOST_FTDC_TC_GFD
    order.VolumeCondition = tdapi.THOST_FTDC_VC_AV
    order.MinVolume = 1
    order.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
    order.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
    order.IsAutoSuspend = 0
    order.UserForceClose = 0
    ret = api.ReqOrderInsert(order, next_id())
    print("buy close-today %s @ %s ref=%s ret=%s" % (short, price, ref, ret), flush=True)
    if ret != 0:
        os._exit(1)
    wait(8)
    tracked = state["closes"][ref]
    print("result status=%s traded=%s" % (tracked["status"], tracked["traded"]), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
