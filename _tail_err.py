# -*- coding: utf-8 -*-
path = r"C:\mom_trading\follow_rx000.log"
text = open(path, encoding="utf-8", errors="replace").read()
index = text.rfind("Traceback")
print(text[index:index + 3000] if index >= 0 else "none")
