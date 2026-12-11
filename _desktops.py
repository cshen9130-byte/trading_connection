# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes

import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.DuplicateTokenEx.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wintypes.HANDLE)
]
advapi32.DuplicateTokenEx.restype = wintypes.BOOL
advapi32.ImpersonateLoggedOnUser.argtypes = [wintypes.HANDLE]
advapi32.ImpersonateLoggedOnUser.restype = wintypes.BOOL
advapi32.RevertToSelf.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.OpenWindowStationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
user32.OpenWindowStationW.restype = wintypes.HANDLE
user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.OpenDesktopW.restype = wintypes.HANDLE
user32.CloseWindowStation.argtypes = [wintypes.HANDLE]
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.SetProcessWindowStation.argtypes = [wintypes.HANDLE]
user32.SetProcessWindowStation.restype = wintypes.BOOL

WINSTA_ENUMDESKTOPS = 0x0001
WINSTA_READATTRIBUTES = 0x0002
WINSTA_ENUMERATE = 0x0100
WINSTA_ACCESS = 0x0103
DESKTOP_ACCESS = 0x0041
pid = lp.find_pid()
print("pid", pid, flush=True)
proc = kernel32.OpenProcess(0x0400, False, pid)
print("process", bool(proc), ctypes.get_last_error() if not proc else 0, flush=True)
token = wintypes.HANDLE()
dup = wintypes.HANDLE()
if proc and not advapi32.OpenProcessToken(proc, 0x000E, ctypes.byref(token)):
    print("OpenProcessToken", ctypes.get_last_error(), flush=True)
elif proc and not advapi32.DuplicateTokenEx(token, 0x02000000, None, 2, 2, ctypes.byref(dup)):
    print("DuplicateTokenEx", ctypes.get_last_error(), flush=True)
elif proc and not advapi32.ImpersonateLoggedOnUser(dup):
    print("Impersonate", ctypes.get_last_error(), flush=True)
elif proc:
    print("impersonating client token", flush=True)
window_enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
here = {"n": 0, "pid": 0}

def on_here(hwnd, _lp):
    here["n"] += 1
    got = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(got))
    if got.value == pid:
        here["pid"] += 1
    return True

user32.EnumWindows(window_enum(on_here), 0)
print("current desktop windows", here["n"], "client", here["pid"], flush=True)

stations = []
station_enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.LPWSTR, wintypes.LPARAM)
desktop_enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.LPWSTR, wintypes.LPARAM)
window_enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

def on_station(name, _lp):
    stations.append(name)
    return True

if not user32.EnumWindowStationsW(station_enum(on_station), 0):
    print("EnumWindowStations failed", ctypes.get_last_error(), flush=True)
print("stations", stations, flush=True)

for station in stations:
    hs = user32.OpenWindowStationW(station, False, WINSTA_ACCESS)
    print("open station", station, bool(hs), ctypes.get_last_error() if not hs else 0, flush=True)
    if not hs:
        continue
    names = []

    def on_desk(name, _lp, names=names):
        names.append(name)
        return True

    ok = user32.EnumDesktopsW(hs, desktop_enum(on_desk), 0)
    print(" desktops", names, "enum", bool(ok), ctypes.get_last_error() if not ok else 0, flush=True)
    if not user32.SetProcessWindowStation(hs):
        print(" set station failed", ctypes.get_last_error(), flush=True)
    for name in names:
        hd = user32.OpenDesktopW(name, 0, False, DESKTOP_ACCESS)
        print("  open desktop", name, bool(hd), ctypes.get_last_error() if not hd else 0, flush=True)
        if not hd:
            continue
        count = {"n": 0, "pid": 0}

        def on_win(hwnd, _lp, count=count):
            count["n"] += 1
            got = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(got))
            if got.value == pid:
                count["pid"] += 1
            return True

        user32.EnumDesktopWindows(hd, window_enum(on_win), 0)
        print("  windows", count["n"], "client", count["pid"], flush=True)
        user32.CloseDesktop(hd)
    user32.CloseWindowStation(hs)
advapi32.RevertToSelf()
if dup:
    kernel32.CloseHandle(dup)
if token:
    kernel32.CloseHandle(token)
if proc:
    kernel32.CloseHandle(proc)
