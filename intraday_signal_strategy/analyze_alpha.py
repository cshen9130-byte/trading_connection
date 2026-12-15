# -*- coding: utf-8 -*-
"""Where the pair's profit comes from.

The book is long one SHFE base metal and short another, from the 21:00 open
to the 15:00 close. A yuan-neutral pair makes money only when the long leg
outperforms the short leg. This script splits that relative move off the
leftover market exposure, splits the clock into the night session, the
01:00-09:00 gap and the day session, and tests whether the pair that was
traded is the one whose correlation had just broken.

Run: python analyze_alpha.py
Reads data/ written by analyze_strategy.py. Does not download.
"""
from __future__ import annotations

import json
import sys
from datetime import timedelta
from itertools import combinations
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
MULT = {"CU": 5.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 1.0, "SN": 1.0}
def pair_key(left: str, right: str) -> tuple[str, str]:
    """Same order as itertools.combinations(PRODUCTS, 2)."""
    if PRODUCTS.index(left) < PRODUCTS.index(right):
        return left, right
    return right, left


PAIRS = list(combinations(PRODUCTS, 2))


def load_signals() -> list[dict]:
    found = signal_rules.parse_signals((ROOT / "signals.txt").read_text(encoding="utf-8"))
    by_date = {}
    for item in found:
        by_date[item["trade_date"]] = {
            "date": pd.Timestamp(item["trade_date"]),
            "long": item["long"]["product"],
            "long_lots": int(item["long"]["lots"]),
            "short": item["short"]["product"],
            "short_lots": int(item["short"]["lots"]),
        }
    return [by_date[k] for k in sorted(by_date)]


