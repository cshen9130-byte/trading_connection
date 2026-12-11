# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes
import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
user32.GetThreadDesktop.restype = wintypes.HANDLE
user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
user32.GetUserObjectInformationW.restype = wintypes.BOOL
kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenThread.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

TH32CS_SNAPTHREAD = 4
RIGHTS = (0x0040, 0x0800, 0x1FFFFF)

class THREADENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", ctypes.c_long),
        ("tpDeltaPri", ctypes.c_long), ("dwFlags", wintypes.DWORD),
    ]

def threads(pid):
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    entry = THREADENTRY32()
    entry.dwSize = ctypes.sizeof(entry)
    found = []
    ok = kernel32.Thread32First(snap, ctypes.byref(entry))
    while ok:
        if entry.th32OwnerProcessID == pid:
            found.append(entry.th32ThreadID)
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Thread32Next(snap, ctypes.byref(entry))
    kernel32.CloseHandle(snap)
    return found

def name_of(handle):
    size = wintypes.DWORD()
    user32.GetUserObjectInformationW(handle, 2, None, 0, ctypes.byref(size))
    buf = ctypes.create_unicode_buffer(max(size.value // 2, 4))
    ok = user32.GetUserObjectInformationW(handle, 2, buf, ctypes.sizeof(buf), ctypes.byref(size))
    return buf.value if ok else "err%s" % ctypes.get_last_error()

client = lp.find_pid()
for pid in (client, 7116):
    tids = threads(pid)
    print("pid", pid, "threads", len(tids), flush=True)
    if not tids:
        continue
    tid = tids[0]
    for right in RIGHTS:
        thread = kernel32.OpenThread(right, False, tid)
        print("  open", hex(right), bool(thread), 0 if thread else ctypes.get_last_error(), flush=True)
        if not thread:
            continue
        ctypes.set_last_error(0)
        desk = user32.GetThreadDesktop(tid)
        err = ctypes.get_last_error()
        print("  desk", desk, "err", err, "name", name_of(desk) if desk else "", flush=True)
        kernel32.CloseHandle(thread)
        if desk:
            break
