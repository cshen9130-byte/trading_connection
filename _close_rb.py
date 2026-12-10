# -*- coding: utf-8 -*-
"""Sell-close the rb2701 long only at a price above its 3048 open."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
OPEN_PX = 3048.0
INSTRUMENT = "rb2701"
MD_FRONT = "tcp://101.226.253.150:41213"


def price_or_zero(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number > 1e100 or number <= 0:
        return 0.0
    return number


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
        encoded = [INSTRUMENT.encode("ascii")]
        self.api.SubscribeMarketData(encoded, 1)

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
        self.ready = threading.Event()
        self.settled = threading.Event()
        self.done = threading.Event()
        self.ref = ""
        self.status = ""
        self.traded = 0

    def OnFrontConnected(self):
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.AppID = cfg["appid"]
        req.AuthCode = cfg["auth_code"]
        self.api.ReqAuthenticate(req, 1)

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print("authenticate failed", error_id, message, flush=True)
            os._exit(1)
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        self.api.ReqUserLogin(req, 2)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("login", error_id, message, flush=True)
        if error_id != 0:
            os._exit(1)
        self.ready.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("settlement", error_id, message, flush=True)
        self.settled.set()

    def OnRtnOrder(self, order):
        if order is None or decode_text(order.OrderRef).strip() != self.ref:
            return
        self.status = decode_text(order.OrderStatus)
        self.traded = int(order.VolumeTraded)
        print("rtn", self.ref, self.status, self.traded, decode_text(order.StatusMsg), flush=True)
        if self.status in (tdapi.THOST_FTDC_OST_AllTraded, tdapi.THOST_FTDC_OST_Canceled, "0", "5"):
            self.done.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("insert rejected", error_id, message, flush=True)
        self.done.set()

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        print("insert error", error_id, message, flush=True)
        self.done.set()

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        print("fill", decode_text(trade.InstrumentID), int(trade.Volume), trade.Price, flush=True)


def main():
    md_flow = r"C:\mom_trading\flow_flat_md"
    os.makedirs(md_flow, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
    feed = Feed(md)
    md.RegisterSpi(feed)
    md.RegisterFront(MD_FRONT)
    md.Init()
    if not feed.ready.wait(12) or not feed.quote:
        print("no quote", flush=True)
        os._exit(1)
    quote = feed.quote
    bid = quote["bid"]
    if bid > OPEN_PX:
        price = bid
    elif quote["last"] > OPEN_PX:
        price = OPEN_PX + 1
    else:
        print("not in profit, last=%s bid=%s" % (quote["last"], bid), flush=True)
        os._exit(0)
    print("close price", price, flush=True)

    flow = r"C:\mom_trading\flow_flat_close"
    os.makedirs(flow, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not spi.ready.wait(15):
        print("login timeout", flush=True)
        os._exit(1)
    time.sleep(1.0)
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, 3)
    if not spi.settled.wait(10):
        print("settlement timeout", flush=True)
        os._exit(1)

    spi.ref = "8101"
    order = tdapi.CThostFtdcInputOrderField()
    order.BrokerID = cfg["broker_id"]
    order.InvestorID = cfg["userid"]
    order.UserID = cfg["userid"]
    order.InstrumentID = INSTRUMENT
    order.ExchangeID = "SHFE"
    order.OrderRef = spi.ref
    order.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
    order.Direction = tdapi.THOST_FTDC_D_Sell
    order.CombOffsetFlag = tdapi.THOST_FTDC_OF_CloseToday
    order.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
    order.LimitPrice = float(price)
    order.VolumeTotalOriginal = 1
    order.TimeCondition = tdapi.THOST_FTDC_TC_GFD
    order.VolumeCondition = tdapi.THOST_FTDC_VC_AV
    order.MinVolume = 1
    order.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
    order.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
    order.IsAutoSuspend = 0
    order.UserForceClose = 0
    ret = api.ReqOrderInsert(order, 4)
    print("sell close-today 1 @ %s ret=%s" % (price, ret), flush=True)
    if ret != 0:
        os._exit(1)
    spi.done.wait(8)
    print("result status=%s traded=%s" % (spi.status, spi.traded), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
