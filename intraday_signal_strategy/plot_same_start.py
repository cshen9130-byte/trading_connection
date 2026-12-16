# -*- coding: utf-8 -*-
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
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
COLORS = {
    "CU": "#c47b2b",
    "AL": "#7a7a7a",
    "ZN": "#1f4e79",
    "PB": "#6b4c9a",
    "NI": "#2a9d8f",
    "SN": "#b8860b",
}

SPECS = [
    {
        "signal": "20261208",
        "long": "SN",
        "short": "ZN",
        "title": "信号 2026-12-08 多 SN2701 / 空 ZN2701 之前",
        "night_start": "2026-12-04 21:00",
        "night_end": "2026-12-05 01:00",
        "day_start": "2026-12-07 09:00",
        "day_end": "2026-12-07 15:00",
        "night_cut": "2026-12-06",
        "open_label": "21:00",
        "wanted": [
            "2026-12-04 21:05",
            "2026-12-04 22:00",
            "2026-12-04 23:00",
            "2026-12-05 00:05",
            "2026-12-07 09:05",
            "2026-12-07 10:00",
            "2026-12-07 11:00",
            "2026-12-07 13:35",
            "2026-12-07 14:00",
            "2026-12-07 15:00",
        ],
        "night_name": "12-04 夜盘",
        "day_name": "12-07 日盘",
        "subtitle": "从 12-04 21:00 夜盘开盘计，六个品种都从 0 开始，到 12-07 15:00 收盘",
    },
    {
        "signal": "20261209",
        "long": "PB",
        "short": "ZN",
        "title": "信号 2026-12-09 多 PB2701 / 空 ZN2701 之前",
        "night_start": "2026-12-07 21:00",
        "night_end": "2026-12-08 01:00",
        "day_start": "2026-12-08 09:00",
        "day_end": "2026-12-08 15:00",
        "night_cut": "2026-12-08 09:00",
        "open_label": "21:00",
        "wanted": [
            "2026-12-07 22:00",
            "2026-12-07 23:00",
            "2026-12-08 00:05",
            "2026-12-08 09:05",
            "2026-12-08 10:00",
            "2026-12-08 11:00",
            "2026-12-08 13:35",
            "2026-12-08 14:00",
            "2026-12-08 15:00",
        ],
        "night_name": "12-07 夜盘",
        "day_name": "12-08 日盘",
        "subtitle": "从 12-07 21:00 夜盘开盘计，六个品种都从 0 开始，到 12-08 15:00 收盘",
    },
    {
        "signal": "20261210",
        "long": "PB",
        "short": "CU",
        "title": "信号 2026-12-10 多 PB2701 / 空 CU2701 之前",
        "night_start": "2026-12-08 21:00",
        "night_end": "2026-12-09 01:00",
        "day_start": "2026-12-09 09:00",
        "day_end": "2026-12-09 15:00",
        "night_cut": "2026-12-09 09:00",
        "open_label": "21:00",
        "wanted": [
            "2026-12-08 22:00",
            "2026-12-08 23:00",
            "2026-12-09 00:05",
            "2026-12-09 09:05",
            "2026-12-09 10:00",
            "2026-12-09 11:00",
            "2026-12-09 13:35",
            "2026-12-09 14:00",
            "2026-12-09 15:00",
        ],
        "night_name": "12-08 夜盘",
        "day_name": "12-09 日盘",
        "subtitle": "从 12-08 21:00 夜盘开盘计，六个品种都从 0 开始，到 12-09 15:00 收盘",
    },
]

def load(product, spec):
    df = pd.read_csv(DATA / f"{product}2701_5m.csv", parse_dates=["datetime"])
    night = df[(df.datetime >= spec["night_start"]) & (df.datetime <= spec["night_end"])]
    day = df[(df.datetime >= spec["day_start"]) & (df.datetime <= spec["day_end"])]
    return pd.concat([night, day], ignore_index=True)

