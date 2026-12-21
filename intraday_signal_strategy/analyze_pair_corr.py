# -*- coding: utf-8 -*-
"""Test whether traded pairs are the high-correlation or stretched pairs.

Correlation and the ratio z-score use closes through the previous session,
which are known before the 21:00 open. There are 15 unordered pairs.
Rank 1 is the highest correlation, or the largest absolute ratio z-score.

    python analyze_pair_corr.py
"""
from __future__ import annotations

import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, mannwhitneyu, wilcoxon

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
PAIRS = list(combinations(PRODUCTS, 2))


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


def load_close() -> pd.DataFrame:
    cols = {}
    for product in PRODUCTS:
        frame = pd.read_csv(DATA / f"{product}2701_daily.csv")
        frame["date"] = pd.to_datetime(frame["date"])
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
        cols[product] = frame.drop_duplicates("date").set_index("date")["close"]
    return pd.DataFrame(cols).sort_index().dropna()


def pair_name(left: str, right: str) -> str:
    a, b = sorted((left, right))
    return f"{a}/{b}"


def corr_at(rets: pd.DataFrame, asof: pd.Timestamp, window: int) -> dict[str, float]:
    piece = rets.loc[:asof].iloc[-window:]
    out = {}
    for left, right in PAIRS:
        pair = piece[[left, right]].dropna()
        if len(pair) < window or pair[left].std(ddof=1) == 0 or pair[right].std(ddof=1) == 0:
            out[pair_name(left, right)] = float("nan")
        else:
            out[pair_name(left, right)] = float(pair[left].corr(pair[right]))
    return out


def z_at(close: pd.DataFrame, asof: pd.Timestamp, window: int = 20) -> dict[str, float]:
    out = {}
    for left, right in PAIRS:
        spread = np.log(close.loc[:asof, left]) - np.log(close.loc[:asof, right])
        hist = spread.iloc[-window:]
        scale = float(hist.std(ddof=1))
        if len(hist) < window or not np.isfinite(scale) or scale == 0:
            out[pair_name(left, right)] = float("nan")
        else:
            out[pair_name(left, right)] = float((hist.iloc[-1] - hist.mean()) / scale)
    return out


def beta_at(rets: pd.DataFrame, asof: pd.Timestamp, long_p: str, short_p: str, window: int = 20) -> float:
    piece = rets.loc[:asof, [long_p, short_p]].iloc[-window:].dropna()
    var = float(piece[short_p].var(ddof=1))
    if len(piece) < window or var == 0:
        return float("nan")
    return float(piece[long_p].cov(piece[short_p]) / var)


