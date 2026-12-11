# -*- coding: utf-8 -*-
import ctypes
import subprocess
from ctypes import wintypes

try:
    print(subprocess.check_output("query session", shell=True, stderr=subprocess.STDOUT).decode("gbk", "replace"))
except subprocess.CalledProcessError as exc:
    print("query session failed", exc.returncode)
    print(exc.output.decode("gbk", "replace"))
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
kernel32.ProcessIdToSessionId.restype = wintypes.BOOL
kernel32.GetCurrentProcessId.restype = wintypes.DWORD
snap = subprocess.check_output('tasklist /FI "IMAGENAME eq RohonServerRiskControl.exe" /FO CSV /NH', shell=True)
print(snap.decode("gbk", "replace"))
for line in snap.decode("gbk", "replace").splitlines():
    if "Rohon" not in line:
        continue
    pid = int(line.split(",")[1].strip('"'))
    session = wintypes.DWORD()
    kernel32.ProcessIdToSessionId(pid, ctypes.byref(session))
    print("client", pid, "session", session.value)
mine = wintypes.DWORD()
kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(mine))
print("python", kernel32.GetCurrentProcessId(), "session", mine.value)
