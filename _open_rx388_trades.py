# -*- coding: utf-8 -*-
"""Open the trade blotter for rx388 on the server risk client, then read it from memory."""
import ctypes
import json
import struct
import time
from ctypes import wintypes

import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

ACCOUNT = "rx388"
BM_CLICK = 0x00F5
kernel32 = lp.kernel32


def user32():
    lib = ctypes.WinDLL("user32", use_last_error=True)
    lib.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    lib.SendMessageW.restype = ctypes.c_ssize_t
    lib.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    lib.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    lib.GetParent.argtypes = [wintypes.HWND]
    lib.GetParent.restype = wintypes.HWND
    lib.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    return lib


def window_text(lib, hwnd, class_name=False):
    buf = ctypes.create_unicode_buffer(256)
    if class_name:
        lib.GetClassNameW(hwnd, buf, 256)
    else:
        lib.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def client_hwnds(lib):
    pid = lp.find_pid()
    found = []
    enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def collect(hwnd, _lparam):
        got = wintypes.DWORD()
        lib.GetWindowThreadProcessId(hwnd, ctypes.byref(got))
        if got.value == pid:
            found.append(hwnd)
            lib.EnumChildWindows(hwnd, enum(collect), 0)
        return True

    lib.EnumWindows(enum(collect), 0)
    return found


def refresh_button(lib, sibling):
    hwnds = client_hwnds(lib)
    texts = {hwnd: window_text(lib, hwnd) for hwnd in hwnds}
    classes = {hwnd: window_text(lib, hwnd, True) for hwnd in hwnds}
    print("windows", len(hwnds), flush=True)
    keys = ("\u5237\u65b0", "\u59d4\u6258", "\u6210\u4ea4", "\u62a5\u5355", "\u660e\u7ec6")
    interesting = sorted({texts[hwnd] for hwnd in hwnds if texts[hwnd] and any(k in texts[hwnd] for k in keys)})
    print("labels", " | ".join(interesting[:40]), flush=True)
    by_parent = {}
    for hwnd in hwnds:
        by_parent.setdefault(lib.GetParent(hwnd) or 0, []).append(hwnd)
    for group in by_parent.values():
        labels = {texts.get(hwnd, "") for hwnd in group}
        if "\u5237\u65b0" not in labels or sibling not in labels:
            continue
        for hwnd in group:
            if classes.get(hwnd) == "Button" and texts.get(hwnd) == "\u5237\u65b0":
                return hwnd
    return None


def cstring(handle, ptr):
    header = lp.read(handle, ptr - 12, 12 + 32)
    if len(header) < 16:
        return None
    refs, length, alloc = struct.unpack_from("<iii", header)
    if not (1 <= refs <= 8 and 0 <= length <= 16 and length <= alloc <= 256):
        return None
    try:
        text = header[12 : 12 + length].decode("ascii")
    except UnicodeDecodeError:
        return None
    if text and not text.isalnum():
        return None
    return length, alloc, text


def account_string(handle, button):
    needle = int(button).to_bytes(4, "little")
    for base, size in lp.regions(handle):
        data = lp.read(handle, base, size)
        if len(data) < 0x40:
            continue
        start = 0
        while True:
            at = data.find(needle, start)
            if at < 0:
                break
            start = at + 4
            if at < 0x38 or at % 4:
                continue
            vtable = struct.unpack_from("<I", data, at - 0x20)[0]
            if not (0x401000 <= vtable <= 0x7B0000):
                continue
            ptr = struct.unpack_from("<I", data, at - 0x38)[0]
            if cstring(handle, ptr) is None:
                continue
            return ptr
    return None


def write_mem(handle, addr, data):
    kernel32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]
    kernel32.WriteProcessMemory.restype = wintypes.BOOL
    wrote = ctypes.c_size_t()
    ok = kernel32.WriteProcessMemory(handle, ctypes.c_void_p(addr), data, len(data), ctypes.byref(wrote))
    if not ok or wrote.value != len(data):
        raise OSError("write %s failed %s" % (hex(addr), ctypes.get_last_error()))


def set_account(handle, ptr, alloc, account):
    raw = account.encode("ascii")
    if len(raw) >= alloc:
        raise ValueError(account)
    write_mem(handle, ptr - 8, struct.pack("<i", len(raw)))
    write_mem(handle, ptr, raw + b"\x00")


