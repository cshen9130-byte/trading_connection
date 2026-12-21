# -*- coding: utf-8 -*-
"""Check short-leg stickiness, pair concentration, and the follow-up splits.

Signal-only tests use the published legs. Price, warrant, spot and
volatility tests use the previous session, known before the 21:00 open.

    python analyze_asymmetry.py
"""
from __future__ import annotations

import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, chi2_contingency, ttest_1samp, wilcoxon

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
FACTOR = DATA / "factors"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
PAIRS = [tuple(sorted(pair)) for pair in combinations(PRODUCTS, 2)]
SPOT_NAME = {
    "\u94dc": "CU",
    "\u94dd": "AL",
    "\u950c": "ZN",
    "\u94c5": "PB",
    "\u954d": "NI",
    "\u9521": "SN",
}
MULT = {"CU": 5.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 1.0, "SN": 1.0}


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


def segments(legs: list[str]) -> list[tuple[str, int]]:
    out = []
    current = legs[0]
    length = 1
    for leg in legs[1:]:
        if leg == current:
            length += 1
        else:
            out.append((current, length))
            current = leg
            length = 1
    out.append((current, length))
    return out


def load_daily(product: str, month: str = "2701") -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{product}{month}_daily.csv")
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.drop_duplicates("date").set_index("date").sort_index()


def load_warrant() -> pd.DataFrame:
    rows = []
    for path in sorted(FACTOR.glob("warrant_*.csv")):
        stamp = path.stem.split("_")[1]
        raw = pd.read_csv(path)
        raw["date"] = pd.to_datetime(stamp)
        rows.append(raw)
    frame = pd.concat(rows, ignore_index=True)
    frame["receipt"] = pd.to_numeric(frame["receipt"], errors="coerce")
    frame["receipt_chg"] = pd.to_numeric(frame["receipt_chg"], errors="coerce")
    return frame


def load_spot(day: pd.Timestamp) -> dict[str, float]:
    path = FACTOR / f"spot_{day.strftime('%Y%m%d')}.csv"
    raw = pd.read_csv(path)
    out = {}
    for _, row in raw.iterrows():
        product = SPOT_NAME.get(str(row.iloc[0]).strip())
        if product:
            out[product] = float(row["\u73b0\u8d27\u4ef7\u683c"])
    return out


