# -*- coding: utf-8 -*-
import ctypes
from ctypes import wintypes
import sys
sys.path.insert(0, r"C:\mom_trading\ronghang_reader")
import live_positions as lp

ntdll = ctypes.WinDLL("ntdll")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
ntdll.NtQueryInformationProcess.argtypes = [
    wintypes.HANDLE, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)
]
ntdll.NtQueryInformationProcess.restype = ctypes.c_long

pid = lp.find_pid()
handle = kernel32.OpenProcess(0x0410, False, pid)
wow = ctypes.c_void_p()
retlen = ctypes.c_ulong()
status = ntdll.NtQueryInformationProcess(handle, 26, ctypes.byref(wow), ctypes.sizeof(wow), ctypes.byref(retlen))
print("status", hex(status & 0xFFFFFFFF), "wow_peb", None if not wow.value else hex(wow.value), flush=True)
peb = wow.value or 0
params_raw = lp.read(handle, peb + 0x10, 4)
params = int.from_bytes(params_raw, "little")
print("params", hex(params), flush=True)
blob = lp.read(handle, params, 0xA0)

def ustr(off):
    if off + 8 > len(blob):
        return ""
    length, _maxlen, buf = int.from_bytes(blob[off:off+2], "little"), int.from_bytes(blob[off+2:off+4], "little"), int.from_bytes(blob[off+4:off+8], "little")
    if not buf or length <= 0 or length > 512:
        return "off %s len %s buf %s" % (hex(off), length, hex(buf))
    raw = lp.read(handle, buf, length)
    return raw.decode("utf-16le", "replace")

for off in (0x24, 0x30, 0x38, 0x40, 0x70, 0x78, 0x80, 0x88):
    print(hex(off), ustr(off), flush=True)
kernel32.CloseHandle(handle)
