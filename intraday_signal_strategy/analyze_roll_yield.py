# -*- coding: utf-8 -*-
"""Test whether the long leg sits on the higher roll yield.

Roll yield uses the previous session close, which is known before the
21:00 open: 2701 close / 2702 close - 1. Positive means 2701 is above
2702, a backwardation. Cross-section ranks are among the six metals.
Upper half is rank 1 to 3, lower half is rank 4 to 6.

    python analyze_roll_yield.py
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
SPOT_NAME = {
    "\u94dc": "CU",
    "\u94dd": "AL",
    "\u950c": "ZN",
    "\u94c5": "PB",
    "\u954d": "NI",
    "\u9521": "SN",
}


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


def load_close(symbol: str) -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{symbol}_daily.csv")
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ("close", "settle", "hold"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.drop_duplicates("date").set_index("date").sort_index()


def main_contract(day: pd.Timestamp) -> dict[str, str]:
    path = FACTOR / f"spot_{day.strftime('%Y%m%d')}.csv"
    if not path.exists():
        return {}
    raw = pd.read_csv(path)
    out = {}
    for _, row in raw.iterrows():
        product = SPOT_NAME.get(str(row.iloc[0]).strip())
        if product:
            out[product] = str(row["\u4e3b\u529b\u5408\u7ea6\u4ee3\u7801"])
    return out


def rank_high_first(values: dict[str, float]) -> dict[str, int]:
    ordered = sorted(values, key=lambda product: values[product], reverse=True)
    return {product: i + 1 for i, product in enumerate(ordered)}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    near = {p: load_close(f"{p}2701") for p in PRODUCTS}
    far = {p: load_close(f"{p}2702") for p in PRODUCTS}
    calendar = near["CU"].index

    rows = []
    metal_rows = []
    for sig in signals:
        day = sig["date"]
        asof = calendar[calendar.get_loc(day) - 1]
        roll = {}
        spread = {}
        hold_near = {}
        hold_far = {}
        for product in PRODUCTS:
            n = float(near[product].loc[asof, "close"])
            f = float(far[product].loc[asof, "close"])
            roll[product] = n / f - 1.0
            spread[product] = n - f
            hold_near[product] = float(near[product].loc[asof, "hold"])
            hold_far[product] = float(far[product].loc[asof, "hold"])
            metal_rows.append(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "asof": asof.strftime("%Y-%m-%d"),
                    "product": product,
                    "close_2701": n,
                    "close_2702": f,
                    "spread": n - f,
                    "roll": roll[product],
                    "hold_2701": hold_near[product],
                    "hold_2702": hold_far[product],
                }
            )
        ranks = rank_high_first(roll)
        long_p, short_p = sig["long"], sig["short"]
        mains = main_contract(asof)
        rows.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "asof": asof.strftime("%Y-%m-%d"),
                "long": long_p,
                "short": short_p,
                "long_roll": roll[long_p],
                "short_roll": roll[short_p],
                "diff": roll[long_p] - roll[short_p],
                "long_gt_short": roll[long_p] > roll[short_p],
                "long_rank": ranks[long_p],
                "short_rank": ranks[short_p],
                "long_upper": ranks[long_p] <= 3,
                "short_lower": ranks[short_p] >= 4,
                "both_halves": ranks[long_p] <= 3 and ranks[short_p] >= 4,
                "long_is_max": ranks[long_p] == 1,
                "short_is_min": ranks[short_p] == 6,
                "long_main": mains.get(long_p, ""),
                "short_main": mains.get(short_p, ""),
                "n_2701_main": sum(1 for product in PRODUCTS if mains.get(product) == "2701"),
            }
        )

    panel = pd.DataFrame(rows)
    metals = pd.DataFrame(metal_rows)
    panel.to_csv(OUT / "roll_yield_days.csv", index=False)
    metals.to_csv(OUT / "roll_yield_panel.csv", index=False)

    n = len(panel)
    long_wins = int(panel["long_gt_short"].sum())
    long_upper = int(panel["long_upper"].sum())
    short_lower = int(panel["short_lower"].sum())
    both = int(panel["both_halves"].sum())
    diff = panel["diff"]
    t_stat, t_greater = ttest_1samp(diff, 0.0, alternative="greater")
    _, w_greater = wilcoxon(diff, alternative="greater")

    # Upper-half chance for one named leg is 3/6 = 1/2. Both halves: 3/6 * 3/5 = 0.3
    # if the short is drawn from the remaining five. Report the raw counts and
    # the within-pair binomial, which is the test the note asked for.
    print(panel.to_string(index=False))
    print("long roll > short roll", long_wins, "/", n, "p", float(binomtest(long_wins, n, 0.5, alternative="greater").pvalue))
    print("long upper half", long_upper, "/", n, "p", float(binomtest(long_upper, n, 0.5, alternative="greater").pvalue))
    print("short lower half", short_lower, "/", n, "p", float(binomtest(short_lower, n, 0.5, alternative="greater").pvalue))
    print("both halves", both, "/", n)
    print("long is highest", int(panel["long_is_max"].sum()), "/", n)
    print("short is lowest", int(panel["short_is_min"].sum()), "/", n)
    print("mean diff", float(diff.mean()), "median", float(diff.median()))
    print("t", float(t_stat), "t_p", float(t_greater), "wilcoxon_p", float(w_greater))
    no_cu = panel.loc[~panel["long"].eq("CU") & ~panel["short"].eq("CU")]
    print(
        "no copper long>short",
        int(no_cu["long_gt_short"].sum()),
        "/",
        len(no_cu),
        "p",
        float(binomtest(int(no_cu["long_gt_short"].sum()), len(no_cu), 0.5, alternative="greater").pvalue),
    )
    print("main contract counts on asof")
    print(metals.assign(main_is_2701=lambda d: d["hold_2701"] >= d["hold_2702"]).groupby("product")["main_is_2701"].mean())
    print("2701 hold >= 2702, share of metal-days", float((metals["hold_2701"] >= metals["hold_2702"]).mean()))
    print("spot main is 2701, mean count", float(panel["n_2701_main"].mean()))
    print(panel[["date", "asof", "n_2701_main", "long_main", "short_main"]].to_string(index=False))


if __name__ == "__main__":
    main()
