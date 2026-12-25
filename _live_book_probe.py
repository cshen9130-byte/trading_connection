import os
import sys
import time

sys.path.insert(0, r"C:\mom_trading\live_book")
os.environ["MOM_RONGHANG_CLIENT"] = r"C:\mom_trading\ronghang"
import live_positions as lp

pid = lp.find_pid()
handle = lp.kernel32.OpenProcess(0x0410, False, pid)
if not handle:
    raise SystemExit("open failed")
started = time.perf_counter()
accounts, positions, fills, trades, orders, local_orders = lp.snapshot(handle, with_details=False)
print(
    "fast",
    round(time.perf_counter() - started, 3),
    "accounts", len(accounts),
    "positions", len(positions),
    "fills", len(fills),
    "trades", len(trades),
    "orders", len(orders),
    "local", len(local_orders),
)
started = time.perf_counter()
accounts, positions, fills, trades, orders, local_orders = lp.snapshot(handle, with_details=True)
print(
    "full",
    round(time.perf_counter() - started, 3),
    "accounts", len(accounts),
    "positions", len(positions),
    "fills", len(fills),
    "trades", len(trades),
    "orders", len(orders),
    "local", len(local_orders),
)
lp.kernel32.CloseHandle(handle)
