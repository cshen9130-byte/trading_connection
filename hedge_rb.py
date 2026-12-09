"""Open a 1-lot rebar hedge on rx222: buy 1 and sell 1 of the same contract.

The contract is the liquid rb month whose bid/ask spread is one tick. The buy
lifts the ask and the sell hits the bid, so the locked difference is that
spread. If only one side fills, the working order is cancelled and the fill
is closed so the account is not left with a naked position.
"""

import os
import sys
import threading
import time

from openctp_ctp import thostmduserapi as mdapi
from openctp_ctp import thosttraderapi as tdapi

from query_balance import decode_text, load_config, rsp_message

HERE = os.path.dirname(os.path.abspath(__file__))
FLOW_DIR = os.path.join(HERE, "flow_rx222_hedge")
FLOW_MD = os.path.join(HERE, "flow_rx222_md")
MD_FRONT = "tcp://101.226.253.150:41213"
CANDIDATES = ("rb2701", "rb2705", "rb2702", "rb2612", "rb2703")
MAX_SPREAD = 1.0
ACCOUNT = "rx222"


def price_or_zero(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number > 1e100 or number <= 0:
        return 0.0
    return number


class HedgeSpi(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api, cfg):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.request_id = 0
        self.order_ref = int(time.time()) % 1000000
        self.front_id = 0
        self.session_id = 0
        self.trading_day = ""
        self.logged_in = threading.Event()
        self.settlement_ok = threading.Event()
        self.login_error = None
        self.quotes = {}
        self.quote_event = threading.Event()
        self.orders = {}
        self.trades = []
        self.positions = []
        self.position_event = threading.Event()
        self.account = None
        self.account_event = threading.Event()
        self.lock = threading.Lock()

    def next_id(self):
        self.request_id += 1
        return self.request_id

    def next_ref(self):
        self.order_ref += 1
        return str(self.order_ref)

    def OnFrontConnected(self):
        print("trade front connected", flush=True)
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.AppID = self.cfg["appid"]
        req.AuthCode = self.cfg["auth_code"]
        ret = self.api.ReqAuthenticate(req, self.next_id())
        print(f"ReqAuthenticate sent, ret={ret}", flush=True)

    def OnFrontDisconnected(self, reason):
        print(f"trade front disconnected, reason={reason}", flush=True)
        self.login_error = f"disconnected {reason}"
        self.logged_in.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"authenticate failed: {error_id} {message}", flush=True)
            self.login_error = f"authenticate failed: {error_id} {message}"
            self.logged_in.set()
            return
        print("authenticate succeeded", flush=True)
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        ret = self.api.ReqUserLogin(req, self.next_id())
        print(f"ReqUserLogin sent, ret={ret}", flush=True)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"login failed: {error_id} {message}", flush=True)
            self.login_error = f"login failed: {error_id} {message}"
            self.logged_in.set()
            return
        self.front_id = int(field.FrontID)
        self.session_id = int(field.SessionID)
        self.trading_day = decode_text(field.TradingDay)
        print(
            f"login succeeded, trading_day={self.trading_day}, "
            f"front_id={self.front_id}, session_id={self.session_id}",
            flush=True,
        )
        self.logged_in.set()

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"settlement confirm failed: {error_id} {message}", flush=True)
            self.login_error = f"settlement confirm failed: {error_id} {message}"
        else:
            print("settlement confirmed", flush=True)
        self.settlement_ok.set()

    def OnRspQryDepthMarketData(self, data, info, request_id, is_last):
        error_id, message = rsp_message(info)
        quote = None
        if data is not None and error_id == 0:
            quote = {
                "instrument": decode_text(data.InstrumentID),
                "last": price_or_zero(data.LastPrice),
                "volume": int(data.Volume),
                "bid": price_or_zero(data.BidPrice1),
                "ask": price_or_zero(data.AskPrice1),
                "bid_vol": int(data.BidVolume1),
                "ask_vol": int(data.AskVolume1),
            }
        with self.lock:
            self.quotes[request_id] = (error_id, message, quote)
        self.quote_event.set()

    def OnRspOrderInsert(self, order, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef) if order is not None else ""
        print(f"order rejected {ref}: {error_id} {message}", flush=True)
        self._mark_order(ref, status="rejected", message=f"{error_id} {message}")

    def OnErrRtnOrderInsert(self, order, info):
        error_id, message = rsp_message(info)
        ref = decode_text(order.OrderRef) if order is not None else ""
        print(f"order insert error {ref}: {error_id} {message}", flush=True)
        self._mark_order(ref, status="rejected", message=f"{error_id} {message}")

    def OnRtnOrder(self, order):
        if order is None:
            return
        ref = decode_text(order.OrderRef)
        status = decode_text(order.OrderStatus)
        message = decode_text(order.StatusMsg)
        traded = int(order.VolumeTraded)
        sys_id = decode_text(order.OrderSysID)
        print(
            f"order {ref} status={status} traded={traded} "
            f"sysid={sys_id} {message}",
            flush=True,
        )
        self._mark_order(ref, status=status, traded=traded, message=message, sys_id=sys_id)

    def OnRtnTrade(self, trade):
        if trade is None:
            return
        item = {
            "ref": decode_text(trade.OrderRef),
            "instrument": decode_text(trade.InstrumentID),
            "direction": decode_text(trade.Direction),
            "offset": decode_text(trade.OffsetFlag),
            "price": float(trade.Price),
            "volume": int(trade.Volume),
            "trade_id": decode_text(trade.TradeID),
        }
        with self.lock:
            self.trades.append(item)
        side = "buy" if item["direction"] == tdapi.THOST_FTDC_D_Buy else "sell"
        print(
            f"trade {item['trade_id']} {item['instrument']} {side} "
            f"{item['volume']} @ {item['price']:.1f}",
            flush=True,
        )

    def OnRspOrderAction(self, action, info, request_id, is_last):
        error_id, message = rsp_message(info)
        ref = decode_text(action.OrderRef) if action is not None else ""
        if error_id != 0:
            print(f"cancel rejected {ref}: {error_id} {message}", flush=True)

    def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"position query failed: {error_id} {message}", flush=True)
        elif position is not None and int(position.Position) != 0:
            direction = decode_text(position.PosiDirection)
            if direction == tdapi.THOST_FTDC_PD_Long:
                name = "long"
            elif direction == tdapi.THOST_FTDC_PD_Short:
                name = "short"
            else:
                name = direction
            item = {
                "instrument": decode_text(position.InstrumentID),
                "direction": name,
                "position": int(position.Position),
                "today": int(position.TodayPosition),
                "margin": float(position.UseMargin),
                "position_profit": float(position.PositionProfit),
            }
            with self.lock:
                self.positions.append(item)
        if is_last:
            self.position_event.set()

    def OnRspQryTradingAccount(self, account, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"account query failed: {error_id} {message}", flush=True)
        elif account is not None:
            self.account = {
                "balance": float(account.Balance),
                "available": float(account.Available),
                "curr_margin": float(account.CurrMargin),
                "commission": float(account.Commission),
                "close_profit": float(account.CloseProfit),
                "position_profit": float(account.PositionProfit),
                "pre_balance": float(account.PreBalance),
            }
        if is_last:
            self.account_event.set()

    def OnRspError(self, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print(f"OnRspError: {error_id} {message}", flush=True)

    def _mark_order(self, ref, status=None, traded=None, message=None, sys_id=None):
        with self.lock:
            order = self.orders.get(ref)
            if order is None:
                return
            if status:
                order["status"] = status
            if traded is not None:
                order["traded"] = traded
            if message:
                order["message"] = message
            if sys_id:
                order["sys_id"] = sys_id

    def confirm_settlement(self):
        time.sleep(1.0)
        req = tdapi.CThostFtdcSettlementInfoConfirmField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        ret = self.api.ReqSettlementInfoConfirm(req, self.next_id())
        print(f"ReqSettlementInfoConfirm sent, ret={ret}", flush=True)
        return ret

    def query_quote(self, instrument):
        self.quote_event.clear()
        req = tdapi.CThostFtdcQryDepthMarketDataField()
        req.ExchangeID = "SHFE"
        req.InstrumentID = instrument
        request_id = self.next_id()
        ret = self.api.ReqQryDepthMarketData(req, request_id)
        print(f"ReqQryDepthMarketData {instrument} ret={ret}", flush=True)
        if ret != 0:
            return None
        if not self.quote_event.wait(8):
            print(f"quote timeout {instrument}", flush=True)
            return None
        with self.lock:
            error_id, message, quote = self.quotes.pop(request_id, (0, "", None))
        if quote is None:
            print(f"no quote {instrument}: {error_id} {message}", flush=True)
            return None
        if not quote["instrument"]:
            quote["instrument"] = instrument
        spread = quote["ask"] - quote["bid"] if quote["ask"] and quote["bid"] else 0
        print(
            f"quote {quote['instrument']} last={quote['last']:.1f} "
            f"bid={quote['bid']:.1f}x{quote['bid_vol']} "
            f"ask={quote['ask']:.1f}x{quote['ask_vol']} "
            f"spread={spread:.1f} volume={quote['volume']}",
            flush=True,
        )
        return quote

    def send_order(self, instrument, direction, offset, price, tag):
        ref = self.next_ref()
        with self.lock:
            self.orders[ref] = {
                "tag": tag,
                "instrument": instrument,
                "direction": direction,
                "offset": offset,
                "price": float(price),
                "status": "sending",
                "traded": 0,
                "message": "",
                "sys_id": "",
            }
        req = tdapi.CThostFtdcInputOrderField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.InstrumentID = instrument
        req.ExchangeID = "SHFE"
        req.OrderRef = ref
        req.OrderPriceType = tdapi.THOST_FTDC_OPT_LimitPrice
        req.Direction = direction
        req.CombOffsetFlag = offset
        req.CombHedgeFlag = tdapi.THOST_FTDC_HF_Speculation
        req.LimitPrice = float(price)
        req.VolumeTotalOriginal = 1
        req.TimeCondition = tdapi.THOST_FTDC_TC_GFD
        req.VolumeCondition = tdapi.THOST_FTDC_VC_AV
        req.MinVolume = 1
        req.ContingentCondition = tdapi.THOST_FTDC_CC_Immediately
        req.ForceCloseReason = tdapi.THOST_FTDC_FCC_NotForceClose
        req.IsAutoSuspend = 0
        req.UserForceClose = 0
        ret = self.api.ReqOrderInsert(req, self.next_id())
        side = "buy" if direction == tdapi.THOST_FTDC_D_Buy else "sell"
        print(
            f"ReqOrderInsert {tag} {side} {instrument} 1 @ {price:.1f} "
            f"ref={ref} ret={ret}",
            flush=True,
        )
        if ret != 0:
            self._mark_order(ref, status="rejected", message=f"ret={ret}")
        return ref

    def cancel(self, ref):
        with self.lock:
            order = self.orders.get(ref)
        if order is None:
            return
        req = tdapi.CThostFtdcInputOrderActionField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.UserID = self.cfg["userid"]
        req.OrderRef = ref
        req.FrontID = self.front_id
        req.SessionID = self.session_id
        req.InstrumentID = order["instrument"]
        req.ExchangeID = "SHFE"
        req.ActionFlag = tdapi.THOST_FTDC_AF_Delete
        ret = self.api.ReqOrderAction(req, self.next_id())
        print(f"cancel {ref} ret={ret}", flush=True)

    def order_done(self, ref):
        with self.lock:
            order = self.orders.get(ref)
            if order is None:
                return True
            status = order["status"]
            traded = order["traded"]
        finished = {
            tdapi.THOST_FTDC_OST_AllTraded,
            tdapi.THOST_FTDC_OST_Canceled,
            "rejected",
        }
        return status in finished or (status == tdapi.THOST_FTDC_OST_AllTraded and traded >= 1)

    def wait_orders(self, refs, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if all(self.order_done(ref) for ref in refs):
                return True
            time.sleep(0.2)
        return False

    def traded_volume(self, ref):
        with self.lock:
            order = self.orders.get(ref)
            return 0 if order is None else int(order["traded"])

    def query_position(self, instrument):
        time.sleep(1.1)
        self.position_event.clear()
        with self.lock:
            self.positions.clear()
        req = tdapi.CThostFtdcQryInvestorPositionField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.InstrumentID = instrument
        ret = self.api.ReqQryInvestorPosition(req, self.next_id())
        print(f"ReqQryInvestorPosition {instrument} ret={ret}", flush=True)
        if ret != 0 or not self.position_event.wait(8):
            print("position query did not finish", flush=True)
            return []
        with self.lock:
            return list(self.positions)

    def query_account(self):
        time.sleep(1.1)
        self.account_event.clear()
        req = tdapi.CThostFtdcQryTradingAccountField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.CurrencyID = "CNY"
        ret = self.api.ReqQryTradingAccount(req, self.next_id())
        print(f"ReqQryTradingAccount ret={ret}", flush=True)
        if ret != 0 or not self.account_event.wait(8):
            print("account query did not finish", flush=True)
            return None
        return self.account


class QuoteFeed(mdapi.CThostFtdcMdSpi):
    def __init__(self, api, cfg, instruments):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.instruments = instruments
        self.logged_in = threading.Event()
        self.updated = threading.Event()
        self.quotes = {}
        self.lock = threading.Lock()
        self.error = None

    def OnFrontConnected(self):
        print("market data connected", flush=True)
        req = mdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        ret = self.api.ReqUserLogin(req, 1)
        print(f"md ReqUserLogin ret={ret}", flush=True)

    def OnFrontDisconnected(self, reason):
        print(f"market data disconnected, reason={reason}", flush=True)
        self.error = f"md disconnected {reason}"
        self.logged_in.set()

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id = 0 if info is None else int(info.ErrorID)
        message = "" if info is None else decode_text(info.ErrorMsg)
        print(f"md login {error_id} {message}", flush=True)
        if error_id != 0:
            self.error = f"md login {error_id} {message}"
            self.logged_in.set()
            return
        encoded = [instrument.encode("ascii") for instrument in self.instruments]
        ret = self.api.SubscribeMarketData(encoded, len(encoded))
        print(f"SubscribeMarketData ret={ret}", flush=True)
        self.logged_in.set()

    def OnRtnDepthMarketData(self, data):
        if data is None:
            return
        quote = {
            "instrument": decode_text(data.InstrumentID),
            "last": price_or_zero(data.LastPrice),
            "volume": int(data.Volume),
            "bid": price_or_zero(data.BidPrice1),
            "ask": price_or_zero(data.AskPrice1),
            "bid_vol": int(data.BidVolume1),
            "ask_vol": int(data.AskVolume1),
        }
        with self.lock:
            self.quotes[quote["instrument"]] = quote
        self.updated.set()

    def snapshot(self):
        with self.lock:
            return dict(self.quotes)


def tradable(quote):
    if quote is None:
        return False
    if quote["bid_vol"] < 1 or quote["ask_vol"] < 1:
        return False
    spread = quote["ask"] - quote["bid"]
    return 0 < spread <= MAX_SPREAD


def choose_contract(quotes):
    usable = [quote for quote in quotes if tradable(quote)]
    if not usable:
        return None
    usable.sort(key=lambda quote: (-quote["volume"], quote["ask"] - quote["bid"]))
    return usable[0]


def run(cfg):
    if cfg["userid"] != ACCOUNT:
        print(f"refusing to trade account {cfg['userid']}; this test is for {ACCOUNT}")
        return 2

    os.makedirs(FLOW_DIR, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(FLOW_DIR + os.sep)
    spi = HedgeSpi(api, cfg)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.SubscribePublicTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()

    if not spi.logged_in.wait(20) or spi.login_error:
        print(spi.login_error or "login timed out", flush=True)
        return 1
    if spi.confirm_settlement() != 0 or not spi.settlement_ok.wait(10) or spi.login_error:
        print(spi.login_error or "settlement confirm timed out", flush=True)
        return 1

    os.makedirs(FLOW_MD, exist_ok=True)
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(FLOW_MD + os.sep)
    feed = QuoteFeed(md, cfg, CANDIDATES)
    md.RegisterSpi(feed)
    md.RegisterFront(MD_FRONT)
    print(f"market data front: {MD_FRONT}", flush=True)
    md.Init()
    if not feed.logged_in.wait(15) or feed.error:
        print(feed.error or "market data login timed out", flush=True)
        return 1

    deadline = time.time() + 8
    earliest_choice = time.time() + 3
    fresh = None
    while time.time() < deadline:
        quotes = list(feed.snapshot().values())
        for quote in quotes:
            spread = quote["ask"] - quote["bid"] if quote["ask"] and quote["bid"] else 0
            print(
                f"quote {quote['instrument']} last={quote['last']:.1f} "
                f"bid={quote['bid']:.1f}x{quote['bid_vol']} "
                f"ask={quote['ask']:.1f}x{quote['ask_vol']} "
                f"spread={spread:.1f} volume={quote['volume']}",
                flush=True,
            )
        picked = choose_contract(quotes)
        if picked is not None and time.time() >= earliest_choice:
            fresh = feed.snapshot().get(picked["instrument"], picked)
            if tradable(fresh):
                break
        fresh = None
        feed.updated.clear()
        feed.updated.wait(1)
    if fresh is None:
        print("no rb contract has a one-tick market; no order sent", flush=True)
        return 3

    instrument = fresh["instrument"]
    buy_ref = spi.send_order(
        instrument, tdapi.THOST_FTDC_D_Buy, tdapi.THOST_FTDC_OF_Open, fresh["ask"], "open-long"
    )
    sell_ref = spi.send_order(
        instrument, tdapi.THOST_FTDC_D_Sell, tdapi.THOST_FTDC_OF_Open, fresh["bid"], "open-short"
    )
    spi.wait_orders((buy_ref, sell_ref), 8)

    buy_qty = spi.traded_volume(buy_ref)
    sell_qty = spi.traded_volume(sell_ref)
    if buy_qty < 1 or sell_qty < 1:
        for ref, qty in ((buy_ref, buy_qty), (sell_ref, sell_qty)):
            if qty < 1:
                spi.cancel(ref)
        spi.wait_orders((buy_ref, sell_ref), 5)
        buy_qty = spi.traded_volume(buy_ref)
        sell_qty = spi.traded_volume(sell_ref)

    if buy_qty != sell_qty:
        # One side filled and the other did not. Close the fill.
        time.sleep(0.5)
        feed.updated.wait(2)
        again = feed.snapshot().get(instrument)
        if buy_qty > sell_qty and again and again["bid"] > 0:
            close_ref = spi.send_order(
                instrument,
                tdapi.THOST_FTDC_D_Sell,
                tdapi.THOST_FTDC_OF_CloseToday,
                again["bid"],
                "flatten-long",
            )
            spi.wait_orders((close_ref,), 8)
        elif sell_qty > buy_qty and again and again["ask"] > 0:
            close_ref = spi.send_order(
                instrument,
                tdapi.THOST_FTDC_D_Buy,
                tdapi.THOST_FTDC_OF_CloseToday,
                again["ask"],
                "flatten-short",
            )
            spi.wait_orders((close_ref,), 8)
        else:
            print("hedge is incomplete and there is no quote to flatten", flush=True)

    positions = spi.query_position(instrument)
    account = spi.query_account()
    print("--- position ---", flush=True)
    if positions:
        for item in positions:
            print(
                f"{item['instrument']} {item['direction']} {item['position']} "
                f"today={item['today']} margin={item['margin']:.2f} "
                f"position_profit={item['position_profit']:.2f}",
                flush=True,
            )
    else:
        print("(none)", flush=True)
    print("--- account ---", flush=True)
    if account:
        for key, value in account.items():
            print(f"{key}: {value:.2f}", flush=True)
    buy_qty = spi.traded_volume(buy_ref)
    sell_qty = spi.traded_volume(sell_ref)
    if buy_qty == 1 and sell_qty == 1:
        return 0
    print(
        f"hedge not both open: long_filled={buy_qty} short_filled={sell_qty}",
        flush=True,
    )
    return 4


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "congfig.txt")
    cfg = load_config(config_path)
    missing = [key for key in ("appid", "auth_code", "broker_id", "trade_front", "userid", "password") if not cfg[key]]
    if missing:
        print("config is missing: " + ", ".join(missing))
        return 1
    print(f"broker: {cfg['broker_id']}", flush=True)
    print(f"trade front: {cfg['trade_front']}", flush=True)
    print(f"userid: {cfg['userid']}", flush=True)
    code = run(cfg)
    os._exit(code)


if __name__ == "__main__":
    main()
