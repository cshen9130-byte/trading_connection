# ASCII: print only host:port pairs from account configs.
import re

for name in ("rx000", "rc20"):
    path = r"C:\mom_trading\congfig_%s.txt" % name
    raw = open(path, "rb").read()
    text = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        text = raw.decode("utf-8", "replace")
    found = re.findall(r"(\d+\.\d+\.\d+\.\d+)\D+(\d{2,5})", text)
    print(name, "fronts", len(found), found[:4])
