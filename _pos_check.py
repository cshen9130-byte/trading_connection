# -*- coding: utf-8 -*-
"""Read-only rx222 positions. Does not send orders."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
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
        print("login", error_id, flush=True)
        if error_id != 0:
            os._exit(1)
        done.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        done.set()

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        if position is not None and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            name = "long" if direction == tdapi.THOST_FTDC_PD_Long else "short" if direction == tdapi.THOST_FTDC_PD_Short else direction
            item = "%s %s pos=%s today=%s" % (
                decode_text(position.InstrumentID),
                name,
                int(position.Position),
                int(position.TodayPosition),
            )
            rows.append(item)
            print(item, flush=True)
        if is_last:
            done.set()


def main():
    flow = r"C:\mom_trading\flow_pos_check"
    os.makedirs(flow, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not done.wait(15):
        print("login timeout", flush=True)
        os._exit(1)
    done.clear()
    time.sleep(1.0)
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, 3)
    if not done.wait(10):
        print("settlement timeout", flush=True)
        os._exit(1)
    done.clear()
    time.sleep(1.1)
    qry = tdapi.CThostFtdcQryInvestorPositionField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    api.ReqQryInvestorPosition(qry, 4)
    done.wait(8)
    print("position_rows", len(rows), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