def tick_label(spec, stamp):
    # stamp like 2026-12-08 00:05
    day = stamp[:10]
    hm = stamp[11:]
    if spec["signal"] == "20261208" and day == "2026-12-05":
        return "12-05 " + hm
    if spec["signal"] == "20261209" and day == "2026-12-08" and hm.startswith("0"):
        return "12-08 " + hm
    if spec["signal"] == "20261210" and day == "2026-12-09" and hm.startswith("0"):
        return "12-09 " + hm
    return hm

for spec in SPECS:
    frames = {p: load(p, spec) for p, _ in PRODUCTS}
    base_times = frames["CU"]["datetime"].tolist()
    for p, _ in PRODUCTS:
        if frames[p]["datetime"].tolist() != base_times:
            print("TIME MISMATCH", spec["signal"], p, len(frames[p]), len(base_times))
    n_bars = len(base_times)
    night_n = sum(t < pd.Timestamp(spec["night_cut"]) for t in base_times)
    # index 0 is the shared night open; bar i is at index i+1
    n = n_bars + 1
    night_boundary = night_n + 0.5  # between last night bar and first day bar, after shift
    print(spec["signal"], "bars", n_bars, "night", night_n, "day", n_bars - night_n, "first", base_times[0], "last", base_times[-1])

    fig, ax = plt.subplots(figsize=(15, 7.2))
    fig.patch.set_facecolor("white")
    for p, label in PRODUCTS:
        df = frames[p]
        night_open = float(df.iloc[0].open)
        pct = [0.0] + list((df["close"] / night_open - 1) * 100)
        lw = 2.6 if p in (spec["long"], spec["short"]) else 1.3
        ls = "--" if p == spec["short"] else "-"
        tag = label
        if p == spec["long"]:
            tag += "  多头"
        elif p == spec["short"]:
            tag += "  空头"
        ax.plot(range(len(pct)), pct, color=COLORS[p], linewidth=lw, linestyle=ls, label=tag)
        first_close_pct = pct[1]
        end_pct = pct[-1]
        night_close_pct = pct[night_n]
        day_open = float(df[df.datetime >= spec["day_start"]].iloc[0].open)
        day_close = float(df.iloc[-1].close)
        day_ret = (day_close / day_open - 1) * 100
        print(
            spec["signal"], p,
            "night_open", night_open,
            "first_close", round(first_close_pct, 3),
            "night_close", round(night_close_pct, 3),
            "end", round(end_pct, 3),
            "day", round(day_ret, 3),
        )

    ax.scatter([0], [0], s=28, color="#333333", zorder=5)
    ax.axhline(0, color="#999999", linewidth=0.8)
    ax.axvline(night_n + 0.5, color="#666666", linestyle="--", linewidth=0.8)
    ax.axvspan(night_n + 0.5, n - 0.5, color="#f4f1ea", zorder=0)
    ax.grid(True, axis="y", color="#e6e6e6", linewidth=0.6)
    ax.set_xlim(-0.6, n - 0.4)

    lookup = {t.strftime("%Y-%m-%d %H:%M"): i + 1 for i, t in enumerate(base_times)}
    ticks = [0]
    labels = [spec["open_label"]]
    for w in spec["wanted"]:
        if w in lookup:
            ticks.append(lookup[w])
            labels.append(tick_label(spec, w))
        else:
            print("missing tick", spec["signal"], w)
    ax.set_xticks(ticks)
    ax.set_xticklabels(labels, fontsize=8)

    ax.set_ylabel("相对夜盘开盘价的涨跌幅（%）")
    ax.set_title(
        "六个品种从同一起点出发：" + spec["title"] + "\n" + spec["subtitle"],
        loc="left",
        fontsize=13,
    )
    ax.legend(loc="upper left", frameon=False, ncol=3, fontsize=9)
    ax.text(0.22, 0.03, spec["night_name"], transform=ax.transAxes, ha="center", va="bottom", fontsize=9, color="#555555")
    ax.text(0.76, 0.03, spec["day_name"], transform=ax.transAxes, ha="center", va="bottom", fontsize=9, color="#555555")
    fig.tight_layout()
    path = OUT / f"compare_5m_same_start_before_{spec['signal']}_signal.png"
    fig.savefig(path, dpi=140)
    print("wrote", path)
    plt.close(fig)
