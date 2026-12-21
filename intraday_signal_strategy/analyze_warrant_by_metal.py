# -*- coding: utf-8 -*-
"""Check whether the copper warrant side split appears on the other metals.

On a copper signal, the previous session's registered-warrant change was
positive when copper was short and negative when copper was long. This
script repeats that count for every metal, using only the warrant report
known before the 21:00 open.

    python analyze_warrant_by_metal.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, fisher_exact, mannwhitneyu

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
FACTOR = DATA / "factors"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
SEED = 20261221
REPS = 20000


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


def load_warrants() -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    for path in sorted(FACTOR.glob("warrant_*.csv")):
        stamp = path.stem.split("_")[1]
        raw = pd.read_csv(path)
        raw["date"] = pd.to_datetime(stamp)
        rows.append(raw)
    frame = pd.concat(rows, ignore_index=True)
    frame["receipt"] = pd.to_numeric(frame["receipt"], errors="coerce")
    frame["receipt_chg"] = pd.to_numeric(frame["receipt_chg"], errors="coerce")
    receipt = frame.pivot(index="date", columns="product", values="receipt").sort_index()
    change = frame.pivot(index="date", columns="product", values="receipt_chg").sort_index()
    return receipt, change


def side_of(sig: dict, product: str) -> str:
    if sig["long"] == product:
        return "long"
    if sig["short"] == product:
        return "short"
    return "absent"


def sign_of(rate: float) -> str:
    if rate > 0:
        return "up"
    if rate < 0:
        return "down"
    return "flat"


def matches_copper_rule(side: str, sign: str) -> bool | None:
    if side == "short":
        return sign == "up"
    if side == "long":
        return sign == "down"
    return None


def perm_p(sides: list[str], signs: list[str], observed: int, rng: np.random.Generator) -> float:
    labels = np.array(sides)
    hits = 0
    for _ in range(REPS):
        shuffled = rng.permutation(labels)
        count = 0
        for side, sign in zip(shuffled, signs):
            if matches_copper_rule(side, sign):
                count += 1
        hits += int(count >= observed)
    return hits / REPS


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    calendar = load_calendar()
    receipt, change = load_warrants()
    rng = np.random.default_rng(SEED)

    day_rows = []
    for sig in signals:
        loc = calendar.get_loc(sig["date"])
        asof = calendar[loc - 1]
        for product in PRODUCTS:
            level = float(receipt.loc[asof, product])
            chg = float(change.loc[asof, product])
            prev = level - chg
            rate = chg / prev if prev else float("nan")
            side = side_of(sig, product)
            sign = sign_of(rate)
            day_rows.append(
                {
                    "date": sig["date"].strftime("%Y-%m-%d"),
                    "asof": asof.strftime("%Y-%m-%d"),
                    "product": product,
                    "side": side,
                    "receipt": level,
                    "receipt_chg": chg,
                    "prev_receipt": prev,
                    "rate": rate,
                    "sign": sign,
                    "match": matches_copper_rule(side, sign),
                }
            )
    panel = pd.DataFrame(day_rows)
    panel.to_csv(OUT / "warrant_by_metal_days.csv", index=False)

    summaries = []
    for product in PRODUCTS:
        traded = panel[(panel["product"] == product) & (panel["side"] != "absent")].copy()
        shorts = traded[traded["side"] == "short"]
        longs = traded[traded["side"] == "long"]
        n = int(len(traded))
        n_short = int(len(shorts))
        n_long = int(len(longs))
        short_up = int((shorts["sign"] == "up").sum())
        short_down = int((shorts["sign"] == "down").sum())
        short_flat = int((shorts["sign"] == "flat").sum())
        long_down = int((longs["sign"] == "down").sum())
        long_up = int((longs["sign"] == "up").sum())
        long_flat = int((longs["sign"] == "flat").sum())
        match = int(traded["match"].fillna(False).sum())
        short_mean = float(shorts["rate"].mean()) if n_short else float("nan")
        long_mean = float(longs["rate"].mean()) if n_long else float("nan")
        short_median = float(shorts["rate"].median()) if n_short else float("nan")
        long_median = float(longs["rate"].median()) if n_long else float("nan")

        table = [
            [short_up, n_short - short_up],
            [long_up, n_long - long_up],
        ]
        fisher_p = float("nan")
        if n_short and n_long:
            fisher_p = float(fisher_exact(table, alternative="greater").pvalue)

        mw_p = float("nan")
        if n_short and n_long:
            mw_p = float(
                mannwhitneyu(shorts["rate"], longs["rate"], alternative="greater").pvalue
            )

        perm = float("nan")
        if n:
            perm = perm_p(
                traded["side"].tolist(),
                traded["sign"].tolist(),
                match,
                rng,
            )

        absent = panel[(panel["product"] == product) & (panel["side"] == "absent")]
        summaries.append(
            {
                "product": product,
                "n": n,
                "n_short": n_short,
                "n_long": n_long,
                "short_up": short_up,
                "short_down": short_down,
                "short_flat": short_flat,
                "long_down": long_down,
                "long_up": long_up,
                "long_flat": long_flat,
                "match": match,
                "short_mean": short_mean,
                "long_mean": long_mean,
                "short_median": short_median,
                "long_median": long_median,
                "fisher_p": fisher_p,
                "mw_p": mw_p,
                "perm_p": perm,
                "absent_n": int(len(absent)),
                "absent_up": int((absent["sign"] == "up").sum()),
                "absent_down": int((absent["sign"] == "down").sum()),
                "absent_flat": int((absent["sign"] == "flat").sum()),
            }
        )

    summary = pd.DataFrame(summaries)
    summary.to_csv(OUT / "warrant_by_metal_summary.csv", index=False)

    # Pooled non-copper traded appearances.
    other = panel[(panel["product"] != "CU") & (panel["side"] != "absent")]
    other_match = int(other["match"].fillna(False).sum())
    other_n = int(len(other))
    other_short = other[other["side"] == "short"]
    other_long = other[other["side"] == "long"]
    other_table = [
        [int((other_short["sign"] == "up").sum()), int((other_short["sign"] != "up").sum())],
        [int((other_long["sign"] == "up").sum()), int((other_long["sign"] != "up").sum())],
    ]
    other_fisher = float(fisher_exact(other_table, alternative="greater").pvalue)
    other_mw = float(
        mannwhitneyu(other_short["rate"], other_long["rate"], alternative="greater").pvalue
    )

    # Selection view: on days a metal's warrants rose, was it short more often
    # than on days they fell? Restricted to days the metal was in the pair.
    print("PER METAL")
    print(summary.to_string(index=False))
    print()
    print("NON-COPPER POOLED")
    print("match", other_match, "/", other_n)
    print("short up", int((other_short["sign"] == "up").sum()), "/", len(other_short))
    print("long down", int((other_long["sign"] == "down").sum()), "/", len(other_long))
    print("short mean", float(other_short["rate"].mean()), "long mean", float(other_long["rate"].mean()))
    print("fisher", other_fisher, "mw", other_mw)
    print("sign test short-up", float(binomtest(int((other_short["sign"] == "up").sum()), len(other_short), 0.5, alternative="greater").pvalue))
    print("sign test long-down", float(binomtest(int((other_long["sign"] == "down").sum()), len(other_long), 0.5, alternative="greater").pvalue))

    print()
    print("TRADED DAYS")
    traded = panel[panel["side"] != "absent"].sort_values(["product", "date"])
    for _, row in traded.iterrows():
        print(
            row["product"],
            row["date"],
            "asof",
            row["asof"],
            row["side"],
            "rate",
            round(float(row["rate"]), 4),
            "chg",
            int(row["receipt_chg"]),
            "level",
            int(row["receipt"]),
            "match",
            row["match"],
        )

    payload = {
        "summary": summaries,
        "non_copper": {
            "match": other_match,
            "n": other_n,
            "short_up": int((other_short["sign"] == "up").sum()),
            "n_short": int(len(other_short)),
            "long_down": int((other_long["sign"] == "down").sum()),
            "n_long": int(len(other_long)),
            "short_mean": float(other_short["rate"].mean()),
            "long_mean": float(other_long["rate"].mean()),
            "fisher_p": other_fisher,
            "mw_p": other_mw,
        },
    }
    (OUT / "warrant_by_metal_summary.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
