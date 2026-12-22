# ASCII: print login error text only. No secrets, no orders.
import os
import sys
import threading

sys.path.insert(0, r"C:\mom_trading")
from openctp_ctp import thosttraderapi as tdapi
from query_balance import load_config, rsp_message

ACCOUNT = sys.argv[1]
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
        print("front connected", ACCOUNT, flush=True)
        req = tdapi.CThostFtdcReqAuthenticateField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.AppID = cfg["appid"]
        req.AuthCode = cfg["auth_code"]
        self.api.ReqAuthenticate(req, 1)

    def OnFrontDisconnected(self, reason):
        print("front disconnected", ACCOUNT, reason, flush=True)
        done.set()

    def OnRspAuthenticate(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("auth", ACCOUNT, error_id, message.encode("unicode_escape").decode(), flush=True)
        if error_id != 0:
            done.set()
            return
        req = tdapi.CThostFtdcReqUserLoginField()
        req.BrokerID = cfg["broker_id"]
        req.UserID = cfg["userid"]
        req.Password = cfg["password"]
        self.api.ReqUserLogin(req, 2)

    def OnRspUserLogin(self, field, info, request_id, is_last):
        error_id, message = rsp_message(info)
        print("login", ACCOUNT, error_id, message.encode("unicode_escape").decode(), flush=True)
        done.set()


def main():
    if cfg.get("userid") != ACCOUNT:
        print("config mismatch", flush=True)
        os._exit(1)
    print("front", cfg.get("trade_front"), flush=True)
    flow = r"C:\mom_trading\flow_login_why_%s" % ACCOUNT
    os.makedirs(flow, exist_ok=True)
    api = tdapi.CThostFtdcTraderApi.CreateFtdcTraderApi(flow + os.sep)
    spi = Spi(api)
    api.RegisterSpi(spi)
    api.SubscribePrivateTopic(tdapi.THOST_TERT_QUICK)
    api.RegisterFront(cfg["trade_front"])
    api.Init()
    if not done.wait(15):
        print("login timeout", ACCOUNT, flush=True)
        os._exit(1)
    os._exit(0)


if __name__ == "__main__":
    main()
