from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Pre-defined connection profiles
# ---------------------------------------------------------------------------
# SimNow (上期技术穿透式监管前置): BrokerID 9999, user 257515
#   AppID/AuthCode are official SimNow defaults; your own password required.
# Ronghang demo (融航分布式期货平台模拟盘): valid 2026-03-16 to 2026-04-16.
# ---------------------------------------------------------------------------
PROFILES: dict[str, dict[str, str]] = {
    "simnow1": {
        "front": "tcp://182.254.243.31:30001",
        "md_front": "tcp://182.254.243.31:30011",
        "broker": "9999",
        "user": "257515",
        "appid": "simnow_client_test",
        "authcode": "0000000000000000",
        "note": "SimNow group-1 (穿透式监管前置)",
    },
    "simnow2": {
        "front": "tcp://182.254.243.31:30002",
        "md_front": "tcp://182.254.243.31:30012",
        "broker": "9999",
        "user": "257515",
        "appid": "simnow_client_test",
        "authcode": "0000000000000000",
        "note": "SimNow group-2 (穿透式监管前置)",
    },
    "simnow3": {
        "front": "tcp://182.254.243.31:30003",
        "md_front": "tcp://182.254.243.31:30013",
        "broker": "9999",
        "user": "257515",
        "appid": "simnow_client_test",
        "authcode": "0000000000000000",
        "note": "SimNow group-3 (穿透式监管前置)",
    },
    "ronghang": {
        "front": "tcp://210.22.96.58:28111",
        "md_front": "tcp://124.160.66.120:41253",
        "broker": "RohonDemo",
        "user": "wxcs02",
        "note": "融航分布式期货平台模拟盘 (有效期 2026-03-16 至 2026-04-16). Password via --password or CTP_PASSWORD.",
    },
}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    profile_names = ", ".join(PROFILES)
    parser = argparse.ArgumentParser(
        description="CTP trader + market-data login probe (SimNow & Ronghang).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Available profiles: " + profile_names + "\n\n"
            "Quick-start examples:\n"
            "  # Ronghang demo (password via --password or CTP_PASSWORD)\n"
            "  python test_ronghang_simnow_login.py -p ronghang --password YOUR_PW --test-md\n\n"
            "  # SimNow group-1 (supply your own password)\n"
            "  python test_ronghang_simnow_login.py -p simnow1 --password YOUR_PW\n\n"
            "  # SimNow with market data + instrument subscription\n"
            "  python test_ronghang_simnow_login.py -p simnow1 --password YOUR_PW "
            "--test-md --subscribe rb2506,au2506,IF2506\n"
        ),
    )
    parser.add_argument(
        "-p", "--profile",
        choices=list(PROFILES),
        default=None,
        metavar="PROFILE",
        help=f"Pre-defined connection profile ({profile_names}). Sets front/broker/user/appid/authcode defaults.",
    )
    parser.add_argument(
        "--front", default=None,
        help="Trader front, e.g. tcp://182.254.243.31:30001",
    )
    parser.add_argument(
        "--md-front", dest="md_front", default=None,
        help="Market data front, e.g. tcp://182.254.243.31:30011",
    )
    parser.add_argument("--broker", default=None, help="Broker ID (9999 for SimNow, RohonDemo for Ronghang)")
    parser.add_argument("--user", default=None, help="Investor/user ID")
    parser.add_argument("--password", default=None, help="Trading password")
    parser.add_argument(
        "--appid", default=None,
        help="穿透式监管 App ID (SimNow default: simnow_client_test)",
    )
    parser.add_argument(
        "--authcode", default=None,
        help="穿透式监管 auth code (SimNow default: 0000000000000000)",
    )
    parser.add_argument(
        "--user-product-info", dest="user_product_info", default=None,
        help="UserProductInfo field (default: python-ctp)",
    )
    parser.add_argument(
        "--dll-dir", dest="dll_dir", default=None,
        help=(
            "Directory containing Ronghang replacement DLLs "
            "(thosttraderapi_se.dll, RohonBaseV64.dll, WinDataCollect.dll). "
            "Auto-detected from project tree when omitted."
        ),
    )
    parser.add_argument(
        "--flow-dir", dest="flow_dir", default="flow",
        help="Base directory for CTP API flow files (default: flow)",
    )
    parser.add_argument(
        "--timeout", type=int, default=20,
        help="Seconds to wait for login response (default: 20)",
    )
    parser.add_argument(
        "--skip-dll-staging", action="store_true", dest="skip_dll_staging",
        help="Skip prepending the Ronghang DLL directory to the Windows DLL search path",
    )
    parser.add_argument(
        "--new-password", dest="new_password", default=None,
        help=(
            "New password to set when CTP returns ErrorID=140 (first-login must change "
            "password). If omitted and 140 is received, the script will print instructions."
        ),
    )
    parser.add_argument(
        "--test-md", action="store_true", dest="test_md",
        help="After trader login, also test market data front connectivity",
    )
    parser.add_argument(
        "--subscribe", default=None,
        help=(
            "Comma-separated instrument IDs to receive ticks for (requires --test-md), "
            "e.g. rb2506,au2506,IF2506"
        ),
    )
    parser.add_argument(
        "--query-account", action="store_true",
        help="After trader login, run ReqQryTradingAccount and print account balances",
    )
    parser.add_argument(
        "--query-position", action="store_true",
        help="After trader login, run ReqQryInvestorPosition and print non-zero positions",
    )
    parser.add_argument(
        "--query-instrument", default=None,
        help="Query an instrument by InstrumentID, or use with --order-product for discovery",
    )
    parser.add_argument(
        "--order-test", action="store_true",
        help="Run a live insert/cancel order test after login",
    )
    parser.add_argument(
        "--order-instrument", default=None,
        help="InstrumentID to use for the order test, e.g. rb2605",
    )
    parser.add_argument(
        "--order-exchange", default="SHFE",
        help="ExchangeID for instrument discovery/order test, default SHFE",
    )
    parser.add_argument(
        "--order-product", default="rb",
        help="ProductID used to auto-discover a tradable contract when --order-instrument is omitted",
    )
    parser.add_argument(
        "--order-direction", choices=["buy", "sell"], default="buy",
        help="Direction for the order test, default buy",
    )
    parser.add_argument(
        "--order-volume", type=int, default=1,
        help="Volume for the order test, default 1",
    )
    parser.add_argument(
        "--order-price", type=float, default=None,
        help="Explicit limit price for the order test; if omitted, the script uses the daily limit price",
    )
    parser.add_argument(
        "--fill-order", action="store_true",
        help=(
            "Place the order at ask price (buy) / bid price (sell) to seek immediate fill, "
            "instead of the daily limit price. Waits for AllTraded; does NOT cancel."
        ),
    )
    return parser