def log_paths():
    folder = lp.find_client()
    day = time.strftime("%Y-%m-%d")
    year, month, _day = day.split("-")
    directory = folder / "log_files" / ("logfiles-%s" % year) / month / day
    return list(directory.glob("Rohonlog_*.log"))


def log_sizes():
    sizes = {}
    for path in log_paths():
        try:
            sizes[str(path)] = path.stat().st_size
        except OSError:
            continue
    return sizes


def log_new(sizes):
    chunks = []
    for path in log_paths():
        key = str(path)
        try:
            size = path.stat().st_size
        except OSError:
            continue
        offset = sizes.get(key, size)
        if size < offset:
            offset = 0
        if size == offset:
            sizes[key] = size
            continue
        with path.open("rb") as handle:
            handle.seek(offset)
            chunks.append(handle.read().decode("gbk", "replace"))
        sizes[key] = size
    return "".join(chunks)


def read_trades(handle):
    trades = {}
    blobs = []
    for base, size in lp.regions(handle):
        data = lp.read(handle, base, size)
        if data:
            blobs.append((base, data))
    needle = b"3900000002"
    print("trade_id_hits", sum(data.count(needle) for _base, data in blobs), flush=True)
    for base, data in blobs:
        if len(data) < 220:
            continue
        for match in lp._TRADE_TIME.finditer(data):
            trade = lp.parse_trade(data, match.start(1))
            if trade is None or trade["account"].lower() != ACCOUNT:
                continue
            trade["_addr"] = base + match.start(1)
            ident = (trade["trade_id"], trade["order_id"], trade["when"], trade["volume"], trade["price"])
            prev = trades.get(ident)
            if prev is None or trade["_addr"] > prev["_addr"]:
                trades[ident] = trade
    rows = sorted(trades.values(), key=lambda row: (row["when"], row["trade_id"]), reverse=True)
    keys = ("instrument", "side", "offset", "price", "volume", "hedge", "trade_id", "order_id", "when")
    return [{key: row.get(key) for key in keys} for row in rows]


def main():
    lib = user32()
    button = refresh_button(lib, "\u540c\u59d4\u6258\u5408\u8ba1")
    print("button", button, flush=True)
    if not button:
        raise SystemExit("trade refresh button not found")
    pid = lp.find_pid()
    handle = kernel32.OpenProcess(0x0410 | 0x0020 | 0x0008, False, pid)
    print("pid", pid, "handle", handle, "err", ctypes.get_last_error(), flush=True)
    if not handle:
        raise SystemExit("OpenProcess failed")
    try:
        ptr = account_string(handle, button)
        print("account_ptr", None if ptr is None else hex(ptr), flush=True)
        if ptr is None:
            raise SystemExit("account field not found")
        current = cstring(handle, ptr)
        print("current", current, flush=True)
        if current is None:
            raise SystemExit("account string unreadable")
        _length, alloc, original = current
        saved = lp.read(handle, ptr - 12, 12 + alloc)
        sizes = log_sizes()
        set_account(handle, ptr, alloc, ACCOUNT)
        lib.SendMessageW(button, BM_CLICK, 0, 0)
        print("clicked", ACCOUNT, flush=True)
        deadline = time.perf_counter() + 15
        seen = ""
        ok = False
        while time.perf_counter() < deadline:
            seen += log_new(sizes)
            if ("[%s]" % ACCOUNT) in seen and ("OnRspQryTrade finish" in seen or "\u67e5\u8be2\u6210\u4ea4\u5355\u7ed3\u675f" in seen):
                ok = True
                break
            time.sleep(0.05)
        print("query_ok", ok, "log_chars", len(seen), flush=True)
        rows = read_trades(handle)
        print("RX388_TRADES", json.dumps(rows, ensure_ascii=False), flush=True)
        if saved:
            write_mem(handle, ptr - 12, saved)
            if original and original != ACCOUNT:
                sizes = log_sizes()
                lib.SendMessageW(button, BM_CLICK, 0, 0)
                deadline = time.perf_counter() + 8
                seen = ""
                while time.perf_counter() < deadline:
                    seen += log_new(sizes)
                    if ("[%s]" % original) in seen and ("OnRspQryTrade finish" in seen or "\u67e5\u8be2\u6210\u4ea4\u5355\u7ed3\u675f" in seen):
                        break
                    time.sleep(0.05)
                print("restored", original, flush=True)
    finally:
        kernel32.CloseHandle(handle)


if __name__ == "__main__":
    main()
