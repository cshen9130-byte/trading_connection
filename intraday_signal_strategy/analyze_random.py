# -*- coding: utf-8 -*-
"""Signal pairs versus a random long and a random short, on the signal days.

Each leg is sized to 1,000,000 yuan on the previous close, the same rule the
published lots follow. Entry is the session open (21:00) and exit is the
15:00 close. A random book draws one of the 30 ordered pairs each day.

    python analyze_random.py
"""
from __future__ import annotations

import json
import math
import sys
from itertools import permutations
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
MULT = {"CU": 5.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 1.0, "SN": 1.0}
TICK = {"CU": 10.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 10.0, "SN": 10.0}
CONTRACT = {p: p + "2701" for p in PRODUCTS}
TARGET = 1_000_000.0
PAIRS = list(permutations(PRODUCTS, 2))
N_SIM = 20000
SEED = 20261221


def round_half_up(value: float) -> int:
    return max(1, int(math.floor(value + 0.5)))


def load_signals() -> list[dict]:
    found = signal_rules.parse_signals((ROOT / "signals.txt").read_text(encoding="utf-8"))
    by_date: dict[str, dict] = {}
    for item in found:
        key = (
            item["long"]["product"],
            int(item["long"]["lots"]),
            item["short"]["product"],
            int(item["short"]["lots"]),
        )
        previous = by_date.get(item["trade_date"])
        if previous is None:
            by_date[item["trade_date"]] = {
                "date": pd.Timestamp(item["trade_date"]),
                "long": item["long"]["product"],
                "long_lots": int(item["long"]["lots"]),
                "short": item["short"]["product"],
                "short_lots": int(item["short"]["lots"]),
            }
        else:
            prev_key = (previous["long"], previous["long_lots"], previous["short"], previous["short_lots"])
            if prev_key != key:
                raise ValueError(f"{item['trade_date']} recorded twice with different legs")
    return [by_date[k] for k in sorted(by_date)]


def load_daily() -> dict[str, pd.DataFrame]:
    import akshare as ak

    frames = {}
    for product in PRODUCTS:
        symbol = CONTRACT[product]
        path = DATA / f"{symbol}_daily.csv"
        try:
            raw = ak.futures_zh_daily_sina(symbol=symbol)
            raw.to_csv(path, index=False)
        except Exception as exc:
            print(f"download failed for {symbol}: {exc}; using cache")
            raw = pd.read_csv(path)
        frame = raw.copy()
        frame["date"] = pd.to_datetime(frame["date"])
        for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna(subset=["date", "open", "close"]).sort_values("date").drop_duplicates("date")
        frames[product] = frame.set_index("date")
        print(f"{symbol} .. {frames[product].index.max().date()}")
    return frames


def load_fees() -> dict[str, dict]:
    raw = pd.read_csv(DATA / "fees.csv")
    code = raw["\u5408\u7ea6\u4ee3\u7801"].astype(str).str.upper()
    fees = {}
    for product in PRODUCTS:
        hit = raw.loc[code == CONTRACT[product]]
        if hit.empty:
            continue
        row = hit.iloc[0]

        def num(name: str) -> float:
            return float(pd.to_numeric(row[name], errors="coerce"))

        fees[product] = {
            "open_fixed": num("\u5f00\u4ed3\u8d39\u7528/\u624b"),
            "open_rate": num("\u5f00\u4ed3\u8d39\u7387"),
            "close_fixed": num("\u5e73\u4eca\u8d39\u7528/\u624b"),
            "close_rate": num("\u5e73\u4eca\u8d39\u7387"),
        }
    return fees


def fee_on(info: dict, price: float, mult: float, kind: str) -> float:
    if kind == "open":
        fixed, rate = info["open_fixed"], info["open_rate"]
    else:
        fixed, rate = info["close_fixed"], info["close_rate"]
    if not np.isfinite(fixed):
        fixed = 0.0
    if not np.isfinite(rate):
        rate = 0.0
    return fixed + rate * price * mult


def lots_for(product: str, price: float) -> int:
    return round_half_up(TARGET / (price * MULT[product]))


