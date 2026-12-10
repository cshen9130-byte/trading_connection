# -*- coding: utf-8 -*-
import os
import shutil

src = r"C:\mom_trading\rohon_dll\thosttraderapi_se.dll"
libs = r"C:\Program Files\Python312\Lib\site-packages\openctp_ctp.libs"
target = os.path.join(libs, "thosttraderapi_se-b22b32932474bab6e65edec467befd13.dll")
shutil.copy2(src, target)
print("trader", os.path.getsize(target))
for name in ("RohonBaseV64.dll", "WinDataCollect.dll", "msvcr100.dll", "msvcp100.dll", "mfc100.dll"):
    shutil.copy2(os.path.join(r"C:\mom_trading\rohon_dll", name), os.path.join(libs, name))
    print("copied", name)
