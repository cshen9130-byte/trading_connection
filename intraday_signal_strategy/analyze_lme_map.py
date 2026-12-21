# -*- coding: utf-8 -*-
"""Test whether the long leg follows the last LME move known before 21:00.

The LME daily close of London date D is published after the 21:00 entry
on the Beijing evening of D. For a decision on SHFE date D, the last
completed LME return is the one whose London date is strictly before D.
SHFE session return is that signal day's open-to-close move.

    python analyze_lme_map.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, spearmanr, ttest_1samp, wilcoxon

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
FACTOR = DATA / "factors"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
LME = {"CU": "CAD", "AL": "AHD", "ZN": "ZSD", "PB": "PBD", "NI": "NID", "SN": "SND"}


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


def load_shfe() -> dict[str, pd.DataFrame]:
    out = {}
    for product in PRODUCTS:
        frame = pd.read_csv(DATA / f"{product}2701_daily.csv")
        frame["date"] = pd.to_datetime(frame["date"])
        for col in ("open", "close"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        out[product] = frame.drop_duplicates("date").set_index("date").sort_index()
    return out


def load_lme() -> dict[str, pd.Series]:
    out = {}
    for product, symbol in LME.items():
        frame = pd.read_csv(FACTOR / f"lme_{symbol}.csv")
        frame["date"] = pd.to_datetime(frame["date"])
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
        out[product] = frame.dropna(subset=["date", "close"]).drop_duplicates("date").set_index("date")["close"].sort_index()
    return out


def lme_return_before(series: pd.Series, asof: pd.Timestamp) -> tuple[pd.Timestamp | None, float]:
    prior = series.loc[series.index < asof]
    if len(prior) < 2:
        return None, float("nan")
    return prior.index[-1], float(prior.iloc[-1] / prior.iloc[-2] - 1.0)


def lme_return_on(series: pd.Series, day: pd.Timestamp) -> float:
    if day not in series.index:
        return float("nan")
    loc = series.index.get_loc(day)
    if loc < 1:
        return float("nan")
    return float(series.iloc[loc] / series.iloc[loc - 1] - 1.0)


def cs_slope(x: pd.Series, y: pd.Series) -> float:
    aligned = pd.concat([x, y], axis=1).dropna()
    if len(aligned) < 6 or aligned.iloc[:, 0].std(ddof=1) == 0:
        return float("nan")
    return float(np.polyfit(aligned.iloc[:, 0], aligned.iloc[:, 1], 1)[0])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    shfe = load_shfe()
    lme = load_lme()
    calendar = shfe["CU"].index

    day_rows = []
    metal_rows = []
    for sig in signals:
        day = sig["date"]
        asof = calendar[calendar.get_loc(day) - 1]
        known = {}
        late = {}
        shfe_ret = {}
        lme_stamp = None
        for product in PRODUCTS:
            stamp, ret = lme_return_before(lme[product], asof)
            lme_stamp = stamp
            known[product] = ret
            late[product] = lme_return_on(lme[product], asof)
            shfe_ret[product] = float(shfe[product].loc[day, "close"] / shfe[product].loc[day, "open"] - 1.0)
            metal_rows.append(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "asof": asof.strftime("%Y-%m-%d"),
                    "product": product,
                    "lme_date": stamp.strftime("%Y-%m-%d") if stamp is not None else "",
                    "lme_ret_known": ret,
                    "lme_ret_same_london_day": late[product],
                    "shfe_ret": shfe_ret[product],
                }
            )
        known_s = pd.Series(known)
        late_s = pd.Series(late)
        shfe_s = pd.Series(shfe_ret)
        long_p, short_p = sig["long"], sig["short"]
        day_rows.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "asof": asof.strftime("%Y-%m-%d"),
                "lme_date": lme_stamp.strftime("%Y-%m-%d") if lme_stamp is not None else "",
                "long": long_p,
                "short": short_p,
                "long_lme": known[long_p],
                "short_lme": known[short_p],
                "diff": known[long_p] - known[short_p],
                "long_higher": known[long_p] > known[short_p],
                "long_rank": int(known_s.rank(ascending=False, method="min")[long_p]),
                "short_rank": int(known_s.rank(ascending=False, method="min")[short_p]),
                "late_diff": late[long_p] - late[short_p] if np.isfinite(late[long_p]) and np.isfinite(late[short_p]) else np.nan,
                "late_long_higher": bool(late[long_p] > late[short_p]) if np.isfinite(late[long_p]) and np.isfinite(late[short_p]) else False,
                "slope": cs_slope(known_s, shfe_s),
                "rank_corr": float(spearmanr(known_s, shfe_s).statistic),
                "late_slope": cs_slope(late_s, shfe_s),
                "pair_shfe": shfe_ret[long_p] - shfe_ret[short_p],
            }
        )

    days = pd.DataFrame(day_rows)
    metals = pd.DataFrame(metal_rows)
    days.to_csv(OUT / "lme_map_days.csv", index=False)
    metals.to_csv(OUT / "lme_map_panel.csv", index=False)

    n = len(days)
    higher = int(days["long_higher"].sum())
    diff = days["diff"]
    t_stat, t_p = ttest_1samp(diff, 0.0, alternative="greater")
    _, w_p = wilcoxon(diff, alternative="greater")
    print(days.to_string(index=False))
    print("long lme > short lme", higher, "/", n, "p", float(binomtest(higher, n, 0.5, alternative="greater").pvalue))
    print("mean diff", float(diff.mean()), "median", float(diff.median()), "t", float(t_stat), "t_p", float(t_p), "wilcoxon", float(w_p))
    print("long is highest lme", int((days["long_rank"] == 1).sum()), "short is lowest", int((days["short_rank"] == 6).sum()))
    print("mean long rank", float(days["long_rank"].mean()), "mean short rank", float(days["short_rank"].mean()))

    late_ok = days["late_diff"].notna()
    late_higher = int(days.loc[late_ok, "late_long_higher"].sum())
    print("lookahead same London day long higher", late_higher, "/", int(late_ok.sum()))

    slopes = days["slope"].dropna()
    slope_t, slope_p = ttest_1samp(slopes, 0.0, alternative="greater")
    print("mean daily slope", float(slopes.mean()), "positive days", int((slopes > 0).sum()), "/", len(slopes))
    print("slope t", float(slope_t), "p greater", float(slope_p), "two-sided", float(ttest_1samp(slopes, 0.0).pvalue))
    print("mean rank corr", float(days["rank_corr"].mean()), "positive", int((days["rank_corr"] > 0).sum()))
    rc_t, rc_p = ttest_1samp(days["rank_corr"].dropna(), 0.0, alternative="greater")
    print("rank corr t", float(rc_t), "p", float(rc_p))

    late_slopes = days["late_slope"].dropna()
    print("lookahead mean slope", float(late_slopes.mean()), "p", float(ttest_1samp(late_slopes, 0.0, alternative="greater").pvalue))

    # pooled cross-section, demeaned by day so the slope is within-day
    pooled = metals.dropna(subset=["lme_ret_known", "shfe_ret"]).copy()
    pooled["x"] = pooled["lme_ret_known"] - pooled.groupby("date")["lme_ret_known"].transform("mean")
    pooled["y"] = pooled["shfe_ret"] - pooled.groupby("date")["shfe_ret"].transform("mean")
    pooled_slope = float(np.polyfit(pooled["x"], pooled["y"], 1)[0])
    print("pooled within-day slope", pooled_slope, "n", len(pooled))
    print("lme dates", sorted(days["lme_date"].unique()))


if __name__ == "__main__":
    main()
