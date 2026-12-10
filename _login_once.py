# -*- coding: utf-8 -*-
"""One login attempt with congfig_rx222.txt. Exits on the first result."""
import os
import sys
import threading

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
print("userid", cfg["userid"], "appid", cfg["appid"], "front", cfg["trade_front"], flush=True)
print("api", tdapi.CThostFtdcTraderApi.GetApiVersion(), flush=True)
done = threading.Event()
result = {"error": ""}


class Spi(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.n = 0

    def next_id(self):
        self.n += 1
        return self.n

    def OnFrontConnected(self):
        print("connected", flush=True)
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.AppID = cfg["appid"]
        req.AuthCode = cfg["auth_code"]
        print("authenticate sent", self.api.ReqAuthenticate(req, self.next_id()), flush=True)

    def OnFrontDisconnected(self, reason):
        result["error"] = "disconnected %s" % reason
        print(result["error"], flush=True)
        os._exit(1)

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("authenticate", error_id, message, flush=True)
        if error_id != 0:
            os._exit(1)
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        print("login sent", self.api.ReqUserLogin(req, self.next_id()), flush=True)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print("login failed", error_id, message, flush=True)
            os._exit(1)
        print(
            "login ok day=%s front=%s session=%s"
            % (decode_text(field.TradingDay), field.FrontID, field.SessionID),
            flush=True,
        )
        os._exit(0)


flow = r"C:\mom_trading\flow_rx222_check"
os.makedirs(flow, exist_ok=True)
api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
spi = Spi(api)
api.RegisterSpi(spi)
api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
api.RegisterFront(cfg["trade_front"])
api.Init()
if not done.wait(20):
    print("timed out", flush=True)
    os._exit(1)
