# -*- coding: utf-8 -*-
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.lines import Line2D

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
UP = "#d62728"
DOWN = "#1a9850"
LONG = "SN"
SHORT = "ZN"

def load(product):
    df = pd.read_csv(DATA / f"{product}2701_5m.csv", parse_dates=["datetime"])
    night = df[(df.datetime >= "2026-12-04 21:00") & (df.datetime <= "2026-12-05 01:00")]
    day = df[(df.datetime >= "2026-12-07 09:00") & (df.datetime <= "2026-12-07 15:00")]
    out = pd.concat([night, day], ignore_index=True)
    return out

def daily_close(product, day):
    d = pd.read_csv(DATA / f"{product}2701_daily.csv", parse_dates=["date"])
    row = d[d.date == day].iloc[0]
    return float(row["close"])

frames = {p: load(p) for p, _ in PRODUCTS}
# align on datetime
base_times = frames["CU"]["datetime"].tolist()
for p, _ in PRODUCTS:
    if frames[p]["datetime"].tolist() != base_times:
        print("TIME MISMATCH", p, len(frames[p]), len(base_times))

n = len(base_times)
# split index between night and day
night_n = sum(t < pd.Timestamp("2026-12-06") for t in base_times)
print("bars", n, "night", night_n, "day", n - night_n)
print("first", base_times[0], "night last", base_times[night_n - 1], "day first", base_times[night_n], "last", base_times[-1])

def draw_candles(ax, df):
    width = 0.62
    for i, row in enumerate(df.itertuples(index=False)):
        o, h, l, c = row.open, row.high, row.low, row.close
        color = UP if c >= o else DOWN
        ax.vlines(i, l, h, color=color, linewidth=0.7, zorder=2)
        bottom = min(o, c)
        height = abs(c - o)
        if height == 0:
            height = (h - l) * 0.02 if h > l else max(abs(c) * 1e-5, 0.5)
            bottom = c - height / 2
        ax.add_patch(Rectangle((i - width / 2, bottom), width, height, facecolor=color, edgecolor=color, linewidth=0.4, zorder=3))

def style_axis(ax, show_x):
    ax.axvline(night_n - 0.5, color="#666666", linestyle="--", linewidth=0.8, zorder=1)
    ax.axvspan(night_n - 0.5, n - 0.5, color="#f4f1ea", zorder=0)
    ax.grid(True, axis="y", color="#e6e6e6", linewidth=0.6)
    ax.set_xlim(-1, n)
    if show_x:
        ticks = []
        labels = []
        wanted = [
            "2026-12-04 21:05",
            "2026-12-04 22:00",
            "2026-12-04 23:00",
            "2026-12-05 00:05",
            "2026-12-05 01:00",
            "2026-12-07 09:05",
            "2026-12-07 10:00",
            "2026-12-07 11:00",
            "2026-12-07 13:35",
            "2026-12-07 14:00",
            "2026-12-07 15:00",
        ]
        lookup = {t.strftime("%Y-%m-%d %H:%M"): i for i, t in enumerate(base_times)}
        for w in wanted:
            if w in lookup:
                ticks.append(lookup[w])
                labels.append(("12-05 " + w[11:]) if w.startswith("2026-12-05") else w[11:])
        ax.set_xticks(ticks)
        ax.set_xticklabels(labels, fontsize=8)
    else:
        ax.set_xticks([])

fig, axes = plt.subplots(3, 2, figsize=(16, 12), sharex=True)
fig.patch.set_facecolor("white")
order = ["CU", "AL", "ZN", "PB", "NI", "SN"]
name = dict(PRODUCTS)

for ax, p in zip(axes.ravel(), order):
    df = frames[p]
    draw_candles(ax, df)
    fri = daily_close(p, "2026-12-04")
    mon = daily_close(p, "2026-12-07")
    day = df[df.datetime >= "2026-12-07 09:00"]
    day_ret = (float(day.iloc[-1].close) / float(day.iloc[0].open) - 1) * 100
    sess_ret = (mon / fri - 1) * 100
    role = ""
    if p == LONG:
        role = "  ·  本次多头"
        for spine in ax.spines.values():
            spine.set_color("#b8860b")
            spine.set_linewidth(2.2)
    elif p == SHORT:
        role = "  ·  本次空头"
        for spine in ax.spines.values():
            spine.set_color("#1f4e79")
            spine.set_linewidth(2.2)
    ax.set_title(
        f"{name[p]}{role}    周五夜盘至周一收盘 {sess_ret:+.2f}%    周一白天 {day_ret:+.2f}%",
        loc="left",
        fontsize=11,
        color="#222222",
    )
    ax.tick_params(axis="y", labelsize=8)
    style_axis(ax, show_x=ax in axes[-1])

