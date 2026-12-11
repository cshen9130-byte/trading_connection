# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes
import subprocess
import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
user32.GetGuiResources.argtypes = [wintypes.HANDLE, wintypes.DWORD]
user32.GetGuiResources.restype = wintypes.DWORD
pid = lp.find_pid()
proc = kernel32.OpenProcess(0x0400, False, pid)
print("pid", pid, "gdi", user32.GetGuiResources(proc, 0), "user", user32.GetGuiResources(proc, 1), flush=True)
kernel32.CloseHandle(proc)
print(subprocess.check_output(
    "wmic process where processid=%s get ParentProcessId,CommandLine /format:list" % pid,
    shell=True,
).decode("gbk", "replace"), flush=True)