def rank_desc(values: dict[str, float], key: str) -> int:
    ordered = sorted(values, key=lambda name: values[name], reverse=True)
    return ordered.index(key) + 1


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    close = load_close()
    rets = close.pct_change()

    day_rows = []
    pair_rows = []
    for sig in signals:
        day = sig["date"]
        asof = close.index[close.index.get_loc(day) - 1]
        traded = pair_name(sig["long"], sig["short"])
        c20 = corr_at(rets, asof, 20)
        c60 = corr_at(rets, asof, 60)
        z20 = z_at(close, asof, 20)
        abs_z = {name: abs(value) for name, value in z20.items()}
        for name in c20:
            pair_rows.append(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "asof": asof.strftime("%Y-%m-%d"),
                    "pair": name,
                    "traded": name == traded,
                    "corr20": c20[name],
                    "corr60": c60[name],
                    "z20": z20[name],
                    "abs_z20": abs_z[name],
                }
            )
        day_rows.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "asof": asof.strftime("%Y-%m-%d"),
                "long": sig["long"],
                "short": sig["short"],
                "pair": traded,
                "corr20": c20[traded],
                "corr60": c60[traded],
                "corr20_rank": rank_desc(c20, traded),
                "corr60_rank": rank_desc(c60, traded),
                "corr20_median_all": float(np.median(list(c20.values()))),
                "corr60_median_all": float(np.median(list(c60.values()))),
                "corr20_above_median": c20[traded] > float(np.median(list(c20.values()))),
                "corr60_above_median": c60[traded] > float(np.median(list(c60.values()))),
                "z20": z20[traded],
                "abs_z20": abs_z[traded],
                "abs_z_rank": rank_desc(abs_z, traded),
                "abs_z_median_all": float(np.median(list(abs_z.values()))),
                "abs_z_above_median": abs_z[traded] > float(np.median(list(abs_z.values()))),
                "beta20": beta_at(rets, asof, sig["long"], sig["short"], 20),
            }
        )

    days = pd.DataFrame(day_rows)
    pairs = pd.DataFrame(pair_rows)
    days.to_csv(OUT / "pair_corr_days.csv", index=False)
    pairs.to_csv(OUT / "pair_corr_panel.csv", index=False)

    traded = pairs.loc[pairs["traded"]]
    other = pairs.loc[~pairs["traded"]]
    print(days.to_string(index=False))
    print("traded corr20 median", float(traded["corr20"].median()), "other", float(other["corr20"].median()))
    print("traded corr60 median", float(traded["corr60"].median()), "other", float(other["corr60"].median()))
    print("traded abs z median", float(traded["abs_z20"].median()), "other", float(other["abs_z20"].median()))
    u20 = mannwhitneyu(traded["corr20"], other["corr20"], alternative="greater")
    u60 = mannwhitneyu(traded["corr60"], other["corr60"], alternative="greater")
    uz = mannwhitneyu(traded["abs_z20"], other["abs_z20"], alternative="greater")
    print("mannwhitney corr20", float(u20.statistic), float(u20.pvalue))
    print("mannwhitney corr60", float(u60.statistic), float(u60.pvalue))
    print("mannwhitney abs z", float(uz.statistic), float(uz.pvalue))

    n = len(days)
    above20 = int(days["corr20_above_median"].sum())
    above60 = int(days["corr60_above_median"].sum())
    above_z = int(days["abs_z_above_median"].sum())
    print("corr20 above day median", above20, n, float(binomtest(above20, n, 0.5, alternative="greater").pvalue))
    print("corr60 above day median", above60, n, float(binomtest(above60, n, 0.5, alternative="greater").pvalue))
    print("abs z above day median", above_z, n, float(binomtest(above_z, n, 0.5, alternative="greater").pvalue))
    print("mean corr20 rank", float(days["corr20_rank"].mean()), "corr60", float(days["corr60_rank"].mean()), "abs z", float(days["abs_z_rank"].mean()))
    print("corr20 rank <= 5", int((days["corr20_rank"] <= 5).sum()), "rank 1", int((days["corr20_rank"] == 1).sum()))
    print("abs z rank 1", int((days["abs_z_rank"] == 1).sum()), "rank <= 3", int((days["abs_z_rank"] <= 3).sum()))
    # rank of a random pair is uniform on 1..15, mean 8. Wilcoxon vs 8.
    print("wilcoxon corr20 rank vs 8", float(wilcoxon(days["corr20_rank"] - 8, alternative="less").pvalue))
    print("wilcoxon corr60 rank vs 8", float(wilcoxon(days["corr60_rank"] - 8, alternative="less").pvalue))
    print("wilcoxon abs z rank vs 8", float(wilcoxon(days["abs_z_rank"] - 8, alternative="less").pvalue))

    print("pair frequency and median corr20 on traded days")
    for name, part in traded.groupby("pair"):
        print(name, "days", len(part), "corr20", round(float(part["corr20"].median()), 3), "corr60", round(float(part["corr60"].median()), 3), "abs z", round(float(part["abs_z20"].median()), 3))

    # each pair's median corr20 across the 19 asof dates, traded or not
    print("all pairs median corr20 across asof dates")
    summary = pairs.groupby("pair")[["corr20", "corr60", "abs_z20"]].median().sort_values("corr20", ascending=False)
    traded_pairs = set(traded["pair"])
    summary["ever_traded"] = [name in traded_pairs for name in summary.index]
    print(summary.to_string())
    ever = summary.loc[summary["ever_traded"], "corr20"]
    never = summary.loc[~summary["ever_traded"], "corr20"]
    print("ever traded pairs", len(ever), "never", len(never))
    print("median corr20 ever", float(ever.median()), "never", float(never.median()))
    if len(never):
        mw = mannwhitneyu(ever, never, alternative="greater")
        print("mannwhitney ever vs never", float(mw.pvalue))


if __name__ == "__main__":
    main()
