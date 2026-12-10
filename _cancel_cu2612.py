# -*- coding: utf-8 -*-
"""Cancel the working cu2612 sell that is still in the queue."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
INSTRUMENT = "cu2612"
TARGET = "536877934"
done = threading.Event()
lock = threading.Lock()
state = {"orders": [], "request_id": 20, "final": ""}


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
        if error_id != 0:
            state["final"] = "rejected"
            done.set()

    def OnRtnOrder(self, order):
        if order is None:
            return
        sys_id = decode_text(order.OrderSysID).strip()
        status = decode_text(order.OrderStatus)
        print(
            "rtn sys=%s status=%s traded=%s %s"
            % (sys_id, status, int(order.VolumeTraded), decode_text(order.StatusMsg)),
            flush=True,
        )
        if sys_id == TARGET and status in (tdapi.THOST_FTDC_OST_Canceled, "5"):
            state["final"] = "canceled"
            done.set()

    def OnErrRtnOrderAction(self, action, info):
        error_id, message = rsp_message(info)
        print("cancel error", error_id, message, flush=True)
        state["final"] = "rejected"
        done.set()


def wait(timeout=8):
    done.clear()
    return done.wait(timeout)


def main():
    flow = r"C:\mom_trading\flow_cancel_cu"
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
    confirm = tdapi.CThostFtdcSettlementInfoConfirmField()
    confirm.BrokerID = cfg["broker_id"]
    confirm.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(confirm, next_id())
    if not wait(10):
        print("settlement timeout", flush=True)
        os._exit(1)
    time.sleep(1.0)
    qry = tdapi.CThostFtdcQryOrderField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    qry.InstrumentID = INSTRUMENT
    api.ReqQryOrder(qry, next_id())
    wait(8)
    working = [
        item for item in state["orders"]
        if item["sys_id"] == TARGET and item["remain"] > 0 and item["status"] in ("1", "3")
    ]
    if not working:
        print("not working", flush=True)
        os._exit(0)
    order = working[0]
    req = tdapi.CThostFtdcInputOrderActionField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    req.UserID = cfg["userid"]
    req.InstrumentID = INSTRUMENT
    req.ExchangeID = "SHFE"
    req.OrderSysID = order["sys_id"]
    req.ActionFlag = tdapi.THOST_FTDC_AF_Delete
    ret = api.ReqOrderAction(req, next_id())
    print("cancel sys=%s px=%s remain=%s ret=%s" % (order["sys_id"], order["price"], order["remain"], ret), flush=True)
    if ret != 0:
        os._exit(1)
    wait(8)
    print("result", state["final"] or "sent", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