def trade_net(long_p, short_p, long_lots, short_lots, long_entry, long_exit, short_entry, short_exit, fees) -> dict:
    gross = (long_exit - long_entry) * MULT[long_p] * long_lots
    gross += (short_entry - short_exit) * MULT[short_p] * short_lots
    fee = 0.0
    slip = 0.0
    for product, lots, entry, exit_ in (
        (long_p, long_lots, long_entry, long_exit),
        (short_p, short_lots, short_entry, short_exit),
    ):
        mult = MULT[product]
        fee += (fee_on(fees[product], entry, mult, "open") + fee_on(fees[product], exit_, mult, "close")) * lots
        slip += TICK[product] * mult * lots * 2.0
    return {"gross": gross, "fee": fee, "slippage": slip, "net": gross - fee - slip}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    daily = load_daily()
    fees = load_fees()
    index = daily["CU"].index
    for product in PRODUCTS:
        index = index.intersection(daily[product].index)

    day_rows = []
    # net[day, pair] for the Monte Carlo
    pair_net = []
    signal_nets = []
    signal_gross = []
    for sig in signals:
        day = sig["date"]
        if day not in index:
            print(f"skip {day.date()}: session bar missing for at least one metal")
            continue
        loc = index.get_loc(day)
        if loc == 0:
            print(f"skip {day.date()}: no previous close for the lot size")
            continue
        asof = index[loc - 1]
        nets = []
        grosses = []
        for long_p, short_p in PAIRS:
            long_lots = lots_for(long_p, float(daily[long_p].loc[asof, "close"]))
            short_lots = lots_for(short_p, float(daily[short_p].loc[asof, "close"]))
            pnl = trade_net(
                long_p,
                short_p,
                long_lots,
                short_lots,
                float(daily[long_p].loc[day, "open"]),
                float(daily[long_p].loc[day, "close"]),
                float(daily[short_p].loc[day, "open"]),
                float(daily[short_p].loc[day, "close"]),
                fees,
            )
            nets.append(pnl["net"])
            grosses.append(pnl["gross"])
        nets = np.asarray(nets, dtype=float)
        grosses = np.asarray(grosses, dtype=float)
        sig_index = PAIRS.index((sig["long"], sig["short"]))
        # Published lots, as a check that the yuan rule is the one being traded.
        published = trade_net(
            sig["long"],
            sig["short"],
            sig["long_lots"],
            sig["short_lots"],
            float(daily[sig["long"]].loc[day, "open"]),
            float(daily[sig["long"]].loc[day, "close"]),
            float(daily[sig["short"]].loc[day, "open"]),
            float(daily[sig["short"]].loc[day, "close"]),
            fees,
        )
        rank = int(1 + np.sum(nets > nets[sig_index]))
        day_rows.append(
            {
                "date": day.date().isoformat(),
                "long": sig["long"],
                "short": sig["short"],
                "signal_net": float(nets[sig_index]),
                "signal_gross": float(grosses[sig_index]),
                "published_lots_net": published["net"],
                "random_mean_net": float(nets.mean()),
                "random_median_net": float(np.median(nets)),
                "best_net": float(nets.max()),
                "worst_net": float(nets.min()),
                "rank": rank,
                "beat_median": bool(nets[sig_index] > np.median(nets)),
                "top5": bool(rank <= 5),
            }
        )
        pair_net.append(nets)
        signal_nets.append(float(nets[sig_index]))
        signal_gross.append(float(grosses[sig_index]))

    days = pd.DataFrame(day_rows)
    days.to_csv(OUT / "random_vs_signal_days.csv", index=False)
    pair_net = np.vstack(pair_net)
    signal_total = float(np.sum(signal_nets))
    signal_gross_total = float(np.sum(signal_gross))
    mean_path = pair_net.mean(axis=1)

    rng = np.random.default_rng(SEED)
    draws = rng.integers(0, len(PAIRS), size=(N_SIM, pair_net.shape[0]))
    sim_total = pair_net[np.arange(pair_net.shape[0])[None, :], draws].sum(axis=1)
    # percentile: share of random paths the signal beats
    beat = float(np.mean(sim_total < signal_total))
    tie = float(np.mean(sim_total == signal_total))
    p_ge = float(np.mean(sim_total >= signal_total))

    summary = {
        "n_days": int(len(days)),
        "first": days["date"].iloc[0],
        "last": days["date"].iloc[-1],
        "signal_net": signal_total,
        "signal_gross": signal_gross_total,
        "published_lots_net": float(days["published_lots_net"].sum()),
        "random_mean_net": float(sim_total.mean()),
        "random_median_net": float(np.median(sim_total)),
        "random_p05": float(np.quantile(sim_total, 0.05)),
        "random_p95": float(np.quantile(sim_total, 0.95)),
        "exact_mean_path_net": float(mean_path.sum()),
        "signal_minus_random_mean": signal_total - float(sim_total.mean()),
        "share_random_paths_below_signal": beat,
        "share_random_paths_at_or_above_signal": p_ge,
        "ties": tie,
        "days_beat_median": int(days["beat_median"].sum()),
        "days_top5": int(days["top5"].sum()),
        "mean_rank": float(days["rank"].mean()),
        "median_rank": float(days["rank"].median()),
        "signal_win_days": int((days["signal_net"] > 0).sum()),
        "n_sim": N_SIM,
        "seed": SEED,
        "target_yuan": TARGET,
    }
    (OUT / "random_vs_signal_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(days.to_string(index=False, float_format=lambda v: f"{v:,.0f}" if abs(v) > 5 else f"{v:.0f}"))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
