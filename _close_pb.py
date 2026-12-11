# -*- coding: utf-8 -*-
"""Cancel the resting pb2701 sell and close the rx222 long at the bid."""
import json
import os
import sys
import threading
import time

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi
from query_balance import decode_text, load_config, rsp_message

cfg = load_config(r"C:\mom_trading\congfig_rx222.txt")
INSTRUMENT = "pb2701"
TICK = 5.0
MD_FRONT = "tcp://101.226.253.150:41213"
OPENED = r"C:\mom_trading\follow_opened.json"
done = threading.Event()
lock = threading.Lock()
state = {
    "orders": [],
    "positions": [],
    "request_id": 30,
    "cancels": {},
    "close": {},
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


def on_tick(value):
    steps = int(round(float(value) / TICK))
    return steps * TICK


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
        self.api.SubscribeMarketData([INSTRUMENT.encode("ascii")], 1)

    def OnRtnDepthMarketData(self, data):
        if data is None or decode_text(data.InstrumentID) != INSTRUMENT:
            return
        self.quote = {
            "last": price_or_zero(data.LastPrice),
            "bid": price_or_zero(data.BidPrice1),
            "ask": price_or_zero(data.AskPrice1),
            "lower": price_or_zero(data.LowerLimitPrice),
            "upper": price_or_zero(data.UpperLimitPrice),
        }
        print("quote", self.quote, flush=True)
        self.ready.set()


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
                "yd": int(position.YdPosition),
            }
            with lock:
                state["positions"].append(item)
            print("position", item, flush=True)
        if is_last:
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
            with lock:
                state["cancels"][sys_id] = "rejected"

    def OnErrRtnOrderAction(self, action, info):
        error_id, message = rsp_message(info)
        print("cancel error", error_id, message, flush=True)

    def OnRtnOrder(self, order):
        if order is None:
            return
        sys_id = decode_text(order.OrderSysID).strip()
        ref = decode_text(order.OrderRef).strip()
        status = decode_text(order.OrderStatus)
        traded = int(order.VolumeTraded)
        print(
            "rtn ref=%s sys=%s status=%s traded=%s %s"
            % (ref, sys_id, status, traded, decode_text(order.StatusMsg)),
            flush=True,
        )
        if status in (tdapi.THOST_FTDC_OST_Canceled, "5"):
            with lock:
                state["cancels"][sys_id] = "canceled"
        with lock:
            tracked = state["close"]
        if tracked.get("ref") == ref:
            tracked["status"] = status
            tracked["traded"] = traded
            tracked["sys_id"] = sys_id
            if status in (tdapi.THOST_FTDC_OST_AllTraded, "0", tdapi.THOST_FTDC_OST_Canceled, "5"):
                done.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("insert rejected", error_id, message, flush=True)
        state["close"]["status"] = "rejected"
        state["close"]["message"] = message
        done.set()

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        print("insert error", error_id, message, flush=True)
        state["close"]["status"] = "rejected"
        state["close"]["message"] = message
        done.set()

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        print(
            "fill %s vol=%s px=%s"
            % (decode_text(trade.InstrumentID), int(trade.Volume), trade.Price),
            flush=True,
        )


def wait(timeout=8):
    done.clear()
    return done.wait(timeout)


def working_orders():
    return [
        item for item in state["orders"]
        if item["remain"] > 0 and item["status"] in ("1", "3", "a")
    ]


def close_price(side, quote):
    if side == "sell":
        raw = quote.get("bid") or quote.get("last") or 0
        price = raw - 3 * TICK
        floor = quote.get("lower") or 0
        if floor and price < floor:
            price = floor
    else:
        raw = quote.get("ask") or quote.get("last") or 0
        price = raw + 3 * TICK
        ceiling = quote.get("upper") or 0
        if ceiling and price > ceiling:
            price = ceiling
    if price <= 0:
        return 0
    return on_tick(price)


def send_close(api, side, offset, price, volume):
    ref = "9301" if offset == tdapi.THOST_FTDC_OF_CloseToday else "9302"
    state["close"] = {"ref": ref, "status": "sending", "traded": 0, "side": side, "volume": volume}
    order = tdapi.CThostFtdcInputOrderField()
    order.BrokerID = cfg["broker_id"]
    order.InvestorID = cfg["userid"]
    order.UserID = cfg["userid"]
    order.InstrumentID = INSTRUMENT
    order.ExchangeID = "SHFE"
    order.OrderRef = ref
    order.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
    order.Direction = tdapi.THOST_FTDC_D_Sell if side == "sell" else tdapi.THOST_FTDC_D_Buy
    order.CombOffsetFlag = offset
    order.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
    order.LimitPrice = float(price)
    order.VolumeTotalOriginal = int(volume)
    order.TimeCondition = tdapi.THOST_FTDC_TC_GFD
    order.VolumeCondition = tdapi.THOST_FTDC_VC_AV
    order.MinVolume = 1
    order.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
    order.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
    order.IsAutoSuspend = 0
    order.UserForceClose = 0
    ret = api.ReqOrderInsert(order, next_id())
    print("%s close vol=%s px=%s offset=%s ref=%s ret=%s" % (side, volume, price, offset, ref, ret), flush=True)
    return ret


