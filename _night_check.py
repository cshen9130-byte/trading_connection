# -*- coding: utf-8 -*-
"""Read-only: working rx222 orders, and follower lines since the last arm."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
done = threading.Event()
orders = []
WORKING = set("13")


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
        print("login", error_id, decode_text(field.TradingDay) if field else "", flush=True)
        if error_id != 0:
            os._exit(1)
        done.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        done.set()

    def OnRspQryOrder(self, order, info, request_id, is_last):
        if order is not None:
            status = decode_text(order.OrderStatus)
            remain = int(order.VolumeTotal)
            item = (
                decode_text(order.InstrumentID),
                decode_text(order.Direction),
                decode_text(order.CombOffsetFlag)[:1],
                price_or_zero(order.LimitPrice),
                remain,
                status,
                decode_text(order.OrderSysID).strip(),
            )
            if status in WORKING and remain > 0:
                orders.append(item)
                print("WORKING", item, flush=True)
        if is_last:
            done.set()


def main():
    flow = r"C:\mom_trading\flow_night_check"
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
    qry = tdapi.CThostFtdcQryOrderField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    api.ReqQryOrder(qry, 4)
    done.wait(8)
    print("working_count", len(orders), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
