# -*- coding: utf-8 -*-
"""Test whether the short leg has the higher warrant change rate.

For signal date T the warrant report of the previous session is the one
known before the 21:00 open. Daily rate is that day's receipt change
divided by the prior receipt. Weekly rate is the receipt versus five
sessions earlier.

    python analyze_warrant_short.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, ttest_1samp, wilcoxon

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
FACTOR = DATA / "factors"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")


def load_signals() -> list[dict]:
    found = signal_rules.parse_signals((ROOT / "signals.txt").read_text(encoding="utf-8"))
    by_date = {}
    for item in found:
        by_date[item["trade_date"]] = {
            "date": pd.Timestamp(item["trade_date"]),
            "long": item["long"]["product"],
            "short": item["short"]["product"],
        }
    return [by_date[k] for k in sorted(by_date)]


def load_calendar() -> pd.DatetimeIndex:
    frame = pd.read_csv(DATA / "CU2701_daily.csv")
    frame["date"] = pd.to_datetime(frame["date"])
    return pd.DatetimeIndex(frame["date"].drop_duplicates().sort_values())


def load_warrants(dates: pd.DatetimeIndex) -> pd.DataFrame:
    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        path = FACTOR / f"warrant_{stamp}.csv"
        if not path.exists():
            continue
        raw = pd.read_csv(path)
        raw["date"] = day
        rows.append(raw)
    frame = pd.concat(rows, ignore_index=True)
    frame["receipt"] = pd.to_numeric(frame["receipt"], errors="coerce")
    frame["receipt_chg"] = pd.to_numeric(frame["receipt_chg"], errors="coerce")
    return frame


def one_sample(diff: pd.Series) -> dict:
    clean = diff.dropna()
    n = int(len(clean))
    mean = float(clean.mean())
    median = float(clean.median())
    positive = int((clean > 0).sum())
    zero = int((clean == 0).sum())
    t_stat, t_two = ttest_1samp(clean, 0.0, alternative="two-sided")
    _, t_greater = ttest_1samp(clean, 0.0, alternative="greater")
    # Wilcoxon drops zeros.
    nonzero = clean.loc[clean != 0]
    if len(nonzero) >= 1 and nonzero.abs().sum() > 0:
        w_stat, w_greater = wilcoxon(nonzero, alternative="greater")
    else:
        w_stat, w_greater = float("nan"), float("nan")
    return {
        "n": n,
        "mean": mean,
        "median": median,
        "positive": positive,
        "zero": zero,
        "sign_p": float(binomtest(positive, n - zero, 0.5, alternative="greater").pvalue) if n - zero else float("nan"),
        "t_stat": float(t_stat),
        "t_p_greater": float(t_greater),
        "t_p_two": float(t_two),
        "wilcoxon_stat": float(w_stat) if np.isfinite(w_stat) else float("nan"),
        "wilcoxon_p_greater": float(w_greater) if np.isfinite(w_greater) else float("nan"),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    calendar = load_calendar()
    warrants = load_warrants(calendar)
    receipt = warrants.pivot(index="date", columns="product", values="receipt").sort_index()
    change = warrants.pivot(index="date", columns="product", values="receipt_chg").sort_index()

    rows = []
    for sig in signals:
        day = sig["date"]
        loc = calendar.get_loc(day)
        asof = calendar[loc - 1]
        week = calendar[loc - 1 - 5]
        long_p, short_p = sig["long"], sig["short"]
        daily = {}
        weekly = {}
        for product in PRODUCTS:
            prev = float(receipt.loc[asof, product] - change.loc[asof, product])
            daily[product] = float(change.loc[asof, product] / prev) if prev else float("nan")
            base = float(receipt.loc[week, product]) if week in receipt.index else float("nan")
            weekly[product] = float(receipt.loc[asof, product] / base - 1.0) if base else float("nan")
        rows.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "asof": asof.strftime("%Y-%m-%d"),
                "long": long_p,
                "short": short_p,
                "long_daily": daily[long_p],
                "short_daily": daily[short_p],
                "diff_daily": daily[short_p] - daily[long_p],
                "short_daily_is_max": daily[short_p] == max(daily.values()),
                "long_daily_is_min": daily[long_p] == min(daily.values()),
                "long_weekly": weekly[long_p],
                "short_weekly": weekly[short_p],
                "diff_weekly": weekly[short_p] - weekly[long_p],
                "short_weekly_is_max": weekly[short_p] == max(weekly.values()),
                "pb_receipt": float(receipt.loc[asof, "PB"]),
                "pb_daily": daily["PB"],
                "pb_weekly": weekly["PB"],
                "cu_daily": daily["CU"],
            }
        )
    panel = pd.DataFrame(rows)
    panel.to_csv(OUT / "warrant_short_days.csv", index=False)

    summaries = []
    for label, column, mask in (
        ("daily_all", "diff_daily", panel.index == panel.index),
        ("daily_no_copper", "diff_daily", ~panel["long"].eq("CU") & ~panel["short"].eq("CU")),
        ("daily_copper", "diff_daily", panel["long"].eq("CU") | panel["short"].eq("CU")),
        ("weekly_all", "diff_weekly", panel.index == panel.index),
        ("weekly_no_copper", "diff_weekly", ~panel["long"].eq("CU") & ~panel["short"].eq("CU")),
        ("weekly_copper", "diff_weekly", panel["long"].eq("CU") | panel["short"].eq("CU")),
    ):
        stats = one_sample(panel.loc[mask, column])
        stats["sample"] = label
        summaries.append(stats)
    summary = pd.DataFrame(summaries)
    summary.to_csv(OUT / "warrant_short_tests.csv", index=False)

    pb_short = panel.loc[panel["short"] == "PB"]
    pb_path = receipt["PB"].loc["2026-11-20":"2026-12-17"]
    print(panel.to_string(index=False))
    print(summary.to_string(index=False))
    print("short daily is max", int(panel["short_daily_is_max"].sum()), "/", len(panel))
    print("short weekly is max", int(panel["short_weekly_is_max"].sum()), "/", len(panel))
    print("PB short days")
    print(pb_short[["date", "asof", "long", "pb_receipt", "pb_daily", "pb_weekly", "diff_daily"]].to_string(index=False))
    print("PB receipt path")
    print(pb_path.to_string())
    print("PB short count", int((panel["short"] == "PB").sum()))
    print("short counts")
    print(panel["short"].value_counts().to_string())


if __name__ == "__main__":
    main()
