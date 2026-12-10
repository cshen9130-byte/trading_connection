# -*- coding: utf-8 -*-
"""Poll one account's orders and fills from the risk client without a full walk.

The slow scan regex-matches every clock in the process. This remembers the
heaps that already hold the account's records and rereads those, plus any
heap that has been newly committed or resized.
"""
import sys
import time

sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

ACCOUNT = "rx000"
NEEDLE = ACCOUNT.encode("ascii")


def region_map(handle):
    return {base: size for base, size in lp.regions(handle)}


def parse_hits(data, base):
    trades = {}
    orders = {}
    start = 0
    while True:
        at = data.find(NEEDLE, start)
        if at < 0:
            break
        start = at + 1
        trade_at = at + 202
        if trade_at + 9 <= len(data):
            trade = lp.parse_trade(data, trade_at)
            if trade is not None and trade["account"] == ACCOUNT:
                trade["_addr"] = base + trade_at
                ident = (trade["instrument"], trade["trade_id"], trade["when"])
                prev = trades.get(ident)
                if prev is None or trade["_addr"] > prev["_addr"]:
                    trades[ident] = trade
        order_at = at + 326
        if order_at + 36 <= len(data):
            order = lp.parse_order(data, order_at)
            if order is not None and order["account"] == ACCOUNT and order.get("listed"):
                order["_addr"] = base + order_at
                ident = (order["instrument"], order["order_id"], order["when"], order["price"])
                prev = orders.get(ident)
                if prev is None or order["_addr"] > prev["_addr"]:
                    orders[ident] = order
    return trades, orders


def read_regions(handle, chosen):
    trades = {}
    orders = {}
    touched = []
    for base, size in chosen:
        data = lp.read(handle, base, size)
        if len(data) < 220:
            continue
        touched.append((base, len(data)))
        found_trades, found_orders = parse_hits(data, base)
        trades.update(found_trades)
        orders.update(found_orders)
    return trades, orders, touched


def main():
    pid = lp.find_pid()
    handle = lp.kernel32.OpenProcess(0x0410, False, pid)
    if not handle:
        raise SystemExit("OpenProcess failed %s" % lp.ctypes.get_last_error())
    try:
        started = time.perf_counter()
        current = region_map(handle)
        trades, orders, touched = read_regions(handle, current.items())
        locate = time.perf_counter() - started
        hot = set()
        for row in list(trades.values()) + list(orders.values()):
            addr = row["_addr"]
            for base, size in current.items():
                if base <= addr < base + size:
                    hot.add(base)
                    break
        hot_bytes = sum(current[base] for base in hot)
        print(
            "pid %s locate %.0fms trades %d orders %d hot_regions %d hot_bytes %d"
            % (pid, locate * 1000, len(trades), len(orders), len(hot), hot_bytes),
            flush=True,
        )
        samples = []
        known = dict(current)
        for _ in range(100):
            tick = time.perf_counter()
            current = region_map(handle)
            chosen = [
                (base, size)
                for base, size in current.items()
                if base in hot or known.get(base) != size
            ]
            found_trades, found_orders, _touched = read_regions(handle, chosen)
            for row in list(found_trades.values()) + list(found_orders.values()):
                addr = row["_addr"]
                for base, size in current.items():
                    if base <= addr < base + size:
                        hot.add(base)
                        break
            known = current
            samples.append((time.perf_counter() - tick) * 1000)
            trades = found_trades
        samples.sort()
        print(
            "poll n=100 min %.2fms median %.2fms p90 %.2fms max %.2fms hot_bytes %d"
            % (
                samples[0],
                samples[len(samples) // 2],
                samples[int(len(samples) * 0.9)],
                samples[-1],
                sum(known[base] for base in hot if base in known),
            ),
            flush=True,
        )
        rows = sorted(trades.values(), key=lambda row: (row["when"], row["trade_id"]))
        print("RX000_TRADES", len(rows), flush=True)
        for row in rows:
            print(
                "%s %s %s %s vol=%s price=%.10g" % (
                    row["when"], row["instrument"], row["side"], row["offset"], row["volume"], row["price"]
                ),
                flush=True,
            )
    finally:
        lp.kernel32.CloseHandle(handle)


if __name__ == "__main__":
    main()
