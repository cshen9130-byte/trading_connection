# -*- coding: utf-8 -*-
"""Read-only SN2702 close orders for rx000 and rc20. Does not send orders."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

ACCOUNT = sys.argv[1] if len(sys.argv) > 1 else "rx000"
CONFIGS = {
    "rx000": r"C:\mom_trading\congfig_rx000.txt",
    "rc20": r"C:\mom_trading\congfig_rc20.txt",
}
cfg = load_config(CONFIGS[ACCOUNT])
done = threading.Event()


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

    def OnRspQryOrder(self, order, info, request_id, is_last):
        if order is not None and decode_text(order.InstrumentID).lower() == "sn2702":
            print(
                "order sys=%s ref=%s dir=%s offset=%s px=%s vol=%s traded=%s remain=%s status=%s insert=%s update=%s cancel=%s msg=%s"
                % (
                    decode_text(order.OrderSysID).strip(),
                    decode_text(order.OrderRef).strip(),
                    decode_text(order.Direction),
                    decode_text(order.CombOffsetFlag)[:1],
                    order.LimitPrice,
                    int(order.VolumeTotalOriginal),
                    int(order.VolumeTraded),
                    int(order.VolumeTotal),
                    decode_text(order.OrderStatus),
                    decode_text(order.InsertTime),
                    decode_text(order.UpdateTime),
                    decode_text(order.CancelTime),
                    decode_text(order.StatusMsg),
                ),
                flush=True,
            )
        if is_last:
            done.set()

    def OnRspQryTrade(self, trade, info, request_id, is_last):
        if trade is not None and decode_text(trade.InstrumentID).lower() == "sn2702":
            print(
                "trade sys=%s dir=%s offset=%s px=%s vol=%s time=%s"
                % (
                    decode_text(trade.OrderSysID).strip(),
                    decode_text(trade.Direction),
                    decode_text(trade.OffsetFlag),
                    trade.Price,
                    int(trade.Volume),
                    decode_text(trade.TradeTime),
                ),
                flush=True,
            )
        if is_last:
            done.set()


def wait(timeout=10):
    done.clear()
    return done.wait(timeout)


def main():
    if cfg.get("userid") != ACCOUNT:
        print("config mismatch", cfg.get("userid"), ACCOUNT, flush=True)
        os._exit(1)
    flow = r"C:\mom_trading\flow_sn_close_%s" % ACCOUNT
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
    oq = tdapi.CThostFtdcQryOrderField()
    oq.BrokerID = cfg["broker_id"]
    oq.InvestorID = cfg["userid"]
    oq.InstrumentID = "sn2702"
    api.ReqQryOrder(oq, 4)
    wait(8)
    time.sleep(1.1)
    tq = tdapi.CThostFtdcQryTradeField()
    tq.BrokerID = cfg["broker_id"]
    tq.InvestorID = cfg["userid"]
    tq.InstrumentID = "sn2702"
    api.ReqQryTrade(tq, 5)
    wait(8)
    os._exit(0)


if __name__ == "__main__":
    main()
