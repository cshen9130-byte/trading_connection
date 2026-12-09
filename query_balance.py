"""Connect to the Ronghang CTP trade front and query account balance.

Reads congfig.txt. Account id and password are optional in that file:

    userid: 123456
    password: ******

Without them the script only checks that the trade front completes the CTP handshake.
"""

import os
import re
import sys
import threading
import time

from openctp_ctp import thosttraderapi as tdapi

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "congfig.txt")
FLOW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flow")


def decode_text(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("gbk", errors="replace").strip()
    text = str(value).strip()
    try:
        fixed = text.encode("latin1").decode("gbk")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    # Keep the original when it is already readable Chinese / ASCII.
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return text
    return fixed or text


def rsp_message(info):
    if info is None:
        return 0, ""
    return int(info.ErrorID), decode_text(info.ErrorMsg)


def load_config(path):
    raw = open(path, "rb").read()
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        text = raw.decode("utf-8", errors="replace")

    cfg = {
        "appid": "",
        "auth_code": "",
        "broker_id": "",
        "userid": "",
        "password": "",
        "trade_front": "",
    }
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "交易地址" in stripped:
            section = "trade"
            continue
        if "行情地址" in stripped:
            section = "md"
            continue

        account_line = re.search(r"账户\s*[:：]?\s*(\S+)\s*密码\s*[:：]?\s*(\S+)", stripped)
        if account_line:
            cfg["userid"] = account_line.group(1)
            cfg["password"] = account_line.group(2)
            continue

        if section == "trade" and not cfg["trade_front"]:
            found = re.search(r"(\d+\.\d+\.\d+\.\d+)\s*[:：]\s*(\d+)", stripped)
            if found:
                cfg["trade_front"] = f"tcp://{found.group(1)}:{found.group(2)}"
                continue

        match = re.match(r"([^:：]+)[:：]\s*(.*)$", stripped)
        if match and not re.match(r"\d+\.\d+\.\d+\.\d+", match.group(1).strip()):
            key = match.group(1).strip().lower().replace(" ", "")
            value = match.group(2).strip()
            if key in ("appid",):
                cfg["appid"] = value
            elif key in ("authcode", "auth", "授权码"):
                cfg["auth_code"] = value
            elif key in ("brokerid", "broker"):
                cfg["broker_id"] = value
            elif key in ("userid", "user", "investorid", "account", "账号", "资金账号"):
                cfg["userid"] = value
            elif key in ("password", "pwd", "密码", "交易密码"):
                cfg["password"] = value
            continue

    return cfg


class BalanceSpi(tdapi.CThostFtdcTraderSpi):
    def __init__(self, api, cfg, done):
        super().__init__()
        self.api = api
        self.cfg = cfg
        self.done = done
        self.request_id = 0
        self.result = None
        self.error = None

    def next_id(self):
        self.request_id += 1
        return self.request_id

    def finish(self, error=None):
        self.error = error
        self.done.set()

    def OnFrontConnected(self):
        print("trade front connected")
        if not self.cfg["userid"] or not self.cfg["password"]:
            self.finish("missing userid or password")
            return
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.AppID = self.cfg["appid"]
        req.AuthCode = self.cfg["auth_code"]
        ret = self.api.ReqAuthenticate(req, self.next_id())
        print(f"ReqAuthenticate sent, ret={ret}")

    def OnFrontDisconnected(self, reason):
        print(f"trade front disconnected, reason={reason}")
        self.finish(f"disconnected {reason}")

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"authenticate failed: {error_id} {message}")
            self.finish(f"authenticate failed: {error_id} {message}")
            return
        print("authenticate succeeded")
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = self.cfg["broker_id"]
        req.UserID = self.cfg["userid"]
        req.Password = self.cfg["password"]
        ret = self.api.ReqUserLogin(req, self.next_id())
        print(f"ReqUserLogin sent, ret={ret}")

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"login failed: {error_id} {message}")
            self.finish(f"login failed: {error_id} {message}")
            return
        print(
            f"login succeeded, trading_day={field.TradingDay}, "
            f"front_id={field.FrontID}, session_id={field.SessionID}"
        )
        threading.Thread(target=self.confirm_settlement, daemon=True).start()

    def confirm_settlement(self):
        time.sleep(1.0)
        req = tdapi.CThostFtdcSettlementInfoConfirmField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        ret = self.api.ReqSettlementInfoConfirm(req, self.next_id())
        print(f"ReqSettlementInfoConfirm sent, ret={ret}")

    def OnRspSettlementInfoConfirm(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"settlement confirm: {error_id} {message}")
        else:
            print("settlement confirmed")
        self.query_account()

    def query_account(self):
        req = tdapi.CThostFtdcQryTradingAccountField()
        req.BrokerID = self.cfg["broker_id"]
        req.InvestorID = self.cfg["userid"]
        req.CurrencyID = "CNY"
        ret = self.api.ReqQryTradingAccount(req, self.next_id())
        print(f"ReqQryTradingAccount sent, ret={ret}")
        if ret != 0:
            self.finish(f"query request rejected, ret={ret}")

    def OnRspQryTradingAccount(self, account, info, request_id, is_last):
        error_id, message = rsp_message(info)
        if error_id != 0:
            print(f"account query failed: {error_id} {message}")
            self.finish(f"account query failed: {error_id} {message}")
            return
        if account is not None:
            self.result = {
                "account_id": decode_text(account.AccountID),
                "currency": decode_text(account.CurrencyID),
                "pre_balance": account.PreBalance,
                "balance": account.Balance,
                "available": account.Available,
                "withdraw_quota": account.WithdrawQuota,
                "curr_margin": account.CurrMargin,
                "frozen_margin": account.FrozenMargin,
                "commission": account.Commission,
                "close_profit": account.CloseProfit,
                "position_profit": account.PositionProfit,
                "deposit": account.Deposit,
                "withdraw": account.Withdraw,
            }
            print("--- account ---")
            for key, value in self.result.items():
                if isinstance(value, float):
                    print(f"{key}: {value:.2f}")
                else:
                    print(f"{key}: {value}")
        if is_last:
            self.finish()

    def OnRspError(self, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print(f"OnRspError: {error_id} {message}")
        self.finish(f"api error: {error_id} {message}")


def main():
    cfg = load_config(CONFIG_PATH)
    missing = [key for key in ("appid", "auth_code", "broker_id", "trade_front") if not cfg[key]]
    if missing:
        print("config is missing: " + ", ".join(missing))
        return 1

    print(f"broker: {cfg['broker_id']}")
    print(f"trade front: {cfg['trade_front']}")
    print(f"appid: {cfg['appid']}")
    print(f"userid: {cfg['userid'] or '(not set)'}")
    print(f"api: {tdapi.CThostFtdcTraderApi.GetApiVersion()}")

    os.makedirs(FLOW_DIR, exist_ok=True)
    done = threading.Event()
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(FLOW_DIR + os.sep)
    spi = BalanceSpi(api, cfg, done)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.SubscribePublicTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()

    timeout = 30 if cfg["userid"] and cfg["password"] else 15
    if not done.wait(timeout):
        print("timed out waiting for the trade front")
        os._exit(1)

    if spi.result:
        os._exit(0)
    if spi.error == "missing userid or password":
        print("front handshake succeeded; add userid and password to congfig.txt to query balance")
        os._exit(2)
    print(spi.error or "finished without an account result")
    os._exit(1)


if __name__ == "__main__":
    sys.exit(main())
