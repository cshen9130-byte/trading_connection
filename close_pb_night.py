# -*- coding: utf-8 -*-
"""Close rx222's leftover pb2701 at the next SHFE night open.

The afternoon close was left working at 15575 and did not trade. This sends
no order until the night session is open. It first cancels any pb2701 order
still in the queue. If that order has already flattened the position, it
stops. Otherwise it sells the remaining long, or buys the remaining short,
at the live opposite price so the close can trade immediately.

Lead trades Monday to Friday night, 21:00 to 01:00. A normal Friday night is
open. Only the evening before a statutory holiday is closed.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

ROOT = r"C:\mom_trading"
INSTRUMENT = "pb2701"
EXCHANGE = "SHFE"
TICK = 5.0
CONFIG_PATH = os.path.join(ROOT, "congfig_rx222.txt")
OPENED_PATH = os.path.join(ROOT, "follow_opened.json")
LOG_PATH = os.path.join(ROOT, "close_pb_night.log")
LOCK_PATH = os.path.join(ROOT, "close_pb_night.lock")
BUSY_PATH = os.path.join(ROOT, "close_pb_night.busy")
DONE_PATH = os.path.join(ROOT, "close_pb_night.done")
MD_FRONT = "tcp://101.226.253.150:41213"
KNOWN_ORDER = "536880081"
_stopped_follower = False
_release_fns = []


def log(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def in_pb_night(now):
    """True while lead is in its night session, including a normal Friday night."""
    weekday = now.weekday()
    minutes = now.hour * 60 + now.minute
    if minutes >= 21 * 60:
        return weekday <= 4
    if minutes < 60:
        return 1 <= weekday <= 5
    return False


def next_pb_night_open(now):
    """Next 21:00 at which a new lead night session starts. Monday through Friday."""
    candidate = now.replace(hour=21, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    for _ in range(8):
        if candidate.weekday() <= 4:
            return candidate
        candidate += timedelta(days=1)
    return candidate


def action_time(now):
    if in_pb_night(now):
        return now.replace(microsecond=0)
    return next_pb_night_open(now)


def _check_dates():
    friday = datetime(2026, 12, 11, 15, 29)
    thursday = datetime(2026, 12, 10, 16, 0)
    saturday = datetime(2026, 12, 12, 10, 0)
    if next_pb_night_open(friday) != datetime(2026, 12, 11, 21, 0):
        raise SystemExit("friday night should be tonight")
    if next_pb_night_open(thursday) != datetime(2026, 12, 10, 21, 0):
        raise SystemExit("thursday night was missed")
    if next_pb_night_open(saturday) != datetime(2026, 12, 14, 21, 0):
        raise SystemExit("saturday should wait for monday night")
    if not in_pb_night(datetime(2026, 12, 11, 21, 0)):
        raise SystemExit("friday 21:00 should be open")
    if not in_pb_night(datetime(2026, 12, 12, 0, 30)):
        raise SystemExit("friday night should run until 01:00 saturday")
    if in_pb_night(datetime(2026, 12, 13, 21, 0)) or in_pb_night(friday):
        raise SystemExit("sunday night and friday afternoon should be closed")


def _pid_alive(pid):
    if pid <= 0:
        return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    ctypes.windll.kernel32.CloseHandle(handle)
    return True


def acquire_lock():
    if os.path.exists(LOCK_PATH):
        try:
            pid = int(open(LOCK_PATH, encoding="utf-8").read().strip() or "0")
        except (OSError, ValueError):
            pid = 0
        if pid and pid != os.getpid() and _pid_alive(pid):
            log("close already armed pid=%s" % pid)
            return False
    with open(LOCK_PATH, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))
    return True


def release_lock():
    try:
        current = int(open(LOCK_PATH, encoding="utf-8").read().strip() or "0")
    except (OSError, ValueError):
        return
    if current == os.getpid():
        try:
            os.remove(LOCK_PATH)
        except OSError:
            pass


def wait_until(moment):
    logged = 0
    while True:
        now = datetime.now()
        if now >= moment:
            return
        if time.time() - logged > 1800:
            log("waiting for %s" % moment.strftime("%Y-%m-%d %H:%M:%S"))
            logged = time.time()
        time.sleep(5)


def mark_busy():
    with open(BUSY_PATH, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))


def clear_busy():
    try:
        os.remove(BUSY_PATH)
    except OSError:
        pass


def already_done():
    try:
        stamp = open(DONE_PATH, encoding="utf-8").read().strip()
    except OSError:
        return False
    return stamp == datetime.now().strftime("%Y-%m-%d")


def mark_done():
    with open(DONE_PATH, "w", encoding="utf-8") as handle:
        handle.write(datetime.now().strftime("%Y-%m-%d"))


def follower_running():
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -match 'follow_rx000.py' } | "
        "Select-Object -ExpandProperty ProcessId"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
    )
    return bool((proc.stdout or "").strip())


def resume_follower():
    if follower_running():
        log("follower already running, not starting another")
        return
    flags = 0x01000000 | 0x00000008 | 0x00000200
    handle = open(os.path.join(ROOT, "follow_rx000.log"), "ab", buffering=0)
    subprocess.Popen(
        [sys.executable, "-u", os.path.join(ROOT, "follow_rx000.py")],
        cwd=ROOT,
        creationflags=flags,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    log("follower resumed after pb close")


def finish(code):
    for fn in list(_release_fns):
        try:
            fn()
        except Exception:
            log("release failed")
    if _stopped_follower:
        if _release_fns:
            time.sleep(2)
        if code == 0:
            mark_done()
        clear_busy()
        resume_follower()
    os._exit(code)


def stop_follower():
    global _stopped_follower
    mark_busy()
    _stopped_follower = True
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
    stopped = (proc.stdout or "").strip()
    if stopped:
        log("stopped follower %s" % stopped.replace("\n", " "))


def drop_followed_open():
    try:
        data = json.loads(open(OPENED_PATH, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError):
        return
    rows = data.get("positions") if isinstance(data, dict) else None
    if not isinstance(rows, dict) or INSTRUMENT not in rows:
        return
    rows.pop(INSTRUMENT, None)
    temp = OPENED_PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump({"positions": rows}, handle, ensure_ascii=False)
    os.replace(temp, OPENED_PATH)
    log("cleared followed open %s" % INSTRUMENT)


def run_cancel_only():
    _session(cancel_only=True)


def run_night():
    if already_done():
        log("pb close already finished today, leaving the follower alone")
        return
    target = action_time(datetime.now())
    if in_pb_night(datetime.now()):
        log("lead night session is open, closing now")
        _session(cancel_only=False, open_at=datetime.now())
        return
    log("close armed for %s" % target.strftime("%Y-%m-%d %H:%M:%S"))
    wait_until(target - timedelta(seconds=90))
    stop_follower()
    _session(cancel_only=False, open_at=target)


def _session(cancel_only, open_at=None):
    sys.path.insert(0, ROOT)
    from openctp_ctp import thostmduserapi as mdapi
    from openctp_ctp import thosttraderapi as tdapi
    from query_balance import decode_text, load_config, rsp_message

    cfg = load_config(CONFIG_PATH)
    if cfg.get("userid") != "rx222":
        log("refuse config user %s" % cfg.get("userid"))
        return
    done = threading.Event()
    lock = threading.Lock()
    state = {
        "request_id": 40,
        "orders": [],
        "positions": [],
        "cancels": {},
        "closes": {},
        "quote": None,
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

    class Feed(mdapi.CThostFtdcMdSpi):
        def __init__(self, api):
            super().__init__()
            self.api = api
            self.ready = threading.Event()

        def OnFrontConnected(self):
            req = mdapi.CThostFtdcReqUserLoginField()
            req.BrokerID = cfg["broker_id"]
            req.UserID = cfg["userid"]
            req.Password = cfg["password"]
            self.api.ReqUserLogin(req, 1)

        def OnRspUserLogin(self, field, info, request_id, is_last):
            error_id = 0 if info is None else int(info.ErrorID)
            log("md login %s" % error_id)
            if error_id != 0:
                self.ready.set()
                return
            self.api.SubscribeMarketData([INSTRUMENT.encode("ascii")], 1)

        def OnRtnDepthMarketData(self, data):
            if data is None or decode_text(data.InstrumentID) != INSTRUMENT:
                return
            state["quote"] = {
                "last": price_or_zero(data.LastPrice),
                "bid": price_or_zero(data.BidPrice1),
                "ask": price_or_zero(data.AskPrice1),
                "bid_vol": int(data.BidVolume1 or 0),
                "ask_vol": int(data.AskVolume1 or 0),
                "lower": price_or_zero(data.LowerLimitPrice),
                "upper": price_or_zero(data.UpperLimitPrice),
                "at": time.time(),
            }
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
            log("disconnected %s" % reason)
            done.set()

        def OnRspAuthenticate(self, field, info, request_id, is_last):
            error_id, message = rsp_message(info)
            log("authenticate %s %s" % (error_id, message))
            if error_id != 0:
                finish(1)
            req = tdapi.CThostFtdcReqUserLoginField()
            req.BrokerID = cfg["broker_id"]
            req.UserID = cfg["userid"]
            req.Password = cfg["password"]
            self.api.ReqUserLogin(req, next_id())

        def OnRspUserLogin(self, field, info, request_id, is_last):
            error_id, message = rsp_message(info)
            if error_id != 0:
                log("login failed %s %s" % (error_id, message))
                finish(1)
            log("login ok %s" % decode_text(field.TradingDay))
            done.set()

        def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
            error_id, message = rsp_message(info)
            log("settlement %s %s" % (error_id, message))
            done.set()

        def OnRspQryOrder(self, order, info, request_id, is_last):
            error_id, message = rsp_message(info)
            if error_id != 0:
                log("order query failed %s %s" % (error_id, message))
            elif order is not None and decode_text(order.InstrumentID) == INSTRUMENT:
                item = {
                    "sys_id": decode_text(order.OrderSysID).strip(),
                    "direction": decode_text(order.Direction),
                    "offset": decode_text(order.CombOffsetFlag)[:1],
                    "price": price_or_zero(order.LimitPrice),
                    "remain": int(order.VolumeTotal),
                    "traded": int(order.VolumeTraded),
                    "status": decode_text(order.OrderStatus),
                }
                with lock:
                    state["orders"].append(item)
                log(
                    "order sys=%s dir=%s offset=%s px=%s remain=%s traded=%s status=%s"
                    % (item["sys_id"], item["direction"], item["offset"], item["price"], item["remain"], item["traded"], item["status"])
                )
            if is_last:
                done.set()

        def OnRspQryInvestorPosition(self, position, info, request_id, is_last):
            error_id, message = rsp_message(info)
            if error_id != 0:
                log("position query failed %s %s" % (error_id, message))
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
                log("position %s" % item)
            if is_last:
                done.set()

        def OnRspOrderAction(self, action, info, request_id, is_last):
            error_id, message = rsp_message(info)
            sys_id = decode_text(action.OrderSysID).strip() if action is not None else ""
            log("cancel rsp %s %s %s" % (sys_id, error_id, message))
            if error_id != 0:
                with lock:
                    state["cancels"][sys_id] = "rejected"

        def OnErrRtnOrderAction(self, action, info):
            error_id, message = rsp_message(info)
            log("cancel error %s %s" % (error_id, message))

        def OnRtnOrder(self, order):
            if order is None:
                return
            sys_id = decode_text(order.OrderSysID).strip()
            ref = decode_text(order.OrderRef).strip()
            status = decode_text(order.OrderStatus)
            traded = int(order.VolumeTraded)
            log("rtn ref=%s sys=%s status=%s traded=%s %s" % (ref, sys_id, status, traded, decode_text(order.StatusMsg)))
            if status in (tdapi.THOST_FTDC_OST_Canceled, "5"):
                with lock:
                    state["cancels"][sys_id] = "canceled"
            with lock:
                tracked = state["closes"].get(ref)
            if tracked is not None:
                tracked["status"] = status
                tracked["traded"] = traded
                tracked["sys_id"] = sys_id
                if status in (tdapi.THOST_FTDC_OST_AllTraded, "0", tdapi.THOST_FTDC_OST_Canceled, "5"):
                    done.set()

        def OnRspOrderInsert(self, order, info, request_id, is_last):
            error_id, message = rsp_message(info)
            ref = decode_text(order.OrderRef).strip() if order is not None else ""
            log("insert rejected ref=%s %s %s" % (ref, error_id, message))
            with lock:
                tracked = state["closes"].get(ref)
            if tracked is not None:
                tracked["status"] = "rejected"
                tracked["message"] = message
            done.set()

        def OnErrRtnOrderInsert(self, order, info):
            error_id, message = rsp_message(info)
            ref = decode_text(order.OrderRef).strip() if order is not None else ""
            log("insert error ref=%s %s %s" % (ref, error_id, message))
            with lock:
                tracked = state["closes"].get(ref)
            if tracked is not None:
                tracked["status"] = "rejected"
                tracked["message"] = message
            done.set()

        def OnRtnTrade(self, trade):
            if trade is None:
                return
            log("fill %s vol=%s px=%s" % (decode_text(trade.InstrumentID), int(trade.Volume), trade.Price))

    def wait(timeout):
        done.clear()
        return done.wait(timeout)

    md_flow = os.path.join(ROOT, "flow_pb_night_md")
    td_flow = os.path.join(ROOT, "flow_pb_night")
    os.makedirs(md_flow, exist_ok=True)
    os.makedirs(td_flow, exist_ok=True)
    _release_fns.clear()
    md = mdapi.CThostFtdcMdApi.CreateFtdcMdApi(md_flow + os.sep)
    _release_fns.append(lambda md=md: md.Release())
    feed = Feed(md)
    md.RegisterSpi(feed)
    md.RegisterFront(MD_FRONT)
    md.Init()
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(td_flow + os.sep)
    _release_fns.append(lambda api=api: api.Release())
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not wait(20):
        log("login timeout")
        finish(1)
    time.sleep(0.5)
    confirm = tdapi.CThostFtdcSettlementInfoConfirmField()
    confirm.BrokerID = cfg["broker_id"]
    confirm.InvestorID = cfg["userid"]
    api.ReqSettlementInfoConfirm(confirm, next_id())
    if not wait(10):
        log("settlement timeout")
        finish(1)

    def query_orders():
        with lock:
            state["orders"] = []
        time.sleep(1.0)
        qry = tdapi.CThostFtdcQryOrderField()
        qry.BrokerID = cfg["broker_id"]
        qry.InvestorID = cfg["userid"]
        qry.InstrumentID = INSTRUMENT
        api.ReqQryOrder(qry, next_id())
        wait(8)

    def query_positions():
        with lock:
            state["positions"] = []
        time.sleep(1.0)
        qry = tdapi.CThostFtdcQryInvestorPositionField()
        qry.BrokerID = cfg["broker_id"]
        qry.InvestorID = cfg["userid"]
        qry.InstrumentID = INSTRUMENT
        api.ReqQryInvestorPosition(qry, next_id())
        wait(8)

    def working_orders():
        with lock:
            rows = list(state["orders"])
        return [item for item in rows if item["remain"] > 0 and item["status"] in ("1", "3", "a")]

    def cancel_working():
        pending = working_orders()
        if not pending:
            log("no working pb order")
            return
        for item in pending:
            action = tdapi.CThostFtdcInputOrderActionField()
            action.BrokerID = cfg["broker_id"]
            action.InvestorID = cfg["userid"]
            action.UserID = cfg["userid"]
            action.InstrumentID = INSTRUMENT
            action.ExchangeID = EXCHANGE
            action.OrderSysID = item["sys_id"]
            action.ActionFlag = tdapi.THOST_FTDC_AF_Delete
            ret = api.ReqOrderAction(action, next_id())
            log("cancel sys=%s px=%s remain=%s ret=%s" % (item["sys_id"], item["price"], item["remain"], ret))
        deadline = time.time() + 3
        while time.time() < deadline:
            with lock:
                finished = [item["sys_id"] for item in pending if state["cancels"].get(item["sys_id"]) == "canceled"]
            if len(finished) >= len(pending):
                break
            time.sleep(0.1)
        log("cancel results %s" % dict(state["cancels"]))

    query_orders()
    if cancel_only:
        cancel_working()
        query_orders()
        still = [item for item in working_orders() if item["sys_id"] == KNOWN_ORDER or KNOWN_ORDER in item["sys_id"]]
        if still:
            log("resting order still working, will cancel again at the night open")
        else:
            log("resting pb order is not working")
        finish(0)

    while datetime.now() < open_at:
        time.sleep(0.2)
    log("night session reached")
    deadline = time.time() + 20
    while time.time() < deadline:
        cancel_working()
        query_orders()
        if not working_orders():
            break
        time.sleep(0.5)
    if working_orders():
        log("pb order still working after cancel attempts: %s" % working_orders())
    query_positions()

    def buckets():
        merged = {}
        seen = set()
        with lock:
            rows = list(state["positions"])
        for item in rows:
            key = (item["direction"], item["position"], item["today"], item["yd"])
            if key in seen:
                continue
            seen.add(key)
            slot = merged.setdefault(item["direction"], {"today": 0, "yd": 0, "position": 0})
            slot["today"] += item["today"] if item["today"] > 0 else 0
            slot["yd"] += item["yd"] if item["yd"] > 0 else 0
            slot["position"] += item["position"]
        legs = []
        for direction, slot in merged.items():
            today = slot["today"]
            yd = slot["yd"]
            if today == 0 and yd == 0 and slot["position"] > 0:
                yd = slot["position"]
            if today and yd and today + yd > slot["position"] > 0:
                yd = max(0, slot["position"] - today)
            covered = 0
            for item in working_orders():
                if item["offset"] in ("0", ""):
                    continue
                closing_sell = direction == "long" and item["direction"] == tdapi.THOST_FTDC_D_Sell
                closing_buy = direction == "short" and item["direction"] == tdapi.THOST_FTDC_D_Buy
                if closing_sell or closing_buy:
                    covered += item["remain"]
            if direction == "long":
                side = "sell"
            elif direction == "short":
                side = "buy"
            else:
                continue
            if today > covered:
                legs.append((side, tdapi.THOST_FTDC_OF_CloseToday, today - covered))
                covered = 0
            else:
                covered -= today
            if yd > covered:
                legs.append((side, tdapi.THOST_FTDC_OF_CloseYesterday, yd - covered))
        return legs

    legs = buckets()
    if not legs:
        log("pb position is flat. no second close")
        drop_followed_open()
        finish(0)

    if not feed.ready.wait(8) or not state["quote"]:
        log("no quote, close not sent")
        finish(1)
    quote = state["quote"]
    log("quote %s" % {key: quote[key] for key in ("last", "bid", "ask", "bid_vol", "lower", "upper")})

    def market_price(side, volume):
        fresh = state["quote"] or {}
        if side == "sell":
            raw = fresh.get("bid") or fresh.get("last") or 0
            floor = fresh.get("lower") or 0
            if fresh.get("bid_vol") and fresh.get("bid_vol") < volume:
                raw = floor or raw
            if floor and raw and raw < floor:
                raw = floor
        else:
            raw = fresh.get("ask") or fresh.get("last") or 0
            ceiling = fresh.get("upper") or 0
            if fresh.get("ask_vol") and fresh.get("ask_vol") < volume:
                raw = ceiling or raw
            if ceiling and raw and raw > ceiling:
                raw = ceiling
        if not raw:
            return 0
        return int(round(raw / TICK)) * TICK

    def send(side, offset, volume, price, ref):
        state["closes"][ref] = {"status": "sending", "traded": 0, "volume": volume}
        order = tdapi.CThostFtdcInputOrderField()
        order.BrokerID = cfg["broker_id"]
        order.InvestorID = cfg["userid"]
        order.UserID = cfg["userid"]
        order.InstrumentID = INSTRUMENT
        order.ExchangeID = EXCHANGE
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
        log("%s close vol=%s px=%s offset=%s ref=%s ret=%s" % (side, volume, price, offset, ref, ret))
        return ret

    def cancel_ref(tracked):
        sys_id = tracked.get("sys_id")
        if not sys_id:
            return
        action = tdapi.CThostFtdcInputOrderActionField()
        action.BrokerID = cfg["broker_id"]
        action.InvestorID = cfg["userid"]
        action.UserID = cfg["userid"]
        action.InstrumentID = INSTRUMENT
        action.ExchangeID = EXCHANGE
        action.OrderSysID = sys_id
        action.ActionFlag = tdapi.THOST_FTDC_AF_Delete
        ret = api.ReqOrderAction(action, next_id())
        log("cancel our close sys=%s ret=%s" % (sys_id, ret))

    def sweep_price(side):
        fresh = state["quote"] or quote
        if side == "sell":
            raw = fresh.get("lower") or fresh.get("bid") or 0
        else:
            raw = fresh.get("upper") or fresh.get("ask") or 0
        if not raw:
            return 0
        return int(round(raw / TICK)) * TICK

    flat = True
    for index, (side, offset, volume) in enumerate(legs):
        price = market_price(side, volume)
        if price <= 0:
            log("no market price, close not sent")
            finish(1)
        ref = str(9501 + index)
        if send(side, offset, volume, price, ref) != 0:
            finish(1)
        wait(5)
        tracked = state["closes"][ref]
        message = tracked.get("message") or ""
        if tracked.get("status") == "rejected" and ("\u5e73\u4eca" in message or "\u5e73\u6628" in message):
            other = tdapi.THOST_FTDC_OF_CloseToday if offset == tdapi.THOST_FTDC_OF_CloseYesterday else tdapi.THOST_FTDC_OF_CloseYesterday
            ref = str(9601 + index)
            if send(side, other, volume, price, ref) != 0:
                finish(1)
            wait(5)
            tracked = state["closes"][ref]
            offset = other
        filled = int(tracked.get("traded") or 0)
        if filled < volume and tracked.get("status") in ("1", "3", "a", "sending"):
            cancel_ref(tracked)
            time.sleep(0.4)
            left = volume - filled
            aggressive = sweep_price(side)
            ref = str(9701 + index)
            if aggressive > 0 and send(side, offset, left, aggressive, ref) == 0:
                wait(5)
                tracked = state["closes"][ref]
                filled += int(tracked.get("traded") or 0)
        log("result ref=%s status=%s traded=%s of %s" % (ref, tracked.get("status"), filled, volume))
        if filled < volume:
            flat = False
    if flat:
        drop_followed_open()
        log("pb close filled")
    else:
        log("pb close incomplete, check the risk client")
    finish(0 if flat else 1)


def main():
    _check_dates()
    if "--check" in sys.argv:
        target = action_time(datetime.now())
        print(target.strftime("%Y-%m-%d %H:%M:%S"), flush=True)
        return 0
    if not acquire_lock():
        return 0
    try:
        if "--cancel-now" in sys.argv:
            run_cancel_only()
            return 0
        run_night()
        return 0
    finally:
        release_lock()


if __name__ == "__main__":
    sys.exit(main() or 0)
