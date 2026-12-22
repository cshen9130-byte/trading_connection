# -*- coding: utf-8 -*-
"""Read-only positions for one signal account. Does not send orders."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

ACCOUNT = sys.argv[1]
CONFIGS = {
    "rx000": r"C:\mom_trading\congfig_rx000.txt",
    "rc20": r"C:\mom_trading\congfig_rc20.txt",
}
cfg = load_config(CONFIGS[ACCOUNT])
done = threading.Event()
rows = []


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
        print("login", ACCOUNT, error_id, flush=True)
        if error_id != 0:
            os._exit(1)
        done.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        done.set()

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        if position is not None and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            name = "long" if direction == tdapi.THOST_FTDC_PD_Long else "short" if direction == tdapi.THOST_FTDC_PD_Short else direction
            item = "%s %s pos=%s today=%s yd=%s" % (
                decode_text(position.InstrumentID),
                name,
                int(position.Position),
                int(position.TodayPosition),
                int(position.YdPosition),
            )
            rows.append(item)
            print(item, flush=True)
        if is_last:
            done.set()


def wait(timeout=10):
    done.clear()
    return done.wait(timeout)


def main():
    if cfg.get("userid") != ACCOUNT:
        print("config mismatch", flush=True)
        os._exit(1)
    flow = r"C:\mom_trading\flow_pos_%s" % ACCOUNT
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
    api.ReqSettlementInfoConfirm(req, 3)
    if not wait(10):
        print("settlement timeout", flush=True)
        os._exit(1)
    time.sleep(1.1)
    qry = tdapi.CThostFtdcQryInvestorPositionField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    api.ReqQryInvestorPosition(qry, 4)
    wait(8)
    print("position_rows", len(rows), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