def load_daily() -> dict[str, pd.DataFrame]:
    frames = {}
    for product in PRODUCTS:
        frame = pd.read_csv(DATA / f"{product}2701_daily.csv")
        frame["date"] = pd.to_datetime(frame["date"])
        for col in ("open", "high", "low", "close", "settle", "volume", "hold"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frames[product] = frame.dropna(subset=["date", "open", "close"]).set_index("date").sort_index()
    index = None
    for product in PRODUCTS:
        dates = set(frames[product].index)
        index = dates if index is None else index & dates
    index = pd.DatetimeIndex(sorted(index))
    market = {field: pd.DataFrame({p: frames[p][field].reindex(index) for p in PRODUCTS}) for field in ("open", "close", "settle", "hold")}
    return market


def load_minute() -> dict[str, pd.DataFrame]:
    frames = {}
    for product in PRODUCTS:
        frame = pd.read_csv(DATA / f"{product}2701_5m.csv", parse_dates=["datetime"])
        for col in ("open", "high", "low", "close"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frames[product] = frame.dropna(subset=["datetime", "open", "close"]).sort_values("datetime")
    return frames


def previous_session(index: pd.DatetimeIndex, day: pd.Timestamp) -> pd.Timestamp:
    prior = index[index < day]
    return pd.Timestamp(prior[-1])


def leg_pnl(side: float, p0: float, p1: float, lots: int, product: str) -> float:
    return side * (p1 - p0) * MULT[product] * lots


def split_marks(minute: pd.DataFrame, trade_date: pd.Timestamp) -> dict | None:
    """21:00 open, 01:00 close, 09:00 open, 15:00 close for one trading day.

    Friday night runs through Saturday 01:00. The day session is on the written date.
    """
    evening = signal_rules.night_of(trade_date.date())
    if evening is None:
        return None
    after = evening + timedelta(days=1)
    stamp = minute["datetime"]
    night = minute[
        ((stamp.dt.date == evening) & (stamp.dt.hour >= 21))
        | ((stamp.dt.date == after) & (stamp.dt.hour <= 1))
    ]
    day = minute[(stamp.dt.date == trade_date.date()) & (stamp.dt.hour >= 9) & (stamp.dt.hour <= 15)]
    if night.empty or day.empty:
        return None
    night_end = night.iloc[-1]
    day_start = day.iloc[0]
    day_end = day.iloc[-1]
    # Require the night to actually reach the 01:00 bar and the day to reach 15:00.
    if night_end["datetime"].hour != 1 or day_end["datetime"].hour != 15:
        return None
    if day_start["datetime"].hour != 9:
        return None
    return {
        "entry": float(night.iloc[0]["open"]),
        "night_close": float(night_end["close"]),
        "day_open": float(day_start["open"]),
        "exit": float(day_end["close"]),
        "night_bars": int(len(night)),
        "day_bars": int(len(day)),
    }


def rolling_corr(returns: pd.DataFrame, window: int) -> dict[tuple[str, str], pd.Series]:
    out = {}
    for left, right in PAIRS:
        out[(left, right)] = returns[left].rolling(window).corr(returns[right])
    return out


def basket_residual_z(close: pd.DataFrame, window: int) -> pd.DataFrame:
    """Z-score of log price versus the other five, over `window` sessions."""
    log_p = np.log(close.astype(float))
    residual = pd.DataFrame(index=close.index, columns=list(PRODUCTS), dtype=float)
    for product in PRODUCTS:
        others = [name for name in PRODUCTS if name != product]
        relative = log_p[product] - log_p[others].mean(axis=1)
        residual[product] = (relative - relative.rolling(window).mean()) / relative.rolling(window).std(ddof=1)
    return residual


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    market = load_daily()
    minute = load_minute()
    close = market["close"]
    opened = market["open"]
    index = close.index
    returns = close.pct_change()
    session = opened.copy()
    session = close / opened - 1.0
    corr10 = rolling_corr(returns, 10)
    corr20 = rolling_corr(returns, 20)
    corr40 = rolling_corr(returns, 40)
    corr60 = rolling_corr(returns, 60)
    rich20 = basket_residual_z(close, 20)
    rich5_ret = session.rolling(5).sum()
    # Residual 5-day session return versus the other five.
    resid5 = pd.DataFrame(index=session.index, columns=list(PRODUCTS), dtype=float)
    for product in PRODUCTS:
        others = [name for name in PRODUCTS if name != product]
        resid5[product] = session[product].rolling(5).sum() - session[others].mean(axis=1).rolling(5).sum()

    rows = []
    segment_rows = []
    selection_rows = []
    for signal in signals:
        day = signal["date"]
        if day not in index:
            continue
        asof = previous_session(index, day)
        long_p, short_p = signal["long"], signal["short"]
        long_lots, short_lots = signal["long_lots"], signal["short_lots"]
        long_entry = float(opened.loc[day, long_p])
        long_exit = float(close.loc[day, long_p])
        short_entry = float(opened.loc[day, short_p])
        short_exit = float(close.loc[day, short_p])
        long_ret = long_exit / long_entry - 1.0
        short_ret = short_exit / short_entry - 1.0
        long_yuan = leg_pnl(1.0, long_entry, long_exit, long_lots, long_p)
        short_yuan = leg_pnl(-1.0, short_entry, short_exit, short_lots, short_p)
        gross = long_yuan + short_yuan
        n_long = long_entry * MULT[long_p] * long_lots
        n_short = short_entry * MULT[short_p] * short_lots
        spread_yuan = 0.5 * (n_long + n_short) * (long_ret - short_ret)
        imbalance_yuan = 0.5 * (n_long - n_short) * (long_ret + short_ret)
        basket = float(session.loc[day].mean())
        # What the other four did, so a single-name move is visible.
        others = [name for name in PRODUCTS if name not in (long_p, short_p)]
        others_ret = float(session.loc[day, others].mean())

        # Realized departure of every pair that day. Rank 1 = largest |return gap|.
        gaps = {}
        for left, right in PAIRS:
            gaps[(left, right)] = abs(float(session.loc[day, left] - session.loc[day, right]))
        their_gap = abs(long_ret - short_ret)
        rank = 1 + sum(1 for value in gaps.values() if value > their_gap + 1e-15)
        key = pair_key(long_p, short_p)
        prior_corr20 = float(corr20[key].loc[asof])
        prior_corr60 = float(corr60[key].loc[asof])
        corr_drop = prior_corr60 - float(corr10[key].loc[asof])

        # Spread z: log(long) - log(short) versus its own 20-day history, known at the prior close.
        hist = np.log(close.loc[:asof, long_p]) - np.log(close.loc[:asof, short_p])
        hist20 = hist.tail(20)
        z20 = (float(hist20.iloc[-1]) - float(hist20.mean())) / float(hist20.std(ddof=1))
        # Positive z means the long leg is rich versus the short leg. Fading it would have shorted it.
        faded = np.sign(z20) != np.sign(long_ret - short_ret) and abs(z20) > 0
        followed = np.sign(z20) == np.sign(long_ret - short_ret) and z20 != 0

        long_rich = float(rich20.loc[asof, long_p])
        short_rich = float(rich20.loc[asof, short_p])
        conviction = max(PRODUCTS, key=lambda name: abs(float(rich20.loc[asof, name])))
        conviction_z = float(rich20.loc[asof, conviction])
        # Highest 40-day correlation partner of the conviction metal, known at asof.
        partners = []
        for other in PRODUCTS:
            if other == conviction:
                continue
            key = pair_key(conviction, other)
            partners.append((float(corr40[key].loc[asof]), other))
        partners.sort(reverse=True)
        hedge_partner = partners[0][1]

        row = {
            "date": day.date().isoformat(),
            "long": long_p,
            "short": short_p,
            "long_lots": long_lots,
            "short_lots": short_lots,
            "long_ret": long_ret,
            "short_ret": short_ret,
            "spread_ret": long_ret - short_ret,
            "basket_ret": basket,
            "others_ret": others_ret,
            "long_yuan": long_yuan,
            "short_yuan": short_yuan,
            "gross": gross,
            "spread_yuan": spread_yuan,
            "imbalance_yuan": imbalance_yuan,
            "notional_long": n_long,
            "notional_short": n_short,
            "notional_gap": n_long - n_short,
            "abs_spread_rank": rank,
            "n_pairs": len(PAIRS),
            "prior_corr20": prior_corr20,
            "prior_corr60": prior_corr60,
            "corr_drop_60_10": corr_drop,
            "spread_z20": z20,
            "faded_z": bool(faded),
            "followed_z": bool(followed),
            "long_rich20": long_rich,
            "short_rich20": short_rich,
            "conviction": conviction,
            "conviction_z": conviction_z,
            "hedge_partner": hedge_partner,
            "pair_contains_conviction": conviction in (long_p, short_p),
            "hedge_is_corr_partner": hedge_partner in (long_p, short_p) and conviction in (long_p, short_p),
        }
        rows.append(row)

        marks = {long_p: split_marks(minute[long_p], day), short_p: split_marks(minute[short_p], day)}
        if marks[long_p] and marks[short_p]:
            segments = {}
            for name, p0, p1 in (
                ("night", "entry", "night_close"),
                ("gap", "night_close", "day_open"),
                ("day", "day_open", "exit"),
            ):
                yuan = leg_pnl(1.0, marks[long_p][p0], marks[long_p][p1], long_lots, long_p) + leg_pnl(
                    -1.0, marks[short_p][p0], marks[short_p][p1], short_lots, short_p
                )
                segments[name] = yuan
            segment_rows.append(
                {
                    "date": day.date().isoformat(),
                    "long": long_p,
                    "short": short_p,
                    **segments,
                    "path": segments["night"] + segments["gap"] + segments["day"],
                    "long_entry_5m": marks[long_p]["entry"],
                    "long_0100": marks[long_p]["night_close"],
                    "long_0900": marks[long_p]["day_open"],
                    "long_1500": marks[long_p]["exit"],
                    "short_entry_5m": marks[short_p]["entry"],
                    "short_0100": marks[short_p]["night_close"],
                    "short_0900": marks[short_p]["day_open"],
                    "short_1500": marks[short_p]["exit"],
                }
            )

        # Which pair the correlation-drop rule would have chosen, and which direction.
        scored = []
        for left, right in PAIRS:
            drop = float(corr60[(left, right)].loc[asof] - corr10[(left, right)].loc[asof])
            now = float(corr20[(left, right)].loc[asof])
            # Direction: long the one that is cheap versus the other five.
            if float(rich20.loc[asof, left]) <= float(rich20.loc[asof, right]):
                prefer_long, prefer_short = left, right
            else:
                prefer_long, prefer_short = right, left
            scored.append((drop, now, prefer_long, prefer_short, left, right))
        scored.sort(key=lambda item: item[0], reverse=True)
        best_drop = scored[0]
        # Least currently-correlated pair.
        by_corr = sorted(scored, key=lambda item: item[1])
        loosest = by_corr[0]
        selection_rows.append(
            {
                "date": day.date().isoformat(),
                "actual": f"{long_p}/{short_p}",
                "drop_pair": f"{best_drop[4]}/{best_drop[5]}",
                "drop_value": best_drop[0],
                "drop_direction": f"{best_drop[2]}/{best_drop[3]}",
                "drop_exact": best_drop[2] == long_p and best_drop[3] == short_p,
                "drop_unordered": {best_drop[4], best_drop[5]} == {long_p, short_p},
                "loosest_pair": f"{loosest[4]}/{loosest[5]}",
                "loosest_unordered": {loosest[4], loosest[5]} == {long_p, short_p},
                "conviction": conviction,
                "conviction_in_pair": conviction in (long_p, short_p),
                "hedge_partner": hedge_partner,
            }
        )

    trades = pd.DataFrame(rows)
    segments = pd.DataFrame(segment_rows)
    selection = pd.DataFrame(selection_rows)
    trades.to_csv(OUT / "alpha_trades.csv", index=False)
    segments.to_csv(OUT / "alpha_segments.csv", index=False)
    selection.to_csv(OUT / "alpha_selection.csv", index=False)

    spread = trades["spread_ret"].to_numpy()
    t_stat = float(spread.mean() / (spread.std(ddof=1) / np.sqrt(len(spread))))
    wins = trades[trades["gross"] > 0]
    losses = trades[trades["gross"] <= 0]
    summary = {
        "n": int(len(trades)),
        "gross": float(trades["gross"].sum()),
        "spread_yuan": float(trades["spread_yuan"].sum()),
        "imbalance_yuan": float(trades["imbalance_yuan"].sum()),
        "long_yuan": float(trades["long_yuan"].sum()),
        "short_yuan": float(trades["short_yuan"].sum()),
        "mean_spread_ret": float(spread.mean()),
        "t_stat_spread": t_stat,
        "win_n": int(len(wins)),
        "loss_n": int(len(losses)),
        "mean_win": float(wins["gross"].mean()) if len(wins) else None,
        "mean_loss": float(losses["gross"].mean()) if len(losses) else None,
        "mean_abs_spread_win": float(wins["spread_ret"].abs().mean()) if len(wins) else None,
        "mean_abs_spread_loss": float(losses["spread_ret"].abs().mean()) if len(losses) else None,
        "median_abs_rank": float(trades["abs_spread_rank"].median()),
        "top3_departure_days": int((trades["abs_spread_rank"] <= 3).sum()),
        "faded_z": int(trades["faded_z"].sum()),
        "followed_z": int(trades["followed_z"].sum()),
        "contains_conviction": int(trades["pair_contains_conviction"].sum()),
        "hedge_is_partner": int(trades["hedge_is_corr_partner"].sum()),
        "mean_prior_corr20": float(trades["prior_corr20"].mean()),
        "drop_exact": int(selection["drop_exact"].sum()),
        "drop_unordered": int(selection["drop_unordered"].sum()),
        "loosest_unordered": int(selection["loosest_unordered"].sum()),
        "segment_n": int(len(segments)),
        "segment_night": float(segments["night"].sum()) if len(segments) else None,
        "segment_gap": float(segments["gap"].sum()) if len(segments) else None,
        "segment_day": float(segments["day"].sum()) if len(segments) else None,
        "segment_path": float(segments["path"].sum()) if len(segments) else None,
    }
    (OUT / "alpha_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    if len(segments):
        fig, ax = plt.subplots(figsize=(8.4, 4.6))
        x = np.arange(len(segments))
        night = segments["night"].to_numpy()
        gap = segments["gap"].to_numpy()
        day = segments["day"].to_numpy()
        ax.bar(x, night, color="#1f4e79", label="Night 21:00-01:00")
        ax.bar(x, gap, bottom=night, color="#c47b2b", label="Gap 01:00-09:00")
        ax.bar(x, day, bottom=night + gap, color="#4d7c5a", label="Day 09:00-15:00")
        ax.axhline(0, color="#888888", lw=0.8)
        ax.set_xticks(x)
        ax.set_xticklabels(segments["date"].str.slice(5), rotation=45, ha="right")
        ax.set_ylabel("Gross PnL (yuan)")
        ax.set_xlabel("Session date")
        ax.set_title("Where the hedged pair made its money during the hold")
        ax.legend(frameon=False, ncol=3, fontsize=8)
        fig.tight_layout()
        fig.savefig(OUT / "alpha_segments.png", dpi=130)
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(8.4, 4.6))
    x = np.arange(len(trades))
    ax.bar(x - 0.18, trades["spread_yuan"], width=0.36, color="#1f4e79", label="Relative move")
    ax.bar(x + 0.18, trades["imbalance_yuan"], width=0.36, color="#8aa0b8", label="Leftover market exposure")
    ax.axhline(0, color="#888888", lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels(trades["date"].str.slice(5), rotation=45, ha="right")
    ax.set_ylabel("Gross PnL (yuan)")
    ax.set_xlabel("Session date")
    ax.set_title("Pair PnL split into the spread and the part the hedge did not cancel")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "alpha_spread_vs_hedge.png", dpi=130)
    plt.close(fig)

    print(json.dumps(summary, indent=2))
    print("--- segments ---")
    if len(segments):
        print(segments[["date", "long", "short", "night", "gap", "day", "path"]].to_string(index=False))
    print("--- ranks and z ---")
    print(
        trades[
            ["date", "long", "short", "spread_ret", "gross", "spread_yuan", "imbalance_yuan", "abs_spread_rank", "spread_z20", "prior_corr20", "conviction"]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()
