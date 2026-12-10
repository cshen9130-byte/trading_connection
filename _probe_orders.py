# -*- coding: utf-8 -*-
import sys
import time

sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

pid = lp.find_pid()
handle = lp.kernel32.OpenProcess(0x0410, False, pid)
needle = b"rx000"
orders = {}
trades = 0
t0 = time.perf_counter()
for base, size in lp.regions(handle):
    data = lp.read(handle, base, size)
    if needle not in data or len(data) < 360:
        continue
    start = 0
    while True:
        at = data.find(needle, start)
        if at < 0:
            break
        start = at + 1
        if at + 211 <= len(data):
            trade = lp.parse_trade(data, at + 202)
            if trade is not None and trade["account"] == "rx000":
                trades += 1
        if at + 362 <= len(data):
            order = lp.parse_order(data, at + 326)
            if order is not None and order["account"] == "rx000":
                key = (order["order_id"], order["instrument"], order["when"], order["price"], order["status"])
                orders[key] = order
print("elapsed %.2fs trades %d orders %d" % (time.perf_counter() - t0, trades, len(orders)), flush=True)
for order in list(orders.values())[:20]:
    print(
        "%s %s %s %s vol=%s remain=%s price=%s status=%s id=%s"
        % (
            order["when"],
            order["instrument"],
            order["side"],
            order["offset"],
            order["original"],
            order["remain"],
            order["price"],
            order["status"],
            order["order_id"],
        ),
        flush=True,
    )
lp.kernel32.CloseHandle(handle)
