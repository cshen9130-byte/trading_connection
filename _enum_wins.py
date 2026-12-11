# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes
import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
user32.GetThreadDesktop.restype = wintypes.HANDLE
user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

def text(hwnd, cls=False):
    buf = ctypes.create_unicode_buffer(256)
    if cls:
        user32.GetClassNameW(hwnd, buf, 256)
    else:
        user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value

desk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
size = wintypes.DWORD()
user32.GetUserObjectInformationW(desk, 2, None, 0, ctypes.byref(size))
buf = ctypes.create_unicode_buffer(64)
user32.GetUserObjectInformationW(desk, 2, buf, ctypes.sizeof(buf), ctypes.byref(size))
print("desktop", buf.value, flush=True)
pid = lp.find_pid()
print("target", pid, flush=True)
enum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
found = []

def walk(hwnd, _lp):
    got = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(got))
    if got.value == pid:
        found.append(hwnd)
        user32.EnumChildWindows(hwnd, enum(walk), 0)
    return True

user32.EnumWindows(enum(walk), 0)
print("matched", len(found), flush=True)
for hwnd in found[:80]:
    print(hex(hwnd), text(hwnd, True), text(hwnd), flush=True)
