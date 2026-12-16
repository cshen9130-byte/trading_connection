# -*- coding: utf-8 -*-
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(r"D:\coding\mom_trading_server\intraday_signal_strategy")
DATA = ROOT / "data"
OUT = ROOT / "output"
PRODUCTS = [
    ("CU", "铜 CU2701"),
    ("AL", "铝 AL2701"),
    ("ZN", "锌 ZN2701"),
    ("PB", "铅 PB2701"),
    ("NI", "镍 NI2701"),
    ("SN", "锡 SN2701"),
]
COLORS = {
    "CU": "#c47b2b",
    "AL": "#7a7a7a",
    "ZN": "#1f4e79",
    "PB": "#6b4c9a",
    "NI": "#2a9d8f",
    "SN": "#b8860b",
}
LONG, SHORT = "PB", "CU"

def load(product):
    df = pd.read_csv(DATA / f"{product}2701_5m.csv", parse_dates=["datetime"])
    night = df[(df.datetime >= "2026-12-09 21:00") & (df.datetime <= "2026-12-10 01:00")]
    day = df[(df.datetime >= "2026-12-10 09:00") & (df.datetime <= "2026-12-10 15:00")]
    return pd.concat([night, day], ignore_index=True)

frames = {p: load(p) for p, _ in PRODUCTS}
base_times = frames["CU"]["datetime"].tolist()
for p, _ in PRODUCTS:
    if frames[p]["datetime"].tolist() != base_times:
        print("TIME MISMATCH", p)
n_bars = len(base_times)
night_n = sum(t < pd.Timestamp("2026-12-10 09:00") for t in base_times)
n = n_bars + 1
print("bars", n_bars, "night", night_n, "first", base_times[0], "last", base_times[-1])

fig, ax = plt.subplots(figsize=(15, 7.2))
fig.patch.set_facecolor("white")
for p, label in PRODUCTS:
    df = frames[p]
    night_open = float(df.iloc[0].open)
    pct = [0.0] + list((df["close"] / night_open - 1) * 100)
    lw = 2.6 if p in (LONG, SHORT) else 1.3
    ls = "--" if p == SHORT else "-"
    tag = label + ("  多头" if p == LONG else "  空头" if p == SHORT else "")
    ax.plot(range(len(pct)), pct, color=COLORS[p], linewidth=lw, linestyle=ls, label=tag)
    print(p, "night_open", night_open, "end", round(pct[-1], 3), "night_close", round(pct[night_n], 3))

ax.scatter([0], [0], s=28, color="#333333", zorder=5)
ax.axhline(0, color="#999999", linewidth=0.8)
ax.axvline(night_n + 0.5, color="#666666", linestyle="--", linewidth=0.8)
ax.axvspan(night_n + 0.5, n - 0.5, color="#f4f1ea", zorder=0)
ax.grid(True, axis="y", color="#e6e6e6", linewidth=0.6)
ax.set_xlim(-0.6, n - 0.4)

lookup = {t.strftime("%Y-%m-%d %H:%M"): i + 1 for i, t in enumerate(base_times)}
wanted = [
    ("2026-12-09 22:00", "22:00"),
    ("2026-12-09 23:00", "23:00"),
    ("2026-12-10 00:05", "12-10 00:05"),
    ("2026-12-10 09:05", "09:05"),
    ("2026-12-10 10:00", "10:00"),
    ("2026-12-10 11:00", "11:00"),
    ("2026-12-10 13:35", "13:35"),
    ("2026-12-10 14:00", "14:00"),
    ("2026-12-10 15:00", "15:00"),
]
ticks = [0]
labels = ["21:00"]
for w, lab in wanted:
    if w in lookup:
        ticks.append(lookup[w])
        labels.append(lab)
    else:
        print("missing tick", w)
ax.set_xticks(ticks)
ax.set_xticklabels(labels, fontsize=8)
ax.set_ylabel("相对夜盘开盘价的涨跌幅（%）")
ax.set_title(
    "六个品种从同一起点出发：信号 2026-12-11 多 PB2701 / 空 CU2701 之前\n"
    "从 12-09 21:00 夜盘开盘计，六个品种都从 0 开始，到 12-10 15:00 收盘",
    loc="left",
    fontsize=13,
)
ax.legend(loc="upper right", frameon=False, ncol=3, fontsize=9)
ax.text(0.22, 0.03, "12-09 夜盘", transform=ax.transAxes, ha="center", va="bottom", fontsize=9, color="#555555")
ax.text(0.76, 0.03, "12-10 日盘", transform=ax.transAxes, ha="center", va="bottom", fontsize=9, color="#555555")
fig.tight_layout()
path = OUT / "compare_5m_same_start_before_20261211_signal.png"
fig.savefig(path, dpi=140)
print("wrote", path)
