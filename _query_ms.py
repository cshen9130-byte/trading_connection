# -*- coding: utf-8 -*-
path = r"C:\mom_trading\follow_rx000.log"
vals = []
armed = False
with open(path, "r", encoding="utf-8", errors="replace") as handle:
    for line in handle:
        if " ARMED " in line:
            armed = True
            continue
        if not armed or "order query " not in line:
            continue
        part = line.split("order query ", 1)[1]
        ms = part.split("ms", 1)[0].strip()
        try:
            vals.append(float(ms))
        except ValueError:
            pass
vals.sort()
n = len(vals)
def pick(p):
    if not vals:
        return None
    i = min(n - 1, int(p * (n - 1)))
    return vals[i]
print("n", n)
if vals:
    print("min", vals[0])
    print("p50", pick(0.50))
    print("p90", pick(0.90))
    print("max", vals[-1])
    under50 = sum(1 for v in vals if v <= 50)
    under120 = sum(1 for v in vals if v <= 120)
    print("le50", under50)
    print("le120", under120)