def apply_profile_defaults(args: argparse.Namespace) -> None:
    """Fill unset CLI args from the selected profile, then from environment variables."""
    profile: dict[str, str] = PROFILES.get(args.profile, {}) if args.profile else {}
    env_map: dict[str, str | None] = {
        "broker": os.getenv("CTP_BROKER_ID"),
        "user": os.getenv("CTP_USER_ID"),
        "password": os.getenv("CTP_PASSWORD"),
        "appid": os.getenv("CTP_APP_ID"),
        "authcode": os.getenv("CTP_AUTH_CODE"),
        "user_product_info": os.getenv("CTP_USER_PRODUCT_INFO"),
        "dll_dir": os.getenv("RONGHANG_DLL_DIR"),
    }

    def resolve(attr: str, fallback: str = "") -> str:
        """Precedence: CLI → profile → env var → fallback."""
        cli_val = getattr(args, attr, None)
        if cli_val is not None:
            return cli_val
        profile_val = profile.get(attr)
        if profile_val is not None:
            return profile_val
        env_val = env_map.get(attr)
        if env_val:
            return env_val
        return fallback

    args.broker = resolve("broker", "9999")
    args.user = resolve("user", "")
    args.password = resolve("password", "")
    args.appid = resolve("appid", "")
    args.authcode = resolve("authcode", "")
    args.user_product_info = resolve("user_product_info", "python-ctp")
    args.dll_dir = resolve("dll_dir", "")
    if not hasattr(args, "new_password") or args.new_password is None:
        args.new_password = os.getenv("CTP_NEW_PASSWORD", None)

    # front / md_front only come from CLI or profile (no env var)
    if args.front is None:
        args.front = profile.get("front", "")
    if args.md_front is None:
        args.md_front = profile.get("md_front", "")


# ---------------------------------------------------------------------------
# DLL helpers
# ---------------------------------------------------------------------------

def find_vendor_dll_dir(project_root: Path) -> Path | None:
    """Walk project tree to locate the Ronghang Windows 64-bit DLL directory."""
    required = {"thosttraderapi_se.dll", "RohonBaseV64.dll", "WinDataCollect.dll"}
    for candidate in project_root.rglob("thosttraderapi_se.dll"):
        dll_dir = candidate.parent
        present = {item.name for item in dll_dir.iterdir() if item.is_file()}
        if required.issubset(present):
            return dll_dir
    return None


def stage_vendor_dll_dir(dll_dir: Path) -> list[Any]:
    """Prepend dll_dir to the Windows DLL search path and explicitly pre-load Ronghang DLLs."""
    import ctypes

    handles: list[Any] = []
    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        handles.append(os.add_dll_directory(str(dll_dir)))
    os.environ["PATH"] = str(dll_dir) + os.pathsep + os.environ.get("PATH", "")

    # Explicitly pre-load the Ronghang DLLs in dependency order so that
    # WinDataCollect.dll and RohonBaseV64.dll are fully initialised in this
    # process before the CTP API creates its first session.
    load_order = [
        "msvcp100.dll",
        "msvcr100.dll",
        "mfc100.dll",
        "RohonBaseV64.dll",
        "WinDataCollect.dll",
        "thosttraderapi_se.dll",
    ]
    for name in load_order:
        dll_path = dll_dir / name
        if dll_path.exists():
            try:
                ctypes.windll.LoadLibrary(str(dll_path))
            except OSError as exc:
                print(f"Warning: could not pre-load {name}: {exc}", file=sys.stderr)

    return handles


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def describe_rsp_info(rsp_info: Any) -> str:
    if rsp_info is None:
        return "ErrorID=0"
    message = getattr(rsp_info, "ErrorMsg", "") or ""
    return f"ErrorID={getattr(rsp_info, 'ErrorID', 'unknown')} ErrorMsg={message}"


# ---------------------------------------------------------------------------
# Trader login
# ---------------------------------------------------------------------------