def drop_open():
    try:
        data = json.loads(open(OPENED, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError):
        return
    rows = data.get("positions") if isinstance(data, dict) else None
    if not isinstance(rows, dict) or INSTRUMENT not in rows:
        return
    rows.pop(INSTRUMENT, None)
    temp = OPENED + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump({"positions": rows}, handle, ensure_ascii=False)
    os.replace(temp, OPENED)
    print("cleared followed open", INSTRUMENT, flush=True)


def stop_follower():
    import subprocess
    script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine -match 'follow_rx000.py' -and $_.ProcessId -ne %d } | "
        "ForEach-Object { Write-Output $_.ProcessId; Stop-Process -Id $_.ProcessId -Force }"
        % os.getpid()
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
    )
    print("stopped", (proc.stdout or "").strip(), (proc.stderr or "").strip(), flush=True)


def main():
    stop_follower()
    time.sleep(0.3)
    md_flow = r"C:\mom_trading\flow_flat_pb_md"
    os.makedirs(md_flow, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
    feed = Feed(md)
    md.RegisterSpi(feed)
    md.RegisterFront(MD_FRONT)
    md.Init()

    flow = r"C:\mom_trading\flow_flat_pb"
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
    time.sleep(0.5)
    req = tdapi.CThostFtdcSettlementInfoConfirmField()
    req.BrokerID = cfg["broker_id"]
    req.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(req, next_id())
    if not wait(8):
        print("settlement timeout", flush=True)
        os._exit(1)
    time.sleep(1.0)
    qry = tdapi.CThostFtdcQryInvestorPositionField()
    qry.BrokerID = cfg["broker_id"]
    qry.InvestorID = cfg["userid"]
    qry.InstrumentID = INSTRUMENT
    api.ReqQryInvestorPosition(qry, next_id())
    wait(8)
    time.sleep(1.0)
    order_qry = tdapi.CThostFtdcQryOrderField()
    order_qry.BrokerID = cfg["broker_id"]
    order_qry.InvestorID = cfg["userid"]
    order_qry.InstrumentID = INSTRUMENT
    api.ReqQryOrder(order_qry, next_id())
    wait(8)

    pending = working_orders()
    print("working", len(pending), flush=True)
    for item in pending:
        action = tdapi.CThostFtdcInputOrderActionField()
        action.BrokerID = cfg["broker_id"]
        action.InvestorID = cfg["userid"]
        action.UserID = cfg["userid"]
        action.InstrumentID = INSTRUMENT
        action.ExchangeID = "SHFE"
        action.OrderSysID = item["sys_id"]
        action.ActionFlag = tdapi.THOST_FTDC_AF_Delete
        ret = api.ReqOrderAction(action, next_id())
        print("cancel sys=%s px=%s remain=%s ret=%s" % (item["sys_id"], item["price"], item["remain"], ret), flush=True)
    if pending:
        deadline = time.time() + 3
        while time.time() < deadline:
            with lock:
                done_ids = [item["sys_id"] for item in pending if state["cancels"].get(item["sys_id"]) == "canceled"]
            if len(done_ids) >= len(pending):
                break
            time.sleep(0.1)
        print("cancels", dict(state["cancels"]), flush=True)

    if not feed.ready.wait(5) or not feed.quote:
        print("no quote", flush=True)
        os._exit(1)
    quote = feed.quote
    print("using", quote, flush=True)

    legs = []
    for item in state["positions"]:
        today = item["today"] if item["today"] > 0 else 0
        yd = item["yd"] if item["yd"] > 0 else 0
        if today == 0 and yd == 0 and item["position"] > 0:
            today = item["position"]
        if item["direction"] == "long":
            if today:
                legs.append(("sell", tdapi.THOST_FTDC_OF_CloseToday, today))
            if yd:
                legs.append(("sell", tdapi.THOST_FTDC_OF_CloseYesterday, yd))
        elif item["direction"] == "short":
            if today:
                legs.append(("buy", tdapi.THOST_FTDC_OF_CloseToday, today))
            if yd:
                legs.append(("buy", tdapi.THOST_FTDC_OF_CloseYesterday, yd))
    if not legs:
        print("flat already", flush=True)
        os._exit(0)
    # One order per call. The live position is a single today-long.
    side, offset, volume = legs[0]
    if len(legs) > 1:
        print("extra legs left for a second pass", legs[1:], flush=True)
    price = close_price(side, quote)
    if price <= 0:
        print("refuse price", price, flush=True)
        os._exit(1)
    ret = send_close(api, side, offset, price, volume)
    if ret != 0:
        os._exit(1)
    wait(8)
    tracked = state["close"]
    print("result status=%s traded=%s" % (tracked.get("status"), tracked.get("traded")), flush=True)
    if tracked.get("status") in (tdapi.THOST_FTDC_OST_AllTraded, "0") and int(tracked.get("traded") or 0) >= int(volume):
        drop_open()
    os._exit(0)


if __name__ == "__main__":
    main()