# session labels
for ax in axes[0]:
    ax.text(0.02, 0.05, "12-04 夜盘", transform=ax.transAxes, ha="left", va="bottom", fontsize=8, color="#555555")
    ax.text(0.62, 0.05, "12-07 日盘", transform=ax.transAxes, ha="left", va="bottom", fontsize=8, color="#555555")

fig.suptitle(
    "信号前的 5 分钟 K 线：2026-12-08  多 3 手 SN2701 / 空 8 手 ZN2701\n"
    "窗口为上一交易日收盘前已知的走势：12-04 21:00 夜盘 至 12-07 15:00，不含 12-07 21:00 开仓之后",
    fontsize=14,
    y=0.995,
)
legend = [
    Line2D([0], [0], color=UP, linewidth=6, label="收盘不低于开盘"),
    Line2D([0], [0], color=DOWN, linewidth=6, label="收盘低于开盘"),
]
fig.legend(handles=legend, loc="lower center", ncol=2, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0.03, 1, 0.94))
candle_path = OUT / "candles_5m_before_20261208_signal.png"
fig.savefig(candle_path, dpi=140)
print("wrote", candle_path)

# normalized comparison
fig2, ax = plt.subplots(figsize=(15, 7.2))
fig2.patch.set_facecolor("white")
colors = {
    "CU": "#c47b2b",
    "AL": "#7a7a7a",
    "ZN": "#1f4e79",
    "PB": "#6b4c9a",
    "NI": "#2a9d8f",
    "SN": "#b8860b",
}
for p, label in PRODUCTS:
    df = frames[p]
    fri = daily_close(p, "2026-12-04")
    pct = (df["close"] / fri - 1) * 100
    lw = 2.6 if p in (LONG, SHORT) else 1.3
    ls = "-" if p != SHORT else "--"
    tag = label
    if p == LONG:
        tag += "  多头"
    elif p == SHORT:
        tag += "  空头"
    ax.plot(range(len(pct)), pct, color=colors[p], linewidth=lw, linestyle=ls, label=tag)

ax.axhline(0, color="#999999", linewidth=0.8)
ax.axvline(night_n - 0.5, color="#666666", linestyle="--", linewidth=0.8)
ax.axvspan(night_n - 0.5, n - 0.5, color="#f4f1ea", zorder=0)
style_axis(ax, show_x=True)
ax.set_ylabel("相对 12-04 15:00 收盘的涨跌幅（%）")
ax.set_title(
    "六个品种放在同一涨跌幅坐标上：信号 2026-12-08 多 SN2701 / 空 ZN2701 之前\n"
    "从 12-04 15:00 收盘计，到 12-07 15:00 收盘",
    loc="left",
    fontsize=13,
)
ax.legend(loc="lower left", frameon=False, ncol=3, fontsize=9)
ax.text(0.18, 0.97, "12-04 夜盘", transform=ax.transAxes, ha="center", va="top", fontsize=9, color="#555555")
ax.text(0.75, 0.97, "12-07 日盘", transform=ax.transAxes, ha="center", va="top", fontsize=9, color="#555555")
fig2.tight_layout()
cmp_path = OUT / "compare_5m_before_20261208_signal.png"
fig2.savefig(cmp_path, dpi=140)
print("wrote", cmp_path)

# Monday day session only, rebased to Monday 09:05 open, candles already include it.
# Also print end values
print("--- end pct vs Friday close ---")
for p, label in PRODUCTS:
    df = frames[p]
    fri = daily_close(p, "2026-12-04")
    print(p, round((float(df.iloc[-1].close) / fri - 1) * 100, 3), "night end", round((float(df.iloc[night_n-1].close) / fri - 1) * 100, 3))