class TraderLoginApp:
    def __init__(self, tdapi: Any, args: argparse.Namespace) -> None:
        self.tdapi = tdapi
        self.args = args
        self.api: Any = None
        self.spi: Any = None
        self.done = threading.Event()
        self.error: str | None = None
        self.result: dict[str, Any] | None = None
        self.request_id = 0
        self.base_order_ref = 1
        self.account_queried = False
        self.position_queried = False
        self.instrument_queried = False
        self.depth_queried = False
        self.settlement_confirmed = False
        self.order_submitted = False
        self.order_finished = False
        self.positions: list[dict[str, Any]] = []
        self.instrument_rows: list[dict[str, Any]] = []
        self.selected_instrument: dict[str, Any] | None = None
        self.depth_market: dict[str, Any] | None = None
        self.pending_cancel = False
        self.fill_order_traded = False
        self.active_order_ref: str | None = None
        self.active_front_id: int | None = None
        self.active_session_id: int | None = None
        self.active_exchange_id: str | None = None

    def next_request_id(self) -> int:
        self.request_id += 1
        return self.request_id

    def next_order_ref(self) -> str:
        self.base_order_ref += 1
        return str(self.base_order_ref)

    def fail(self, message: str) -> None:
        if self.error is None:
            self.error = message
        self.done.set()

    def succeed(self, result: dict[str, Any]) -> None:
        self.result = result
        self.done.set()

    def run(self) -> int:
        flow_dir = Path(self.args.flow_dir, "td").resolve()
        flow_dir.mkdir(parents=True, exist_ok=True)

        self.api = self.tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(str(flow_dir) + os.sep)
        self.spi = self._build_spi()
        self.api.RegisterSpi(self.spi)
        self.api.SubscribePrivateTopic(self.tdapi.THOST_TERT_QUICK)
        self.api.SubscribePublicTopic(self.tdapi.THOST_TERT_QUICK)
        self.api.RegisterFront(self.args.front)

        print(f"\n[TD] Connecting → {self.args.front}")
        self.api.Init()

        finished = self.done.wait(timeout=self.args.timeout)
        time.sleep(0.2)

        try:
            self.api.Release()
        except Exception:
            pass

        if not finished:
            print(f"[TD] Timed out after {self.args.timeout}s.", file=sys.stderr)
            return 2

        if self.error:
            print(f"[TD] {self.error}", file=sys.stderr)
            return 1

        print("[TD] Login succeeded.")
        if self.result:
            for key, value in self.result.items():
                print(f"     {key}: {value}")
        return 0

    def advance_workflow(self) -> None:
        if self.args.query_account and not self.account_queried:
            self.send_query_account()
            return
        if self.args.query_position and not self.position_queried:
            self.send_query_position()
            return
        if (self.args.query_instrument or self.args.order_test) and not self.instrument_queried:
            self.send_query_instrument()
            return
        if self.args.order_test and not self.settlement_confirmed:
            self.send_settlement_confirm()
            return
        if self.args.order_test and not self.depth_queried:
            if self.selected_instrument is None:
                self.fail("Order test could not find a tradable instrument.")
                return
            self.send_query_depth_market()
            return
        if self.args.order_test and not self.order_submitted:
            self.send_order_insert()
            return
        if self.args.order_test and not self.order_finished:
            return
        self.done.set()

    def send_query_account(self) -> None:
        req = self.tdapi.CThostFtdcQryTradingAccountField()
        req.BrokerID = self.args.broker
        req.InvestorID = self.args.user
        req.CurrencyID = "CNY"
        rid = self.next_request_id()
        ret = self.api.ReqQryTradingAccount(req, rid)
        if ret != 0:
            self.fail(f"ReqQryTradingAccount returned {ret}")
            return
        self.account_queried = True
        print("[TD] Sent ReqQryTradingAccount")

    def send_query_position(self) -> None:
        req = self.tdapi.CThostFtdcQryInvestorPositionField()
        req.BrokerID = self.args.broker
        req.InvestorID = self.args.user
        rid = self.next_request_id()
        ret = self.api.ReqQryInvestorPosition(req, rid)
        if ret != 0:
            self.fail(f"ReqQryInvestorPosition returned {ret}")
            return
        self.position_queried = True
        print("[TD] Sent ReqQryInvestorPosition")

    def send_query_instrument(self) -> None:
        req = self.tdapi.CThostFtdcQryInstrumentField()
        req.ExchangeID = self.args.order_exchange
        explicit_instrument = self.args.order_instrument or self.args.query_instrument
        if explicit_instrument:
            req.InstrumentID = explicit_instrument
        else:
            req.ProductID = self.args.order_product
        rid = self.next_request_id()
        ret = self.api.ReqQryInstrument(req, rid)
        if ret != 0:
            self.fail(f"ReqQryInstrument returned {ret}")
            return
        self.instrument_queried = True
        if explicit_instrument:
            print(f"[TD] Sent ReqQryInstrument  instrument={explicit_instrument}")
        else:
            print(f"[TD] Sent ReqQryInstrument  exchange={self.args.order_exchange} product={self.args.order_product}")

    def send_query_depth_market(self) -> None:
        req = self.tdapi.CThostFtdcQryDepthMarketDataField()
        req.ExchangeID = self.selected_instrument["exchange_id"]
        req.InstrumentID = self.selected_instrument["instrument_id"]
        rid = self.next_request_id()
        ret = self.api.ReqQryDepthMarketData(req, rid)
        if ret != 0:
            self.fail(f"ReqQryDepthMarketData returned {ret}")
            return
        self.depth_queried = True
        print(f"[TD] Sent ReqQryDepthMarketData  instrument={self.selected_instrument['instrument_id']}")

    def send_settlement_confirm(self) -> None:
        req = self.tdapi.CThostFtdcSettlementInfoConfirmField()
        req.BrokerID = self.args.broker
        req.InvestorID = self.args.user
        rid = self.next_request_id()
        ret = self.api.ReqSettlementInfoConfirm(req, rid)
        if ret != 0:
            self.fail(f"ReqSettlementInfoConfirm returned {ret}")
            return
        self.settlement_confirmed = True
        print("[TD] Sent ReqSettlementInfoConfirm")

    def send_order_insert(self) -> None:
        if self.selected_instrument is None:
            self.fail("Order test requires a selected instrument.")
            return
        req = self.tdapi.CThostFtdcInputOrderField()
        req.BrokerID = self.args.broker
        req.InvestorID = self.args.user
        req.UserID = self.args.user
        req.InstrumentID = self.selected_instrument["instrument_id"]
        req.ExchangeID = self.selected_instrument["exchange_id"]
        req.Direction = (
            self.tdapi.THOST_FTDC_D_Buy
            if self.args.order_direction == "buy"
            else self.tdapi.THOST_FTDC_D_Sell
        )
        req.CombOffsetFlag = self.tdapi.THOST_FTDC_OF_Open
        req.CombHedgeFlag = self.tdapi.THOST_FTDC_HF_Speculation
        req.OrderPriceType = self.tdapi.THOST_FTDC_OPT_LimitPrice
        req.TimeCondition = self.tdapi.THOST_FTDC_TC_GFD
        req.VolumeCondition = self.tdapi.THOST_FTDC_VC_AV
        req.ContingentCondition = self.tdapi.THOST_FTDC_CC_Immediately
        req.ForceCloseReason = self.tdapi.THOST_FTDC_FCC_NotForceClose
        req.IsAutoSuspend = 0
        req.UserForceClose = 0
        req.MinVolume = 1
        req.VolumeTotalOriginal = self.args.order_volume
        req.OrderRef = self.next_order_ref()
        req.RequestID = self.next_request_id()

        if self.args.order_price is not None:
            req.LimitPrice = self.args.order_price
        elif self.depth_market is not None:
            if getattr(self.args, "fill_order", False):
                # Use ask price (buy) or bid price (sell) to seek immediate fill
                price = (
                    self.depth_market["ask_price1"]
                    if self.args.order_direction == "buy"
                    else self.depth_market["bid_price1"]
                )
                # Fall back to last_price if bid/ask is infinity (no market)
                inf = 1.7976931348623157e+308
                if price >= inf or price <= 0:
                    price = self.depth_market["last_price"]
                req.LimitPrice = price
            else:
                req.LimitPrice = (
                    self.depth_market["lower_limit_price"]
                    if self.args.order_direction == "buy"
                    else self.depth_market["upper_limit_price"]
                )
        else:
            self.fail("Order test requires depth market data or an explicit --order-price.")
            return

        ret = self.api.ReqOrderInsert(req, req.RequestID)
        if ret != 0:
            self.fail(f"ReqOrderInsert returned {ret}")
            return
        self.order_submitted = True
        self.active_order_ref = req.OrderRef
        self.active_exchange_id = req.ExchangeID
        print(
            f"[TD] Sent ReqOrderInsert  instrument={req.InstrumentID} direction={self.args.order_direction} "
            f"price={req.LimitPrice} volume={req.VolumeTotalOriginal}"
        )

    def send_order_cancel(self) -> None:
        if not self.active_order_ref or self.active_front_id is None or self.active_session_id is None:
            self.fail("Order cancel requires FrontID, SessionID, and OrderRef.")
            return
        req = self.tdapi.CThostFtdcInputOrderActionField()
        req.BrokerID = self.args.broker
        req.InvestorID = self.args.user
        req.UserID = self.args.user
        req.ExchangeID = self.active_exchange_id or self.args.order_exchange
        req.InstrumentID = self.selected_instrument["instrument_id"] if self.selected_instrument else ""
        req.ActionFlag = self.tdapi.THOST_FTDC_AF_Delete
        req.OrderActionRef = self.next_request_id()
        req.RequestID = req.OrderActionRef
        req.FrontID = self.active_front_id
        req.SessionID = self.active_session_id
        req.OrderRef = self.active_order_ref
        ret = self.api.ReqOrderAction(req, req.RequestID)
        if ret != 0:
            self.fail(f"ReqOrderAction returned {ret}")
            return
        self.pending_cancel = True
        print(f"[TD] Sent ReqOrderAction cancel  order_ref={self.active_order_ref}")

    def _build_spi(self) -> Any:
        app = self
        tdapi = self.tdapi

        class TraderSpi(tdapi.CThostFtdcTraderSpi):
            def __init__(self) -> None:
                super().__init__()

            def send_authenticate(self) -> None:
                req = tdapi.CThostFtdcReqAuthenticateField()
                req.BrokerID = app.args.broker
                req.UserID = app.args.user
                req.AppID = app.args.appid
                req.AuthCode = app.args.authcode
                req.UserProductInfo = app.args.user_product_info[:10]
                rid = app.next_request_id()
                ret = app.api.ReqAuthenticate(req, rid)
                if ret != 0:
                    app.fail(f"ReqAuthenticate returned {ret}")
                    return
                print(f"[TD] Sent ReqAuthenticate  appid={app.args.appid}")

            def send_login(self) -> None:
                req = tdapi.CThostFtdcReqUserLoginField()
                req.BrokerID = app.args.broker
                req.UserID = app.args.user
                req.Password = app.args.password
                req.UserProductInfo = app.args.user_product_info[:10]
                rid = app.next_request_id()
                ret = app.api.ReqUserLogin(req, rid)
                if ret != 0:
                    app.fail(f"ReqUserLogin returned {ret}")
                    return
                print(f"[TD] Sent ReqUserLogin  broker={app.args.broker}  user={app.args.user}")

            def send_password_update(self) -> None:
                req = tdapi.CThostFtdcUserPasswordUpdateField()
                req.BrokerID = app.args.broker
                req.UserID = app.args.user
                req.OldPassword = app.args.password
                req.NewPassword = app.args.new_password
                rid = app.next_request_id()
                ret = app.api.ReqUserPasswordUpdate(req, rid)
                if ret != 0:
                    app.fail(f"ReqUserPasswordUpdate returned {ret}")
                    return
                print("[TD] Sent ReqUserPasswordUpdate (old→new)")

            def OnFrontConnected(self) -> None:
                print("[TD] OnFrontConnected")
                if app.args.appid and app.args.authcode:
                    self.send_authenticate()
                else:
                    self.send_login()

            def OnFrontDisconnected(self, reason: int) -> None:
                app.fail(f"OnFrontDisconnected reason={reason}")

            def OnHeartBeatWarning(self, time_lapse: int) -> None:
                print(f"[TD] OnHeartBeatWarning time_lapse={time_lapse}")

            def OnRspAuthenticate(
                self, auth_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                print(f"[TD] OnRspAuthenticate  {describe_rsp_info(rsp_info)}")
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"Authentication failed: {describe_rsp_info(rsp_info)}")
                    return
                self.send_login()

            def OnRspUserLogin(
                self, login_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                print(f"[TD] OnRspUserLogin  {describe_rsp_info(rsp_info)}")
                error_id = getattr(rsp_info, "ErrorID", 0) if rsp_info else 0
                if error_id == 140:
                    if app.args.new_password:
                        print("[TD] ErrorID=140: first-login password change required — sending ReqUserPasswordUpdate")
                        self.send_password_update()
                    else:
                        app.fail(
                            "ErrorID=140: SimNow requires a password change on first API login.\n"
                            "  Option A: add --new-password NEW_PW to change it via the API.\n"
                            "  Option B: log in at www.simnow.com.cn → 个人中心 → 修改密码 first."
                        )
                    return
                if error_id:
                    app.fail(f"Login failed: {describe_rsp_info(rsp_info)}")
                    return
                result = {
                    "broker_id": getattr(login_field, "BrokerID", ""),
                    "user_id": getattr(login_field, "UserID", ""),
                    "trading_day": getattr(login_field, "TradingDay", ""),
                    "login_time": getattr(login_field, "LoginTime", ""),
                    "front_id": getattr(login_field, "FrontID", ""),
                    "session_id": getattr(login_field, "SessionID", ""),
                    "max_order_ref": getattr(login_field, "MaxOrderRef", ""),
                    "system_name": getattr(login_field, "SystemName", ""),
                }
                try:
                    app.base_order_ref = int(getattr(login_field, "MaxOrderRef", "0") or 0)
                except ValueError:
                    app.base_order_ref = 0
                app.result = result
                app.advance_workflow()

            def OnRspUserPasswordUpdate(
                self, update_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                print(f"[TD] OnRspUserPasswordUpdate  {describe_rsp_info(rsp_info)}")
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"Password update failed: {describe_rsp_info(rsp_info)}")
                    return
                print("[TD] Password changed — retrying login with new password")
                app.args.password = app.args.new_password
                self.send_login()

            def OnRspQryTradingAccount(
                self, account_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"QryTradingAccount failed: {describe_rsp_info(rsp_info)}")
                    return
                if account_field is not None:
                    print("[TD] Trading account:")
                    print(f"     balance: {getattr(account_field, 'Balance', 0)}")
                    print(f"     available: {getattr(account_field, 'Available', 0)}")
                    print(f"     curr_margin: {getattr(account_field, 'CurrMargin', 0)}")
                    print(f"     position_profit: {getattr(account_field, 'PositionProfit', 0)}")
                    print(f"     close_profit: {getattr(account_field, 'CloseProfit', 0)}")
                    print(f"     commission: {getattr(account_field, 'Commission', 0)}")
                if is_last:
                    app.advance_workflow()

            def OnRspQryInvestorPosition(
                self, position_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"QryInvestorPosition failed: {describe_rsp_info(rsp_info)}")
                    return
                if position_field is not None:
                    position = getattr(position_field, "Position", 0)
                    today_position = getattr(position_field, "TodayPosition", 0)
                    yd_position = getattr(position_field, "YdPosition", 0)
                    if position or today_position or yd_position:
                        app.positions.append(
                            {
                                "instrument_id": getattr(position_field, "InstrumentID", ""),
                                "exchange_id": getattr(position_field, "ExchangeID", ""),
                                "direction": getattr(position_field, "PosiDirection", ""),
                                "position": position,
                                "today_position": today_position,
                                "yd_position": yd_position,
                                "use_margin": getattr(position_field, "UseMargin", 0),
                                "position_profit": getattr(position_field, "PositionProfit", 0),
                            }
                        )
                if is_last:
                    print(f"[TD] Non-zero positions: {len(app.positions)}")
                    for row in app.positions[:10]:
                        print(
                            "     "
                            f"{row['instrument_id']} {row['exchange_id']} dir={row['direction']} "
                            f"pos={row['position']} today={row['today_position']} yd={row['yd_position']} "
                            f"pnl={row['position_profit']} margin={row['use_margin']}"
                        )
                    app.advance_workflow()

            def OnRspQryInstrument(
                self, instrument_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"QryInstrument failed: {describe_rsp_info(rsp_info)}")
                    return
                if instrument_field is not None:
                    row = {
                        "instrument_id": getattr(instrument_field, "InstrumentID", ""),
                        "exchange_id": getattr(instrument_field, "ExchangeID", ""),
                        "product_id": getattr(instrument_field, "ProductID", ""),
                        "price_tick": getattr(instrument_field, "PriceTick", 0),
                        "is_trading": getattr(instrument_field, "IsTrading", 0),
                        "volume_multiple": getattr(instrument_field, "VolumeMultiple", 0),
                    }
                    app.instrument_rows.append(row)
                    if app.selected_instrument is None and row["is_trading"]:
                        explicit = app.args.order_instrument or app.args.query_instrument
                        if explicit:
                            if row["instrument_id"] == explicit:
                                app.selected_instrument = row
                        elif row["product_id"] == app.args.order_product:
                            app.selected_instrument = row
                if is_last:
                    print(f"[TD] Instruments returned: {len(app.instrument_rows)}")
                    for row in app.instrument_rows[:10]:
                        print(
                            "     "
                            f"{row['instrument_id']} {row['exchange_id']} product={row['product_id']} "
                            f"tick={row['price_tick']} trading={row['is_trading']} volmul={row['volume_multiple']}"
                        )
                    if app.args.order_test and app.selected_instrument is None:
                        app.fail("No tradable instrument found for the order test.")
                        return
                    app.advance_workflow()

            def OnRspQryDepthMarketData(
                self, market_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"QryDepthMarketData failed: {describe_rsp_info(rsp_info)}")
                    return
                if market_field is not None:
                    app.depth_market = {
                        "instrument_id": getattr(market_field, "InstrumentID", ""),
                        "last_price": getattr(market_field, "LastPrice", 0),
                        "bid_price1": getattr(market_field, "BidPrice1", 0),
                        "ask_price1": getattr(market_field, "AskPrice1", 0),
                        "lower_limit_price": getattr(market_field, "LowerLimitPrice", 0),
                        "upper_limit_price": getattr(market_field, "UpperLimitPrice", 0),
                        "update_time": getattr(market_field, "UpdateTime", ""),
                    }
                    print("[TD] Depth market:")
                    print(f"     instrument: {app.depth_market['instrument_id']}")
                    print(f"     last_price: {app.depth_market['last_price']}")
                    print(f"     bid1 / ask1: {app.depth_market['bid_price1']} / {app.depth_market['ask_price1']}")
                    print(
                        f"     lower_limit / upper_limit: {app.depth_market['lower_limit_price']} / "
                        f"{app.depth_market['upper_limit_price']}"
                    )
                    print(f"     update_time: {app.depth_market['update_time']}")
                if is_last:
                    app.advance_workflow()

            def OnRspSettlementInfoConfirm(
                self, confirm_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                print(f"[TD] OnRspSettlementInfoConfirm  {describe_rsp_info(rsp_info)}")
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"SettlementInfoConfirm failed: {describe_rsp_info(rsp_info)}")
                    return
                app.advance_workflow()

            def OnRspOrderInsert(
                self, input_order: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"RspOrderInsert failed: {describe_rsp_info(rsp_info)}")

            def OnErrRtnOrderInsert(self, input_order: Any, rsp_info: Any) -> None:
                app.fail(f"ErrRtnOrderInsert: {describe_rsp_info(rsp_info)}")

            def OnRspOrderAction(
                self, input_order_action: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"RspOrderAction failed: {describe_rsp_info(rsp_info)}")

            def OnErrRtnOrderAction(self, order_action: Any, rsp_info: Any) -> None:
                app.fail(f"ErrRtnOrderAction: {describe_rsp_info(rsp_info)}")

            def OnRtnOrder(self, order_field: Any) -> None:
                if order_field is None:
                    return
                order_ref = getattr(order_field, "OrderRef", "")
                order_status = getattr(order_field, "OrderStatus", "")
                submit_status = getattr(order_field, "OrderSubmitStatus", "")
                status_msg = getattr(order_field, "StatusMsg", "")
                print(
                    f"[TD] OnRtnOrder  order_ref={order_ref} status={order_status} "
                    f"submit_status={submit_status} msg={status_msg}"
                )
                if app.order_submitted and order_ref == app.active_order_ref:
                    app.active_front_id = getattr(order_field, "FrontID", 0)
                    app.active_session_id = getattr(order_field, "SessionID", 0)
                    app.active_exchange_id = getattr(order_field, "ExchangeID", "")
                    if getattr(app.args, "fill_order", False):
                        # Fill mode: wait for AllTraded; do NOT cancel
                        if order_status == app.tdapi.THOST_FTDC_OST_AllTraded:
                            app.order_finished = True
                            print("[TD] Order filled: AllTraded confirmed.")
                            app.advance_workflow()
                            return
                        if order_status == app.tdapi.THOST_FTDC_OST_Canceled:
                            app.fail("Order was cancelled before fill.")
                            return
                    else:
                        if (
                            not app.pending_cancel
                            and order_status in {
                                app.tdapi.THOST_FTDC_OST_NoTradeQueueing,
                                app.tdapi.THOST_FTDC_OST_NoTradeNotQueueing,
                                app.tdapi.THOST_FTDC_OST_PartTradedQueueing,
                                app.tdapi.THOST_FTDC_OST_Unknown,
                            }
                        ):
                            app.send_order_cancel()
                            return
                        if order_status == app.tdapi.THOST_FTDC_OST_Canceled:
                            app.order_finished = True
                            print("[TD] Order test finished: insert accepted and cancel confirmed.")
                            app.advance_workflow()
                            return
                        if order_status == app.tdapi.THOST_FTDC_OST_AllTraded:
                            app.order_finished = True
                            print("[TD] Order test order was fully traded.")
                            app.advance_workflow()
                            return

            def OnRtnTrade(self, trade_field: Any) -> None:
                if trade_field is None:
                    return
                instrument = getattr(trade_field, "InstrumentID", "")
                direction = getattr(trade_field, "Direction", "")
                price = getattr(trade_field, "Price", 0)
                volume = getattr(trade_field, "Volume", 0)
                trade_id = getattr(trade_field, "TradeID", "")
                trade_time = getattr(trade_field, "TradeTime", "")
                print(
                    f"[TD] OnRtnTrade  trade_id={trade_id} instrument={instrument} "
                    f"direction={direction} price={price} volume={volume} time={trade_time}"
                )

            def OnRspError(self, rsp_info: Any, request_id: int, is_last: bool) -> None:
                print(f"[TD] OnRspError  {describe_rsp_info(rsp_info)}")

        return TraderSpi()


# ---------------------------------------------------------------------------
# Market data login + optional tick subscription
# ---------------------------------------------------------------------------

class MdLoginApp:
    def __init__(self, mdapi: Any, tdapi: Any, args: argparse.Namespace) -> None:
        self.mdapi = mdapi
        self.tdapi = tdapi  # used for struct creation (same data types)
        self.args = args
        self.api: Any = None
        self.spi: Any = None
        self.done = threading.Event()
        self.ticks_done = threading.Event()
        self.error: str | None = None
        self.result: dict[str, Any] | None = None
        self.request_id = 0
        self.instruments: list[str] = [
            s.strip() for s in (args.subscribe or "").split(",") if s.strip()
        ]
        self.received_ticks: dict[str, dict[str, Any]] = {}

    def next_request_id(self) -> int:
        self.request_id += 1
        return self.request_id

    def fail(self, message: str) -> None:
        if self.error is None:
            self.error = message
        self.done.set()
        self.ticks_done.set()

    def succeed(self, result: dict[str, Any]) -> None:
        self.result = result
        self.done.set()

    def run(self) -> int:
        flow_dir = Path(self.args.flow_dir, "md").resolve()
        flow_dir.mkdir(parents=True, exist_ok=True)

        self.api = self.mdapi.CThostFtdcMdApi.CreateFtdcMdApi(str(flow_dir) + os.sep)
        self.spi = self._build_spi()
        self.api.RegisterSpi(self.spi)
        self.api.RegisterFront(self.args.md_front)

        print(f"\n[MD] Connecting → {self.args.md_front}")
        self.api.Init()

        finished = self.done.wait(timeout=self.args.timeout)
        if finished and not self.error and self.instruments:
            self.ticks_done.wait(timeout=10)

        time.sleep(0.2)
        try:
            self.api.Release()
        except Exception:
            pass

        if not finished:
            print(f"[MD] Timed out after {self.args.timeout}s.", file=sys.stderr)
            return 2

        if self.error:
            print(f"[MD] {self.error}", file=sys.stderr)
            return 1

        print("[MD] Login succeeded.")
        if self.result:
            for key, value in self.result.items():
                print(f"     {key}: {value}")

        if self.received_ticks:
            print("[MD] Ticks received:")
            for inst, tick in self.received_ticks.items():
                print(
                    f"     {inst}  LastPrice={tick.get('last_price')}  "
                    f"Bid={tick.get('bid1')}  Ask={tick.get('ask1')}  "
                    f"Volume={tick.get('volume')}  Time={tick.get('update_time')}"
                )
        elif self.instruments:
            waiting = ", ".join(self.instruments)
            print(f"[MD] No ticks received for {waiting} (market may be closed or instruments misspelled)")

        return 0

    def _build_spi(self) -> Any:
        app = self
        mdapi = self.mdapi
        tdapi = self.tdapi

        class MdSpi(mdapi.CThostFtdcMdSpi):
            def __init__(self) -> None:
                super().__init__()

            def OnFrontConnected(self) -> None:
                print("[MD] OnFrontConnected")
                req = tdapi.CThostFtdcReqUserLoginField()
                req.BrokerID = app.args.broker
                req.UserID = app.args.user
                req.Password = app.args.password
                rid = app.next_request_id()
                ret = app.api.ReqUserLogin(req, rid)
                if ret != 0:
                    app.fail(f"MD ReqUserLogin returned {ret}")
                    return
                print(f"[MD] Sent ReqUserLogin  broker={app.args.broker}  user={app.args.user}")

            def OnFrontDisconnected(self, reason: int) -> None:
                app.fail(f"OnFrontDisconnected reason={reason}")

            def OnRspUserLogin(
                self, login_field: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                print(f"[MD] OnRspUserLogin  {describe_rsp_info(rsp_info)}")
                if rsp_info is not None and getattr(rsp_info, "ErrorID", 0):
                    app.fail(f"MD login failed: {describe_rsp_info(rsp_info)}")
                    return
                result: dict[str, Any] = {
                    "trading_day": getattr(login_field, "TradingDay", ""),
                    "login_time": getattr(login_field, "LoginTime", ""),
                    "front_id": getattr(login_field, "FrontID", ""),
                    "session_id": getattr(login_field, "SessionID", ""),
                }
                if app.instruments:
                    encoded_instruments = [instrument.encode("ascii") for instrument in app.instruments]
                    ret = app.api.SubscribeMarketData(encoded_instruments, len(encoded_instruments))
                    if ret != 0:
                        print(f"[MD] SubscribeMarketData returned {ret}", file=sys.stderr)
                    else:
                        print(f"[MD] Subscribed → {', '.join(app.instruments)}")
                app.succeed(result)

            def OnRspError(self, rsp_info: Any, request_id: int, is_last: bool) -> None:
                print(f"[MD] OnRspError  {describe_rsp_info(rsp_info)}")

            def OnRspSubMarketData(
                self, specific_instrument: Any, rsp_info: Any, request_id: int, is_last: bool
            ) -> None:
                if specific_instrument is not None:
                    inst_id = getattr(specific_instrument, "InstrumentID", "")
                    err_id = getattr(rsp_info, "ErrorID", 0) if rsp_info else 0
                    if err_id:
                        print(f"[MD] Subscribe {inst_id} FAILED  {describe_rsp_info(rsp_info)}")
                    else:
                        print(f"[MD] Subscribe {inst_id}  OK")

            def OnRtnDepthMarketData(self, depth_md: Any) -> None:
                if depth_md is None:
                    return
                inst_id = getattr(depth_md, "InstrumentID", "")
                if inst_id in app.instruments and inst_id not in app.received_ticks:
                    app.received_ticks[inst_id] = {
                        "last_price": getattr(depth_md, "LastPrice", "N/A"),
                        "volume": getattr(depth_md, "Volume", "N/A"),
                        "bid1": getattr(depth_md, "BidPrice1", "N/A"),
                        "ask1": getattr(depth_md, "AskPrice1", "N/A"),
                        "update_time": getattr(depth_md, "UpdateTime", ""),
                    }
                    print(
                        f"[MD] Tick  {inst_id}  "
                        f"LastPrice={app.received_ticks[inst_id]['last_price']}"
                    )
                    if len(app.received_ticks) >= len(app.instruments):
                        app.ticks_done.set()

        return MdSpi()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    apply_profile_defaults(args)

    if args.profile:
        note = PROFILES[args.profile].get("note", "")
        print(f"Profile: {args.profile}  —  {note}")

    if not args.front:
        parser.error("No trader front. Use --front or -p PROFILE.")
    if not args.user:
        parser.error("No user ID. Use --user or -p PROFILE.")
    if not args.password:
        parser.error("No password. Use --password, -p PROFILE, or set CTP_PASSWORD.")

    # --- DLL staging (must happen before importing openctp_ctp) ---------------
    project_root = Path(__file__).resolve().parents[1]
    dll_dir: Path | None = (
        Path(args.dll_dir).resolve() if args.dll_dir else find_vendor_dll_dir(project_root)
    )
    dll_handles: list[Any] = []

    if not args.skip_dll_staging:
        if dll_dir is None:
            print(
                "Warning: Ronghang DLL directory not found automatically. "
                "Continuing without DLL staging.",
                file=sys.stderr,
            )
        else:
            dll_handles = stage_vendor_dll_dir(dll_dir)
            print(f"Ronghang DLL dir: {dll_dir}")

    # --- Import CTP bindings (after DLL staging!) ----------------------------
    from openctp_ctp import mdapi, tdapi  # noqa: PLC0415

    # --- Trader login ---------------------------------------------------------
    td_app = TraderLoginApp(tdapi=tdapi, args=args)
    td_exit = td_app.run()

    # --- Market data test (optional) ------------------------------------------
    md_exit = 0
    if args.test_md:
        if not args.md_front:
            print(
                "Warning: --test-md requested but no market data front is set. "
                "Add --md-front or use a profile that includes one.",
                file=sys.stderr,
            )
        else:
            md_app = MdLoginApp(mdapi=mdapi, tdapi=tdapi, args=args)
            md_exit = md_app.run()

    # --- Release DLL handles --------------------------------------------------
    for handle in dll_handles:
        close_fn = getattr(handle, "close", None)
        if callable(close_fn):
            close_fn()

    return td_exit or md_exit


if __name__ == "__main__":
    raise SystemExit(main())