# -*- coding: utf-8 -*-
"""Recent 21:00 gaps of the metals the pair actually traded.

A session's gap is that session's night open divided by the previous
session's 15:00 close, minus one. The daily open is the 21:00 print.
For the signal on session T, only gaps of sessions before T are used.
The gap that prints at T's own 21:00 is recorded separately. It is the
open they trade into, not a gap they had already seen.

Run: python analyze_gaps.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
LOOKS = (1, 3, 5)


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


def load_market() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    frames = {}
    for product in PRODUCTS:
        frame = pd.read_csv(DATA / f"{product}2701_daily.csv", parse_dates=["date"])
        for col in ("open", "close", "settle"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frames[product] = frame.dropna(subset=["date", "open", "close"]).set_index("date").sort_index()
    index = None
    for product in PRODUCTS:
        dates = set(frames[product].index)
        index = dates if index is None else index & dates
    index = pd.DatetimeIndex(sorted(index))
    opened = pd.DataFrame({p: frames[p]["open"].reindex(index) for p in PRODUCTS})
    close = pd.DataFrame({p: frames[p]["close"].reindex(index) for p in PRODUCTS})
    settle = pd.DataFrame({p: frames[p]["settle"].reindex(index) for p in PRODUCTS})
    return opened, close, settle


def previous_session(index: pd.DatetimeIndex, day: pd.Timestamp) -> pd.Timestamp:
    prior = index[index < day]
    return pd.Timestamp(prior[-1])


def window_sum(gap: pd.DataFrame, asof: pd.Timestamp, look: int) -> pd.Series | None:
    hist = gap.loc[:asof].tail(look)
    if len(hist) < look or hist.isna().any().any():
        return None
    return hist.sum()


def window_down_count(gap: pd.DataFrame, asof: pd.Timestamp, look: int) -> pd.Series | None:
    hist = gap.loc[:asof].tail(look)
    if len(hist) < look or hist.isna().any().any():
        return None
    return (hist < 0).sum()


def rank_low_is_one(values: pd.Series, product: str) -> float:
    """1 = most negative (largest gap-down)."""
    return float(values.rank(ascending=True, method="average").loc[product])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    opened, close, settle = load_market()
    # 15:00 close to the next 21:00 open.
    gap = opened / close.shift(1) - 1.0
    gap_settle = opened / settle.shift(1) - 1.0
    index = close.index

    detail_rows = []
    test_rows = []
    for signal in signals:
        day = signal["date"]
        if day not in index:
            continue
        asof = previous_session(index, day)
        long_p, short_p = signal["long"], signal["short"]
        last5 = gap.loc[:asof].tail(5)
        row = {
            "date": day.date().isoformat(),
            "asof": asof.date().isoformat(),
            "long": long_p,
            "short": short_p,
        }
        for product in PRODUCTS:
            row[f"gap1_{product}"] = float(gap.loc[asof, product])
        for i, (stamp, values) in enumerate(last5.iterrows(), start=1):
            # i = 1 is the oldest of the five, so the last row is the most recent gap.
            pass
        recent = list(last5.index)
        for lag, stamp in enumerate(reversed(recent), start=1):
            row[f"long_gap_lag{lag}"] = float(last5.loc[stamp, long_p])
            row[f"short_gap_lag{lag}"] = float(last5.loc[stamp, short_p])
            row[f"lag{lag}_date"] = pd.Timestamp(stamp).date().isoformat()
        # The gap that prints as they open. Not known as a multi-day pattern.
        row["entry_gap_long"] = float(gap.loc[day, long_p]) if day in gap.index else np.nan
        row["entry_gap_short"] = float(gap.loc[day, short_p]) if day in gap.index else np.nan
        detail_rows.append(row)

        for look in LOOKS:
            summed = window_sum(gap, asof, look)
            downs = window_down_count(gap, asof, look)
            summed_s = window_sum(gap_settle, asof, look)
            if summed is None:
                continue
            long_sum = float(summed[long_p])
            short_sum = float(summed[short_p])
            others = [p for p in PRODUCTS if p not in (long_p, short_p)]
            test_rows.append(
                {
                    "date": day.date().isoformat(),
                    "look": look,
                    "long": long_p,
                    "short": short_p,
                    "long_sum": long_sum,
                    "short_sum": short_sum,
                    "others_mean": float(summed[others].mean()),
                    "long_minus_short": long_sum - short_sum,
                    "long_down_days": int(downs[long_p]),
                    "short_down_days": int(downs[short_p]),
                    "long_more_negative": long_sum < short_sum,
                    "long_more_down_days": int(downs[long_p]) > int(downs[short_p]),
                    "long_rank_gapdown": rank_low_is_one(summed, long_p),
                    "short_rank_gapdown": rank_low_is_one(summed, short_p),
                    "long_is_most_gapdown": rank_low_is_one(summed, long_p) == 1,
                    "short_is_most_gapup": rank_low_is_one(summed, short_p) == 6,
                    "extreme_pair": rank_low_is_one(summed, long_p) == 1 and rank_low_is_one(summed, short_p) == 6,
                    "long_abs_rank": float(summed.abs().rank(ascending=False, method="average").loc[long_p]),
                    "short_abs_rank": float(summed.abs().rank(ascending=False, method="average").loc[short_p]),
                    "settle_long_more_negative": float(summed_s[long_p]) < float(summed_s[short_p]),
                }
            )

    detail = pd.DataFrame(detail_rows)
    tests = pd.DataFrame(test_rows)
    detail.to_csv(OUT / "gap_by_day.csv", index=False)
    tests.to_csv(OUT / "gap_tests.csv", index=False)

    print("Gap = night open / previous 15:00 close - 1, known before the next 21:00 decision.")
    print(f"sessions {detail['date'].iloc[0]} .. {detail['date'].iloc[-1]}, n={len(detail)}")
    print()
    for look, part in tests.groupby("look"):
        n = len(part)
        def rate(col):
            k = int(part[col].sum())
            p = float(binomtest(k, n, 0.5, alternative="greater").pvalue)
            return k, p
        neg_k, neg_p = rate("long_more_negative")
        down_k, down_p = rate("long_more_down_days")
        ext = int(part["extreme_pair"].sum())
        ext_p = float(binomtest(ext, n, 1 / 30, alternative="greater").pvalue)
        most_down = int(part["long_is_most_gapdown"].sum())
        most_up = int(part["short_is_most_gapup"].sum())
        # Chance a named leg is the most gap-down of six is 1/6.
        down_p6 = float(binomtest(most_down, n, 1 / 6, alternative="greater").pvalue)
        up_p6 = float(binomtest(most_up, n, 1 / 6, alternative="greater").pvalue)
        settle_k = int(part["settle_long_more_negative"].sum())
        print(
            f"last {look} gap(s): long more negative than short {neg_k}/{n} p={neg_p:.3f}; "
            f"long had more down-gaps {down_k}/{n} p={down_p:.3f}; "
            f"long is the biggest gap-down of six {most_down}/{n} p={down_p6:.3f}; "
            f"short is the biggest gap-up of six {most_up}/{n} p={up_p6:.3f}; "
            f"exact extreme pair {ext}/{n} p={ext_p:.3f}; "
            f"same test on settlement gap {settle_k}/{n}"
        )
        print(
            f"  mean long sum {part['long_sum'].mean()*100:.2f}%, "
            f"short sum {part['short_sum'].mean()*100:.2f}%, "
            f"other four {part['others_mean'].mean()*100:.2f}%"
        )
        print(
            f"  mean |gap| rank long {part['long_abs_rank'].mean():.2f}, "
            f"short {part['short_abs_rank'].mean():.2f} (1 = largest absolute gap of the six)"
        )

    print()
    show = detail[
        ["date", "long", "short", "long_gap_lag1", "short_gap_lag1", "long_gap_lag2", "short_gap_lag2", "long_gap_lag3", "short_gap_lag3", "entry_gap_long", "entry_gap_short"]
    ].copy()
    for col in show.columns:
        if "gap" in col:
            show[col] = (show[col] * 100).round(2)
    print("Recent gaps in percent. lag1 is the most recent completed 21:00 gap. entry_gap is the open they trade into.")
    print(show.to_string(index=False))

    # Sign streaks: of the last 3 completed gaps, how often is the long leg down on all three, etc.
    print()
    last3_long_all_down = (detail[["long_gap_lag1", "long_gap_lag2", "long_gap_lag3"]] < 0).all(axis=1)
    last3_short_all_up = (detail[["short_gap_lag1", "short_gap_lag2", "short_gap_lag3"]] > 0).all(axis=1)
    last3_long_all_up = (detail[["long_gap_lag1", "long_gap_lag2", "long_gap_lag3"]] > 0).all(axis=1)
    last3_short_all_down = (detail[["short_gap_lag1", "short_gap_lag2", "short_gap_lag3"]] < 0).all(axis=1)
    print(f"long gapped down all of the last 3 sessions: {int(last3_long_all_down.sum())}/{len(detail)}")
    print(f"short gapped up all of the last 3 sessions: {int(last3_short_all_up.sum())}/{len(detail)}")
    print(f"long gapped up all of the last 3: {int(last3_long_all_up.sum())}/{len(detail)}")
    print(f"short gapped down all of the last 3: {int(last3_short_all_down.sum())}/{len(detail)}")
    same_sign_last = np.sign(detail["long_gap_lag1"]) == np.sign(detail["short_gap_lag1"])
    print(f"last completed gap had the same sign on both legs: {int(same_sign_last.sum())}/{len(detail)}")


if __name__ == "__main__":
    main()
