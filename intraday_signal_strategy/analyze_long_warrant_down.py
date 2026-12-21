# -*- coding: utf-8 -*-
"""Check whether long legs line up with a falling registered warrant.

The raw count is how often the long metal's previous-session warrant
change was negative. The comparison is the same day's share of the six
metals whose warrant change was negative, because several metals fell
on most days in this window.

    python analyze_long_warrant_down.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
SEED = 20261221
REPS = 20000


def rank_low(values: dict[str, float], product: str) -> int:
    ordered = sorted(values, key=lambda name: (values[name], name))
    return ordered.index(product) + 1


def main() -> None:
    panel = pd.read_csv(OUT / "warrant_by_metal_days.csv")
    days = []
    for date, group in panel.groupby("date", sort=True):
        group = group.set_index("product")
        long_p = group.index[group["side"] == "long"][0]
        short_p = group.index[group["side"] == "short"][0]
        rates = {p: float(group.loc[p, "rate"]) for p in PRODUCTS}
        signs = {p: str(group.loc[p, "sign"]) for p in PRODUCTS}
        n_down = sum(sign == "down" for sign in signs.values())
        n_up = sum(sign == "up" for sign in signs.values())
        n_flat = sum(sign == "flat" for sign in signs.values())
        long_rank = rank_low(rates, long_p)
        short_rank = rank_low(rates, short_p)
        days.append(
            {
                "date": date,
                "asof": str(group.loc[long_p, "asof"]),
                "long": long_p,
                "short": short_p,
                "long_rate": rates[long_p],
                "short_rate": rates[short_p],
                "long_sign": signs[long_p],
                "short_sign": signs[short_p],
                "n_down": n_down,
                "n_up": n_up,
                "n_flat": n_flat,
                "p_random_long_down": n_down / 6.0,
                "long_rank_most_down": long_rank,
                "short_rank_most_down": short_rank,
                "long_is_most_down": int(long_rank == 1),
                "short_is_most_up": int(
                    sorted(rates, key=lambda name: (-rates[name], name)).index(short_p) == 0
                ),
                "most_down": sorted(rates, key=lambda name: (rates[name], name))[0],
                "most_up": sorted(rates, key=lambda name: (-rates[name], name))[0],
            }
        )
    frame = pd.DataFrame(days)
    frame.to_csv(OUT / "long_warrant_down_days.csv", index=False)

    long_down = int((frame["long_sign"] == "down").sum())
    long_up = int((frame["long_sign"] == "up").sum())
    long_flat = int((frame["long_sign"] == "flat").sum())
    short_down = int((frame["short_sign"] == "down").sum())
    short_up = int((frame["short_sign"] == "up").sum())
    short_flat = int((frame["short_sign"] == "flat").sum())
    expected = float(frame["p_random_long_down"].sum())
    mean_base = float(frame["p_random_long_down"].mean())

    # Exact Poisson-binomial tail: P(hits >= observed) if each day's long
    # is an independent uniform draw among the six metals.
    probs = frame["p_random_long_down"].to_numpy()
    dist = np.array([1.0])
    for p in probs:
        nxt = np.zeros(len(dist) + 1)
        nxt[:-1] += dist * (1.0 - p)
        nxt[1:] += dist * p
        dist = nxt
    tail = float(dist[long_down:].sum())

    rng = np.random.default_rng(SEED)
    down_mask = []
    rank1_mask = []
    for date in frame["date"]:
        day = panel[panel["date"] == date].set_index("product")
        signs = [str(day.loc[p, "sign"]) == "down" for p in PRODUCTS]
        rates = {p: float(day.loc[p, "rate"]) for p in PRODUCTS}
        ranks = [rank_low(rates, p) == 1 for p in PRODUCTS]
        down_mask.append(signs)
        rank1_mask.append(ranks)
    down_mask = np.array(down_mask)
    rank1_mask = np.array(rank1_mask)
    picks = rng.integers(0, 6, size=(REPS, len(frame)))
    day_idx = np.arange(len(frame))[None, :]
    sim_hits = down_mask[day_idx, picks].sum(axis=1)
    sim_rank = rank1_mask[day_idx, picks].sum(axis=1)
    sim_ge = int((sim_hits >= long_down).sum())
    obs_rank1 = int(frame["long_is_most_down"].sum())
    sim_rank1 = int((sim_rank >= obs_rank1).sum())

    # Same count after dropping days whose long is zinc or lead.
    keep = frame[~frame["long"].isin(["ZN", "PB"])]
    keep_down = int((keep["long_sign"] == "down").sum())
    keep_expected = float(keep["p_random_long_down"].sum())
    keep_probs = keep["p_random_long_down"].to_numpy()
    keep_dist = np.array([1.0])
    for p in keep_probs:
        nxt = np.zeros(len(keep_dist) + 1)
        nxt[:-1] += keep_dist * (1.0 - p)
        nxt[1:] += keep_dist * p
        keep_dist = nxt
    keep_tail = float(keep_dist[keep_down:].sum()) if len(keep) else float("nan")

    # Long is the most negative warrant change.
    most_down_hits = int(frame["long_is_most_down"].sum())
    # Chance of picking the unique minimum is 1/6 each day, unless ties.
    # Compute exact expected count from the data.
    expected_rank1 = 0.0
    for _, group in panel.groupby("date"):
        rates = group.set_index("product")["rate"]
        expected_rank1 += int((rates == float(rates.min())).sum()) / 6.0

    print("long down", long_down, "/ 19 up", long_up, "flat", long_flat)
    print("short down", short_down, "/ 19 up", short_up, "flat", short_flat)
    print("base rate mean", mean_base, "expected hits", expected)
    print("poisson-binomial p", tail, "sim p", sim_ge / REPS)
    print("naive binom vs 0.5", float(binomtest(long_down, 19, 0.5, alternative="greater").pvalue))
    print("naive binom vs base", float(binomtest(long_down, 19, mean_base, alternative="greater").pvalue))
    print("without ZN/PB long", keep_down, "/", len(keep), "expected", keep_expected, "p", keep_tail)
    print("long most down", most_down_hits, "/ 19 expected", expected_rank1, "sim p", sim_rank1 / REPS)
    print("long mean rank most-down", float(frame["long_rank_most_down"].mean()))
    print("short mean rank most-down", float(frame["short_rank_most_down"].mean()))
    print()
    print(frame.to_string(index=False))

    # Misses
    print()
    print("LONG NOT DOWN")
    print(frame.loc[frame["long_sign"] != "down", ["date", "long", "long_rate", "long_sign", "n_down"]].to_string(index=False))

    payload = {
        "long_down": long_down,
        "long_up": long_up,
        "long_flat": long_flat,
        "short_down": short_down,
        "short_up": short_up,
        "short_flat": short_flat,
        "mean_base": mean_base,
        "expected": expected,
        "p": tail,
        "keep_n": int(len(keep)),
        "keep_down": keep_down,
        "keep_expected": keep_expected,
        "keep_p": keep_tail,
        "most_down_hits": most_down_hits,
        "expected_rank1": expected_rank1,
    }
    (OUT / "long_warrant_down_summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
