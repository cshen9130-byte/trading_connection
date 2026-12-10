# -*- coding: utf-8 -*-
"""One-time: cancel the resting rb2701 sell, then sell-close the long if it is in profit."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
OPEN_PX = 3048.0
INSTRUMENT = "rb2701"
done = threading.Event()
lock = threading.Lock()
state = {
    "orders": [],
    "positions": [],
    "quote": None,
    "front_id": 0,
    "session_id": 0,
    "order_ref": 8000,
    "request_id": 0,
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


class Spi(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api):
        super().__init__()
        self.api = api

    def OnFrontConnected(self):
        print("connected", flush=True)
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
                "front": int(order.FrontID),
                "session": int(order.SessionID),
                "direction": decode_text(order.Direction),
                "offset": decode_text(order.CombOffsetFlag)[:1],
                "price": price_or_zero(order.LimitPrice),
                "original": int(order.VolumeTotalOriginal),
                "traded": int(order.VolumeTraded),
                "remain": int(order.VolumeTotal),
                "status": decode_text(order.OrderStatus),
            }
            with lock:
                state["orders"].append(item)
            print(
                "order sys=%s ref=%s dir=%s offset=%s px=%s remain=%s status=%s"
                % (item["sys_id"], item["ref"], item["direction"], item["offset"], item["price"], item["remain"], item["status"]),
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
                "profit": float(position.PositionProfit),
            }
            with lock:
                state["positions"].append(item)
            print("position", item, flush=True)
        if is_last:
            done.set()

    def OnRspQryDepthMarketData(self, data, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if data is not None and error_id == 0:
            state["quote"] = {
                "last": price_or_zero(data.LastPrice),
                "bid": price_or_zero(data.BidPrice1),
                "ask": price_or_zero(data.AskPrice1),
                "bid_vol": int(data.BidVolume1),
                "ask_vol": int(data.AskVolume1),
            }
            quote = state["quote"]
            print(
                "quote last=%s bid=%sx%s ask=%sx%s" % (quote["last"], quote["bid"], quote["bid_vol"], quote["ask"], quote["ask_vol"]),
                flush=True,
            )
        elif error_id != 0:
            print("quote failed", error_id, message, flush=True)
        if is_last:
            done.set()

    def OnRspOrderAction(self, action, info, request_id, is_last):
        error_id, message = rsp_message(info)
        sys_id = decode_text(action.OrderSysID).strip() if action is not None else ""
        print("cancel rsp", sys_id, error_id, message, flush=True)

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef).strip()
        print(
            "rtn ref=%s status=%s traded=%s %s" % (ref, decode_text(order.OrderStatus), int(order.VolumeTraded), decode_text(order.StatusMsg)),
            flush=True,
        )
        with lock:
            tracked = state["closes"].get(ref)
        if tracked is not None:
            tracked["status"] = decode_text(order.OrderStatus)
            tracked["traded"] = int(order.VolumeTraded)
            if tracked["status"] in (tdapi.THOST_FTDC_OST_AllTraded, tdapi.THOST_FTDC_OST_Canceled, "5", "0"):
                done.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        print("insert rejected", ref, error_id, message, flush=True)
        done.set()

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef).strip() if order is not None else ""
        print("insert error", ref, error_id, message, flush=True)
        done.set()

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        print(
            "fill %s %s vol=%s px=%s" % (decode_text(trade.InstrumentID), decode_text(trade.Direction), int(trade.Volume), trade.Price),
            flush=True,
        )


def wait(timeout=8):
    done.clear()
    return done.wait(timeout)


def cancel(api, order):
    req = tdapi.CThostFtdcInputOrderActionField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    req.UserID = cfg["userid"]
    req.InstrumentID = INSTRUMENT
    req.ExchangeID = "SHFE"
    req.OrderSysID = order["sys_id"]
    req.ActionFlag = tdapi.THOST_FTDC_AF_Delete
    ret = api.ReqOrderAction(req, next_id())
    print("cancel sys=%s px=%s ret=%s" % (order["sys_id"], order["price"], ret), flush=True)
    return ret


def sell_close(api, price):
    state["order_ref"] += 1
    ref = str(state["order_ref"])
    state["closes"][ref] = {"status": "sending", "traded": 0}
    req = tdapi.CThostFtdcInputOrderField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    req.UserID = cfg["userid"]
    req.InstrumentID = INSTRUMENT
    req.ExchangeID = "SHFE"
    req.OrderRef = ref
    req.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
    req.Direction = tdapi.THOST_FTDC_D_Sell
    req.CombOffsetFlag = tdapi.THOST_FTDC_OF_CloseToday
    req.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
    req.LimitPrice = float(price)
    req.VolumeTotalOriginal = 1
    req.TimeCondition = tdapi.THOST_FTDC_TC_GFD
    req.VolumeCondition = tdapi.THOST_FTDC_VC_AV
    req.MinVolume = 1
    req.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
    req.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
    req.IsAutoSuspend = 0
    req.UserForceClose = 0
    ret = api.ReqOrderInsert(req, next_id())
    print("sell close-today 1 @ %s ref=%s ret=%s" % (price, ref, ret), flush=True)
    return ref, ret


def main():
    flow = r"C:\mom_trading\flow_flat_rb"
    os.makedirs(flow, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not wait(20):
        print("login timeout", flush=True)
        os._exit(1)
    time.sleep(1.0)
    done.clear()
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, next_id())
    wait(10)

    time.sleep(1.1)
    done.clear()
    qry = tdapi.CThostFtdcQryOrderField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    qry.InstrumentID = INSTRUMENT
    print("query orders", api.ReqQryOrder(qry, next_id()), flush=True)
    wait(8)

    working = (
        tdapi.THOST_FTDC_OST_NoTradeQueueing,
        tdapi.THOST_FTDC_OST_PartTradedQueueing,
        "3",
        "1",
    )
    with lock:
        orders = list(state["orders"])
    for order in orders:
        if (
            order["status"] in working
            and order["remain"] > 0
            and order["direction"] == tdapi.THOST_FTDC_D_Sell
            and order["offset"] == tdapi.THOST_FTDC_OF_Open
        ):
            cancel(api, order)
    time.sleep(1.1)

    done.clear()
    pos = tdapi.CThostFtdcQryInvestorPositionField()
    pos.BrokerID = cfg["broker_id"]
    pos.InvestorID = cfg["userid"]
    pos.InstrumentID = INSTRUMENT
    print("query position", api.ReqQryInvestorPosition(pos, next_id()), flush=True)
    wait(8)
    time.sleep(1.1)
    done.clear()
    md = tdapi.CThostFtdcQryDepthMarketDataField()
    md.ExchangeID = "SHFE"
    md.InstrumentID = INSTRUMENT
    print("query quote", api.ReqQryDepthMarketData(md, next_id()), flush=True)
    wait(8)

    with lock:
        positions = list(state["positions"])
    quote = state["quote"] or {}
    long_today = sum(item["today"] for item in positions if item["direction"] == "long")
    bid = quote.get("bid") or 0
    print("long_today", long_today, "bid", bid, "open", OPEN_PX, flush=True)
    if long_today < 1:
        print("no long today to close", flush=True)
        os._exit(0)
    if bid <= OPEN_PX:
        print("bid is not above the open price, leave the long", flush=True)
        os._exit(0)
    ref, ret = sell_close(api, bid)
    if ret != 0:
        os._exit(1)
    wait(8)
    print("finished", state["closes"].get(ref), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
