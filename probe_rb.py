"""List rb instruments and try the market-data front. Does not send orders."""

import os
import sys
import threading
import time

from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi

from query_balance import decode_text, load_config, rsp_message

HERE = os.path.dirname(os.path.abspath(__file__))
FLOW_TD = os.path.join(HERE, "flow_probe_td")
FLOW_MD = os.path.join(HERE, "flow_probe_md")


class Probe(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.request_id = 0
        self.ready = threading.Event()
        self.error = None
        self.instruments = []
        self.instrument_event = threading.Event()
        self.quote_event = threading.Event()
        self.quote = None

    def next_id(self):
        self.request_id += 1
        return self.request_id

    def OnFrontConnected(self):
        print("td connected", flush=True)
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.AppID = self.cfg["appid"]
        req.AuthCode = self.cfg["auth_code"]
        self.api.ReqAuthenticate(req, self.next_id())

    def OnFrontDisconnected(self, reason):
        print(f"td disconnected {reason}", flush=True)
        self.error = f"disconnected {reason}"
        self.ready.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print(f"td auth {error_id} {message}", flush=True)
        if error_id != 0:
            self.error = message
            self.ready.set()
            return
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        self.api.ReqUserLogin(req, self.next_id())

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print(f"td login {error_id} {message}", flush=True)
        if error_id != 0:
            self.error = message
        self.ready.set()

    def OnRspQryInstrument(self, data, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0 and not self.instruments:
            print(f"instrument query {error_id} {message}", flush=True)
        if data is not None:
            instrument = decode_text(data.InstrumentID)
            product = decode_text(data.ProductID)
            if instrument.lower().startswith("rb"):
                self.instruments.append(
                    f"{instrument} product={product} exchange={decode_text(data.ExchangeID)} "
                    f"tick={float(data.PriceTick):.4f} expire={decode_text(data.ExpireDate)}"
                )
        if is_last:
            self.instrument_event.set()

    def OnRspQryDepthMarketData(self, data, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print(f"depth rsp error={error_id} {message} data={'yes' if data else 'no'} last={is_last}", flush=True)
        if data is not None:
            self.quote = (
                f"{decode_text(data.InstrumentID)} last={data.LastPrice} "
                f"bid={data.BidPrice1}x{data.BidVolume1} ask={data.AskPrice1}x{data.AskVolume1} "
                f"vol={data.Volume}"
            )
            print("depth " + self.quote, flush=True)
        if is_last:
            self.quote_event.set()


class MdSpi(mdapi.CThostFtdcMdSpi):
    def __init__(self, api, cfg, instrument):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.instrument = instrument
        self.done = threading.Event()
        self.ticks = []

    def OnFrontConnected(self):
        print("md connected", flush=True)
        req = mdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        self.api.ReqUserLogin(req, 1)

    def OnFrontDisconnected(self, reason):
        print(f"md disconnected {reason}", flush=True)
        self.done.set()

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        message = "" if info is None else decode_text(info.ErrorMsg)
        print(f"md login {error_id} {message}", flush=True)
        if error_id == 0:
            self.api.SubscribeMarketData([self.instrument], 1)

    def OnRspSubMarketData(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        message = "" if info is None else decode_text(info.ErrorMsg)
        instrument = decode_text(field.InstrumentID) if field is not None else ""
        print(f"md subscribe {instrument} {error_id} {message}", flush=True)

    def OnRtnDepthMarketData(self, data):
        if data is None:
            return
        text = (
            f"{decode_text(data.InstrumentID)} last={data.LastPrice} "
            f"bid={data.BidPrice1}x{data.BidVolume1} ask={data.AskPrice1}x{data.AskVolume1} "
            f"vol={data.Volume}"
        )
        print("tick " + text, flush=True)
        self.ticks.append(text)
        self.done.set()


def main():
    cfg = load_config(sys.argv[1])
    md_front = sys.argv[2] if len(sys.argv) > 2 else "tcp://101.226.253.150:41213"
    os.makedirs(FLOW_TD, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(FLOW_TD + os.sep)
    spi = Probe(api, cfg)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.SubscribePublicTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not spi.ready.wait(20) or spi.error:
        print(spi.error or "td login timeout", flush=True)
        os._exit(1)

    time.sleep(1.1)
    req = tdapi.CThostFtdcQryInstrumentField()
    req.InstrumentID = "rb2701"
    ret = api.ReqQryInstrument(req, spi.next_id())
    print(f"ReqQryInstrument rb2701 ret={ret}", flush=True)
    spi.instrument_event.wait(10)
    for line in spi.instruments:
        print("instrument " + line, flush=True)
    if not spi.instruments:
        print("rb2701 not returned; querying product rb", flush=True)
        spi.instrument_event.clear()
        time.sleep(1.1)
        req = tdapi.CThostFtdcQryInstrumentField()
        req.ProductID = "rb"
        ret = api.ReqQryInstrument(req, spi.next_id())
        print(f"ReqQryInstrument product rb ret={ret}", flush=True)
        spi.instrument_event.wait(20)
        for line in spi.instruments:
            print("instrument " + line, flush=True)

    time.sleep(1.1)
    spi.quote_event.clear()
    req = tdapi.CThostFtdcQryDepthMarketDataField()
    req.InstrumentID = "rb2701"
    ret = api.ReqQryDepthMarketData(req, spi.next_id())
    print(f"ReqQryDepthMarketData rb2701 no exchange ret={ret}", flush=True)
    spi.quote_event.wait(8)

    os.makedirs(FLOW_MD, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(FLOW_MD + os.sep)
    md_spi = MdSpi(md, cfg, "rb2701")
    md.RegisterSpi(md_spi)
    md.RegisterFront(md_front)
    print(f"md front {md_front}", flush=True)
    md.Init()
    md_spi.done.wait(15)
    if not md_spi.ticks:
        print("no md tick", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