def rank_high(values: dict[str, float], product: str) -> int:
    ordered = sorted(values, key=lambda name: values[name], reverse=True)
    return ordered.index(product) + 1


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    longs = [sig["long"] for sig in signals]
    shorts = [sig["short"] for sig in signals]
    long_seg = segments(longs)
    short_seg = segments(shorts)

    print("LONG SEGMENTS", long_seg)
    print("SHORT SEGMENTS", short_seg)
    print("long mean", float(np.mean([n for _, n in long_seg])), "nseg", len(long_seg))
    print("short mean", float(np.mean([n for _, n in short_seg])), "nseg", len(short_seg))
    long_changes = sum(a != b for a, b in zip(longs, longs[1:]))
    short_changes = sum(a != b for a, b in zip(shorts, shorts[1:]))
    print("long changes", long_changes, "/ 18 turnover", long_changes / 18)
    print("short changes", short_changes, "/ 18 turnover", short_changes / 18)

    short_sorted = sorted(short_seg, key=lambda item: item[1], reverse=True)
    drop = short_sorted[:2]
    remain_short = [n for item in short_seg if item not in drop for n in [item[1]]]
    # drop by identity of the two longest runs, including ties: drop the two longest lengths' runs
    longest_lengths = sorted((n for _, n in short_seg), reverse=True)[:2]
    # remove the two longest segment occurrences
    removed = 0
    kept = []
    pending = list(longest_lengths)
    for product, length in short_seg:
        if pending and length == pending[0]:
            pending.pop(0)
            removed += 1
            continue
        kept.append(length)
    print("dropped short segments", drop, "kept mean", float(np.mean(kept)), "kept", kept)
    long_mean = float(np.mean([n for _, n in long_seg]))
    print("after drop short mean > long mean", float(np.mean(kept)) > long_mean)

    # Monte Carlo: independent random ordered pairs
    rng = np.random.default_rng(20261221)
    obs_gap = float(np.mean([n for _, n in short_seg]) - np.mean([n for _, n in long_seg]))
    obs_turn = (long_changes - short_changes) / 18
    gap_ge = 0
    turn_ge = 0
    reps = 20000
    for _ in range(reps):
        sim_long = []
        sim_short = []
        for _day in range(19):
            a, b = rng.choice(PRODUCTS, size=2, replace=False)
            sim_long.append(a)
            sim_short.append(b)
        gap = float(np.mean([n for _, n in segments(sim_short)]) - np.mean([n for _, n in segments(sim_long)]))
        turn = (sum(x != y for x, y in zip(sim_long, sim_long[1:])) - sum(x != y for x, y in zip(sim_short, sim_short[1:]))) / 18
        gap_ge += int(gap >= obs_gap - 1e-12)
        turn_ge += int(turn >= obs_turn - 1e-12)
    print("obs segment gap", obs_gap, "sim p", gap_ge / reps)
    print("obs turnover gap long-short", obs_turn, "sim p", turn_ge / reps)

    # pair concentration
    unordered = [tuple(sorted((sig["long"], sig["short"]))) for sig in signals]
    counts = Counter(unordered)
    freq = np.array([counts.get(pair, 0) for pair in PAIRS])
    expected = np.full(15, 19 / 15)
    chi = float(((freq - expected) ** 2 / expected).sum())
    print("pair counts")
    for pair, n in counts.most_common():
        print(pair, n)
    print("chi square", chi, "df 14")
    top3 = sum(n for _, n in counts.most_common(3))
    print("top3", top3, "/ 19", counts.most_common(3))
    probs = freq / freq.sum()
    entropy = float(-(probs[probs > 0] * np.log(probs[probs > 0])).sum())
    print("entropy", entropy, "max", float(np.log(15)))

    chi_ge = 0
    top_ge = 0
    for _ in range(reps):
        draw = rng.integers(0, 15, size=19)
        sim = np.bincount(draw, minlength=15)
        sim_chi = float(((sim - expected) ** 2 / expected).sum())
        sim_top = int(np.sort(sim)[-3:].sum())
        chi_ge += int(sim_chi >= chi - 1e-12)
        top_ge += int(sim_top >= top3)
    print("chi sim p", chi_ge / reps, "top3 sim p", top_ge / reps)

    seen = {}
    reverse_days = 0
    for sig, pair in zip(signals, unordered):
        direction = (sig["long"], sig["short"])
        previous = seen.get(pair)
        if previous is not None and previous != direction:
            reverse_days += 1
        seen[pair] = direction
    print("days where this pair had already appeared in the opposite direction", reverse_days)

    # returns, basis, vol
    daily = {p: load_daily(p) for p in PRODUCTS}
    nxt = {p: load_daily(p, "2702") for p in PRODUCTS}
    close = pd.DataFrame({p: daily[p]["close"] for p in PRODUCTS}).sort_index()
    rets = close.pct_change()
    warrant = load_warrant()
    w_receipt = warrant.pivot(index="date", columns="product", values="receipt").sort_index()
    w_chg = warrant.pivot(index="date", columns="product", values="receipt_chg").sort_index()

    rows = []
    for sig in signals:
        day = sig["date"]
        asof = close.index[close.index.get_loc(day) - 1]
        spot = load_spot(asof)
        feat = {}
        for product in PRODUCTS:
            hist = close[product].loc[:asof]
            feat[product] = {
                "r1": float(hist.iloc[-1] / hist.iloc[-2] - 1.0),
                "r3": float(hist.iloc[-1] / hist.iloc[-4] - 1.0),
                "r5": float(hist.iloc[-1] / hist.iloc[-6] - 1.0),
                "vol20": float(rets[product].loc[:asof].iloc[-20:].std(ddof=1)),
                "prem": spot[product] / float(daily[product].loc[asof, "settle"]) - 1.0,
                "dollar": float(daily[product].loc[asof, "volume"] * daily[product].loc[asof, "close"] * MULT[product]),
                "hold": float(daily[product].loc[asof, "hold"]),
            }
            prev_close = close[product].shift(1)
            tr = pd.concat(
                [
                    daily[product]["high"] - daily[product]["low"],
                    (daily[product]["high"] - prev_close).abs(),
                    (daily[product]["low"] - prev_close).abs(),
                ],
                axis=1,
            ).max(axis=1)
            feat[product]["atr"] = float(tr.loc[:asof].iloc[-14:].mean() / daily[product].loc[asof, "close"])
        long_p, short_p = sig["long"], sig["short"]
        row = {"date": day.strftime("%Y-%m-%d"), "asof": asof.strftime("%Y-%m-%d"), "long": long_p, "short": short_p}
        for key in ("r1", "r3", "r5", "vol20", "atr", "prem", "dollar", "hold"):
            values = {p: feat[p][key] for p in PRODUCTS}
            row[f"long_{key}"] = values[long_p]
            row[f"short_{key}"] = values[short_p]
            row[f"diff_{key}"] = values[long_p] - values[short_p]
            row[f"long_rank_{key}"] = rank_high(values, long_p)
            row[f"short_rank_{key}"] = rank_high(values, short_p)
        rows.append(row)
    panel = pd.DataFrame(rows)
    panel.to_csv(OUT / "asymmetry_days.csv", index=False)

    def report(diff_col: str, label: str) -> None:
        diff = panel[diff_col]
        pos = int((diff > 0).sum())
        t_stat, t_two = ttest_1samp(diff, 0.0)
        print(
            label,
            "long>short",
            pos,
            "/",
            len(diff),
            "mean",
            float(diff.mean()),
            "median",
            float(diff.median()),
            "t",
            float(t_stat),
            "p_two",
            float(t_two),
            "sign_p_greater",
            float(binomtest(pos, len(diff), 0.5, alternative="greater").pvalue),
            "sign_p_less",
            float(binomtest(int((diff < 0).sum()), len(diff), 0.5, alternative="greater").pvalue),
        )

    for key in ("r1", "r3", "r5"):
        report(f"diff_{key}", key)
        print(key, "long mean rank", float(panel[f"long_rank_{key}"].mean()), "short mean rank", float(panel[f"short_rank_{key}"].mean()))
        print(key, "long rank >= 5", int((panel[f"long_rank_{key}"] >= 5).sum()), "short rank <= 2", int((panel[f"short_rank_{key}"] <= 2).sum()))
        print(key, "short ret > 0", int((panel[f"short_{key}"] > 0).sum()), "long ret < 0", int((panel[f"long_{key}"] < 0).sum()))

    report("diff_prem", "spot premium long-short")
    print("long prem > short", int((panel["diff_prem"] > 0).sum()))
    print("short prem < 0", int((panel["short_prem"] < 0).sum()), "long prem > 0", int((panel["long_prem"] > 0).sum()))
    pb = panel.loc[panel["short"] == "PB", ["date", "short_prem", "long_prem"]]
    print("PB short days premium")
    print(pb.to_string(index=False))

    for key in ("atr", "vol20", "dollar", "hold"):
        # higher rank number = lower value, because rank_high: 1 = highest
        print(
            key,
            "short mean rank",
            float(panel[f"short_rank_{key}"].mean()),
            "long mean rank",
            float(panel[f"long_rank_{key}"].mean()),
            "short rank median",
            float(panel[f"short_rank_{key}"].median()),
            "long rank median",
            float(panel[f"long_rank_{key}"].median()),
        )
        # short more volatile means short rank number smaller
        short_higher = int((panel[f"short_rank_{key}"] < panel[f"long_rank_{key}"]).sum())
        print(key, "short higher than long", short_higher, "/ 19", "p", float(binomtest(short_higher, 19, 0.5, alternative="greater").pvalue))
        diff = panel[f"short_{key}"] - panel[f"long_{key}"]
        print(key, "short-long mean", float(diff.mean()), "t_p two", float(ttest_1samp(diff, 0.0).pvalue))

    # copper warrant
    print("COPPER")
    cu_rows = []
    for sig in signals:
        day = sig["date"]
        asof = close.index[close.index.get_loc(day) - 1]
        if sig["long"] != "CU" and sig["short"] != "CU":
            continue
        prev = float(w_receipt.loc[asof, "CU"] - w_chg.loc[asof, "CU"])
        rate = float(w_chg.loc[asof, "CU"] / prev) if prev else float("nan")
        side = "long" if sig["long"] == "CU" else "short"
        cu_rows.append((day.strftime("%Y-%m-%d"), asof.strftime("%Y-%m-%d"), side, rate, float(w_receipt.loc[asof, "CU"]), float(w_chg.loc[asof, "CU"])))
        print(day.date(), "asof", asof.date(), side, "warrant chg", round(rate, 4), "level", int(w_receipt.loc[asof, "CU"]))
    shorts_cu = [r[3] for r in cu_rows if r[2] == "short"]
    longs_cu = [r[3] for r in cu_rows if r[2] == "long"]
    print("short mean", float(np.mean(shorts_cu)), "long mean", float(np.mean(longs_cu)))
    print("short positive", sum(x > 0 for x in shorts_cu), "/", len(shorts_cu), "long negative", sum(x < 0 for x in longs_cu), "/", len(longs_cu))

    print("FLIP WINDOW")
    for stamp in pd.date_range("2026-12-11", "2026-12-17"):
        if stamp not in close.index:
            continue
        cu_close = float(close.loc[stamp, "CU"])
        hold1 = float(daily["CU"].loc[stamp, "hold"])
        hold2 = float(nxt["CU"].loc[stamp, "hold"])
        rec = float(w_receipt.loc[stamp, "CU"]) if stamp in w_receipt.index else float("nan")
        chg = float(w_chg.loc[stamp, "CU"]) if stamp in w_chg.index else float("nan")
        print(stamp.date(), "close", cu_close, "hold2701", int(hold1), "share", round(hold1 / (hold1 + hold2), 3), "warrant", rec, "chg", chg)

    panel_out = {
        "long_segments": long_seg,
        "short_segments": short_seg,
    }
    print("done", panel_out)


if __name__ == "__main__":
    main()
