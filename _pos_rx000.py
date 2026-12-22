# -*- coding: utf-8 -*-
"""Read-only rx000 positions and sn2702 orders. Does not send orders."""
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx000.txt")
done = threading.Event()
positions = []
orders = []
trades = []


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
            item = "%s %s pos=%s today=%s yd=%s" % (
                decode_text(position.InstrumentID),
                name,
                int(position.Position),
                int(position.TodayPosition),
                int(position.YdPosition),
            )
            positions.append(item)
            print(item, flush=True)
        if is_last:
            done.set()

    def OnRspQryOrder(self, order, info, request_id, is_last):
        if order is not None and decode_text(order.InstrumentID).lower() == "sn2702":
            item = "order sys=%s dir=%s offset=%s px=%s vol=%s traded=%s remain=%s status=%s time=%s" % (
                decode_text(order.OrderSysID).strip(),
                decode_text(order.Direction),
                decode_text(order.CombOffsetFlag)[:1],
                order.LimitPrice,
                int(order.VolumeTotalOriginal),
                int(order.VolumeTraded),
                int(order.VolumeTotal),
                decode_text(order.OrderStatus),
                decode_text(order.InsertTime),
            )
            orders.append(item)
            print(item, flush=True)
        if is_last:
            done.set()

    def OnRspQryTrade(self, trade, info, request_id, is_last):
        if trade is not None and decode_text(trade.InstrumentID).lower() == "sn2702":
            item = "trade sys=%s dir=%s offset=%s px=%s vol=%s time=%s" % (
                decode_text(trade.OrderSysID).strip(),
                decode_text(trade.Direction),
                decode_text(trade.OffsetFlag),
                trade.Price,
                int(trade.Volume),
                decode_text(trade.TradeTime),
            )
            trades.append(item)
            print(item, flush=True)
        if is_last:
            done.set()


def wait(timeout=10):
    done.clear()
    return done.wait(timeout)


def main():
    if cfg.get("userid") != "rx000":
        print("config is not rx000", flush=True)
        os._exit(1)
    flow = r"C:\mom_trading\flow_pos_rx000"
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
    print("position_rows", len(positions), flush=True)
    time.sleep(1.1)
    oq = tdapi.CThostFtdcQryOrderField()
    oq.BrokerID = cfg["broker_id"]
    oq.InvestorID = cfg["userid"]
    oq.InstrumentID = "sn2702"
    api.ReqQryOrder(oq, 5)
    wait(8)
    print("sn_orders", len(orders), flush=True)
    time.sleep(1.1)
    tq = tdapi.CThostFtdcQryTradeField()
    tq.BrokerID = cfg["broker_id"]
    tq.InvestorID = cfg["userid"]
    tq.InstrumentID = "sn2702"
    api.ReqQryTrade(tq, 6)
    wait(8)
    print("sn_trades", len(trades), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
