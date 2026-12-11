# -*- coding: utf-8 -*-
"""Run a window listing inside the risk client's logon token."""
import ctypes
import subprocess
import time
from ctypes import wintypes
import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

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

class STARTUPINFO(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]

class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
    ]

advapi32.CreateProcessWithTokenW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPWSTR,
    wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFO),
    ctypes.POINTER(PROCESS_INFORMATION),
]
advapi32.CreateProcessWithTokenW.restype = wintypes.BOOL

pid = lp.find_pid()
print(subprocess.check_output(
    "wmic process where processid=%s get ParentProcessId,Name /format:list" % pid, shell=True
).decode("gbk", "replace"))
parent = subprocess.check_output(
    "wmic process where processid=%s get ParentProcessId /value" % pid, shell=True
).decode("gbk", "replace")
for line in parent.splitlines():
    if "ParentProcessId=" in line and line.strip() != "ParentProcessId=":
        ppid = line.split("=", 1)[1].strip()
        if ppid:
            print("PARENT")
            print(subprocess.check_output(
                "wmic process where processid=%s get Name,CommandLine /format:list" % ppid, shell=True
            ).decode("gbk", "replace"))

proc = kernel32.OpenProcess(0x0400, False, pid)
token = wintypes.HANDLE()
primary = wintypes.HANDLE()
if not advapi32.OpenProcessToken(proc, 0x000E, ctypes.byref(token)):
    raise SystemExit("OpenProcessToken %s" % ctypes.get_last_error())
if not advapi32.DuplicateTokenEx(token, 0x02000000, None, 2, 1, ctypes.byref(primary)):
    raise SystemExit("DuplicateTokenEx %s" % ctypes.get_last_error())
out = r"C:\mom_trading\desk_token_out.txt"
command = 'cmd /c ""C:\\Program Files\\Python312\\python.exe" C:\\mom_trading\\_enum_wins.py > C:\\mom_trading\\desk_token_out.txt 2>&1"'
buf = ctypes.create_unicode_buffer(command)
si = STARTUPINFO()
si.cb = ctypes.sizeof(si)
pi = PROCESS_INFORMATION()
ok = advapi32.CreateProcessWithTokenW(primary, 1, None, buf, 0, None, r"C:\mom_trading", ctypes.byref(si), ctypes.byref(pi))
print("create", bool(ok), ctypes.get_last_error() if not ok else 0, flush=True)
if ok:
    kernel32.WaitForSingleObject(pi.hProcess, 20000)
    time.sleep(0.5)
    print(open(out, "r", encoding="utf-8", errors="replace").read())
    kernel32.CloseHandle(pi.hThread)
    kernel32.CloseHandle(pi.hProcess)
kernel32.CloseHandle(primary)
kernel32.CloseHandle(token)
kernel32.CloseHandle(proc)
