path = r"d:\coding\mom_trading_server\_write_review.py"
data = open(path, "rb").read()
text = data.decode("gbk")
text = text.replace("# -*- coding: utf-8 -*-", "# -*- coding: utf-8 -*-", 1)
open(path, "w", encoding="utf-8", newline="\n").write(text)
print("chars", len(text))

