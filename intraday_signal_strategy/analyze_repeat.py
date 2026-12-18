# -*- coding: utf-8 -*-
"""Remain versus change: when the next signal copies the previous pair.

A handoff is a remain when today's long and short products match yesterday's.
The decision is made after yesterday's 15:00 close, so every feature is taken
from that completed session and from the 20-day spread at that close.

    python analyze_repeat.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact, mannwhitneyu

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
MULT = {"CU": 5.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 1.0, "SN": 1.0}
CONTRACT = {p: p + "2701" for p in PRODUCTS}
WINDOW = 20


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
            path.parent.mkdir(parents=True, exist_ok=True)
            raw.to_csv(path, index=False)
        except Exception as exc:
            print(f"download failed for {symbol}: {exc}; using cache")
            raw = pd.read_csv(path)
        frame = raw.copy()
        frame["date"] = pd.to_datetime(frame["date"])
        for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
            if col in frame.columns:
                frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna(subset=["date", "open", "close"]).sort_values("date").drop_duplicates("date")
        frames[product] = frame.set_index("date")
        print(f"{symbol} {frames[product].index.min().date()} .. {frames[product].index.max().date()}")
    return frames


def pair_z(log_spread: pd.Series, asof: pd.Timestamp, window: int = WINDOW) -> float:
    hist = log_spread.loc[:asof].dropna().iloc[-window:]
    if len(hist) < window:
        return float("nan")
    scale = float(hist.std(ddof=1))
    if not np.isfinite(scale) or scale == 0:
        return float("nan")
    return float((hist.iloc[-1] - hist.mean()) / scale)


def build_market(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    index = frames["CU"].index
    for product in PRODUCTS:
        index = index.intersection(frames[product].index)
    close = pd.DataFrame({p: frames[p]["close"].reindex(index) for p in PRODUCTS})
    opened = pd.DataFrame({p: frames[p]["open"].reindex(index) for p in PRODUCTS})
    hold = pd.DataFrame({p: frames[p]["hold"].reindex(index) for p in PRODUCTS})
    log_p = np.log(close.astype(float))
    rich = pd.DataFrame(index=index, columns=list(PRODUCTS), dtype=float)
    for product in PRODUCTS:
        others = [name for name in PRODUCTS if name != product]
        relative = log_p[product] - log_p[others].mean(axis=1)
        rich[product] = (relative - relative.rolling(WINDOW).mean()) / relative.rolling(WINDOW).std(ddof=1)
    spreads = {}
    for long_p, short_p in combinations(PRODUCTS, 2):
        spreads[(long_p, short_p)] = log_p[long_p] - log_p[short_p]
    return {"close": close, "open": opened, "hold": hold, "rich": rich, "spreads": spreads}


def abs_z_ranks(market, asof: pd.Timestamp) -> dict[tuple[str, str], float]:
    scores = {}
    for key, series in market["spreads"].items():
        scores[key] = abs(pair_z(series, asof))
    ordered = sorted(scores, key=lambda k: (-scores[k], k))
    return {key: rank for rank, key in enumerate(ordered, start=1)}, scores


def unordered_key(a: str, b: str) -> tuple[str, str]:
    ia, ib = PRODUCTS.index(a), PRODUCTS.index(b)
    return (a, b) if ia < ib else (b, a)


def load_minute() -> dict[str, pd.DataFrame] | None:
    frames = {}
    for product in PRODUCTS:
        path = DATA / f"{CONTRACT[product]}_5m.csv"
        if not path.exists():
            print("no 5-minute cache, night/day split skipped")
            return None
        frame = pd.read_csv(path)
        frame["datetime"] = pd.to_datetime(frame["datetime"])
        frames[product] = frame.set_index("datetime").sort_index()
    return frames


def _bar(frame: pd.DataFrame, ts: datetime, field: str) -> float:
    if ts not in frame.index:
        return float("nan")
    return float(frame.loc[ts, field])


def clock_split(minute: dict[str, pd.DataFrame], row: pd.Series) -> dict:
    """Night and day relative return of the pair held on the previous session.

    Bars are end-stamped, so the 21:05 bar opens at 21:00 and the 15:00 bar
    closes the session. Unknown when that night is outside the 5-minute file.
    """
    held = datetime.strptime(row["prev"], "%Y-%m-%d").date()
    night = signal_rules.night_of(held)
    long_p, short_p = row["prev_pair"].split("/")
    empty = {"night_spread": np.nan, "day_spread": np.nan, "last_hour_spread": np.nan}
    if night is None:
        return empty
    morning = night + timedelta(days=1)
    marks = {
        "entry": (datetime(night.year, night.month, night.day, 21, 5), "open"),
        "night_end": (datetime(morning.year, morning.month, morning.day, 1, 0), "close"),
        "day_open": (datetime(held.year, held.month, held.day, 9, 5), "open"),
        "at_1400": (datetime(held.year, held.month, held.day, 14, 0), "close"),
        "exit": (datetime(held.year, held.month, held.day, 15, 0), "close"),
    }

    def leg(product: str, start: str, end: str) -> float:
        t0, f0 = marks[start]
        t1, f1 = marks[end]
        a, b = _bar(minute[product], t0, f0), _bar(minute[product], t1, f1)
        if not np.isfinite(a) or not np.isfinite(b) or a == 0:
            return float("nan")
        return b / a - 1.0

    def spread(start: str, end: str) -> float:
        long_ret = leg(long_p, start, end)
        short_ret = leg(short_p, start, end)
        if not np.isfinite(long_ret) or not np.isfinite(short_ret):
            return float("nan")
        return long_ret - short_ret

    return {
        "night_spread": spread("entry", "night_end"),
        "day_spread": spread("day_open", "exit"),
        "last_hour_spread": spread("at_1400", "exit"),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    market = build_market(load_daily())
    close = market["close"]
    opened = market["open"]
    index = close.index

    rows = []
    streak = 0
    for i in range(1, len(signals)):
        today = signals[i]
        prev = signals[i - 1]
        same_long = today["long"] == prev["long"]
        same_short = today["short"] == prev["short"]
        same_lots = today["long_lots"] == prev["long_lots"] and today["short_lots"] == prev["short_lots"]
        remain = bool(same_long and same_short)
        if remain:
            streak += 1
        else:
            streak = 0
        # Streak entering today: how many sessions the pair had already been held,
        # including yesterday. 1 means yesterday was a fresh pair.
        held_already = 1
        j = i - 1
        while j > 0 and signals[j]["long"] == signals[j - 1]["long"] and signals[j]["short"] == signals[j - 1]["short"]:
            held_already += 1
            j -= 1

        day = prev["date"]
        if day not in index:
            print(f"skip {today['date'].date()}: {day.date()} not in daily index")
            continue
        loc = index.get_loc(day)
        if loc == 0:
            continue
        entry_asof = index[loc - 1]
        long_p, short_p = prev["long"], prev["short"]
        spread = market["spreads"][unordered_key(long_p, short_p)]
        # Sign follows the held direction: positive z means the long leg is rich.
        sign = 1.0 if PRODUCTS.index(long_p) < PRODUCTS.index(short_p) else -1.0
        z_entry = sign * pair_z(spread, entry_asof)
        z_exit = sign * pair_z(spread, day)
        long_ret = float(close.loc[day, long_p] / opened.loc[day, long_p] - 1.0)
        short_ret = float(close.loc[day, short_p] / opened.loc[day, short_p] - 1.0)
        spread_ret = long_ret - short_ret
        gross = (float(close.loc[day, long_p]) - float(opened.loc[day, long_p])) * MULT[long_p] * prev["long_lots"]
        gross += (float(opened.loc[day, short_p]) - float(close.loc[day, short_p])) * MULT[short_p] * prev["short_lots"]
        ranks, scores = abs_z_ranks(market, day)
        key = unordered_key(long_p, short_p)
        rich = market["rich"].loc[day]
        rich_rank = rich.rank(ascending=False, method="average")
        oi_long = float(market["hold"].loc[day, long_p] / market["hold"].loc[entry_asof, long_p] - 1.0)
        oi_short = float(market["hold"].loc[day, short_p] / market["hold"].loc[entry_asof, short_p] - 1.0)
        # Day 2 outcome, only as a description of the repeated session. Unknown at the decision.
        day2 = today["date"]
        day2_spread = np.nan
        day2_gross = np.nan
        if remain and day2 in index:
            l2 = float(close.loc[day2, long_p] / opened.loc[day2, long_p] - 1.0)
            s2 = float(close.loc[day2, short_p] / opened.loc[day2, short_p] - 1.0)
            day2_spread = l2 - s2
            day2_gross = (float(close.loc[day2, long_p]) - float(opened.loc[day2, long_p])) * MULT[long_p] * today["long_lots"]
            day2_gross += (float(opened.loc[day2, short_p]) - float(close.loc[day2, short_p])) * MULT[short_p] * today["short_lots"]

        rows.append(
            {
                "date": today["date"].date().isoformat(),
                "prev": day.date().isoformat(),
                "prev_pair": f"{long_p}/{short_p}",
                "next_pair": f"{today['long']}/{today['short']}",
                "remain": remain,
                "same_long": same_long,
                "same_short": same_short,
                "same_lots": bool(remain and same_lots),
                "held_already": held_already,
                "fresh": held_already == 1,
                "spread_ret": spread_ret,
                "gross": gross,
                "won": spread_ret > 0,
                "z_entry": z_entry,
                "z_exit": z_exit,
                "long_cheap_entry": z_entry < 0,
                "long_cheap_exit": z_exit < 0,
                "abs_z_entry": abs(z_entry),
                "abs_z_exit": abs(z_exit),
                "z_shrink": abs(z_entry) - abs(z_exit),
                "z_crossed": bool(np.isfinite(z_entry) and np.isfinite(z_exit) and (z_entry * z_exit < 0)),
                "abs_z_rank": ranks[key],
                "still_top1": ranks[key] == 1,
                "still_top3": ranks[key] <= 3,
                "long_ret": long_ret,
                "short_ret": short_ret,
                "same_sign_legs": bool(long_ret * short_ret > 0),
                "long_rich_rank": float(rich_rank[long_p]),
                "short_rich_rank": float(rich_rank[short_p]),
                "long_is_cheapest": bool(rich[long_p] == rich.min()),
                "short_is_richest": bool(rich[short_p] == rich.max()),
                "oi_long": oi_long,
                "oi_short": oi_short,
                "day2_spread": day2_spread,
                "day2_gross": day2_gross,
            }
        )

    df = pd.DataFrame(rows)
    minute = load_minute()
    if minute is not None:
        clock = df.apply(lambda r: clock_split(minute, r), axis=1, result_type="expand")
        df = pd.concat([df, clock], axis=1)
    df.to_csv(OUT / "repeat_handoffs.csv", index=False)

    print(f"\nhandoffs {len(df)}  remain {int(df['remain'].sum())}  change {int((~df['remain']).sum())}")
    print("identical lots on every remain:", bool(df.loc[df["remain"], "same_lots"].all()))
    print("\n--- each handoff ---")
    show = [
        "date", "prev_pair", "next_pair", "remain", "held_already", "spread_ret", "gross",
        "z_entry", "z_exit", "z_crossed", "abs_z_rank", "long_cheap_exit", "day2_spread", "day2_gross",
    ]
    print(df[show].to_string(index=False, float_format=lambda v: f"{v:,.4f}" if abs(v) < 50 else f"{v:,.0f}"))

    print("\n--- after a second day they always switch ---")
    after_repeat = df[df["held_already"] >= 2]
    print(f"decisions where the pair had already been held 2+ days: {len(after_repeat)}, remains {int(after_repeat['remain'].sum())}")

    fresh = df[df["fresh"]].copy()
    print(f"\ndecisions after a fresh pair: {len(fresh)}, remains {int(fresh['remain'].sum())}")

    numeric = [
        "spread_ret", "gross", "z_entry", "z_exit", "abs_z_entry", "abs_z_exit", "z_shrink",
        "abs_z_rank", "long_ret", "short_ret", "long_rich_rank", "short_rich_rank", "oi_long", "oi_short",
    ]
    flags = ["won", "long_cheap_entry", "long_cheap_exit", "z_crossed", "still_top1", "still_top3", "same_sign_legs", "long_is_cheapest", "short_is_richest"]

    def split_table(part: pd.DataFrame, title: str) -> list[dict]:
        print(f"\n--- {title}: remain {int(part['remain'].sum())} / {len(part)} ---")
        out = []
        a = part[part["remain"]]
        b = part[~part["remain"]]
        for col in numeric:
            av, bv = a[col].dropna(), b[col].dropna()
            if len(av) == 0 or len(bv) == 0:
                continue
            try:
                p = float(mannwhitneyu(av, bv, alternative="two-sided").pvalue)
            except ValueError:
                p = float("nan")
            print(f"{col:16} remain {av.mean(): .4f}   change {bv.mean(): .4f}   p {p:.3f}")
            out.append({"sample": title, "feature": col, "remain_mean": av.mean(), "change_mean": bv.mean(), "p": p})
        for col in flags:
            ar, br = int(a[col].sum()), int(b[col].sum())
            table = [[ar, len(a) - ar], [br, len(b) - br]]
            try:
                p = float(fisher_exact(table).pvalue)
            except ValueError:
                p = float("nan")
            print(f"{col:16} remain {ar}/{len(a)}   change {br}/{len(b)}   fisher {p:.3f}")
            out.append({"sample": title, "feature": col, "remain_mean": ar / len(a), "change_mean": br / len(b), "p": p})
        return out

    tests = []
    tests += split_table(df, "all handoffs")
    tests += split_table(fresh, "after a fresh pair")

    # Rules are declared here, then scored once. "change" is the majority class.
    rules = {
        "paid": lambda r: bool(r.spread_ret > 0),
        "lost": lambda r: bool(r.spread_ret <= 0),
        "paid_and_still_cheap": lambda r: bool(r.spread_ret > 0 and r.z_exit < 0),
        "lost_and_still_cheap": lambda r: bool(r.spread_ret <= 0 and r.z_exit < 0),
        "abs_z_still_1": lambda r: bool(r.abs_z_exit >= 1.0),
        "dislocation_widened": lambda r: bool(r.abs_z_exit > r.abs_z_entry),
        "still_most_extreme": lambda r: bool(r.still_top1),
        "still_top3": lambda r: bool(r.still_top3),
        "small_move": lambda r: bool(abs(r.spread_ret) < 0.005),
        "z_same_sign": lambda r: bool(r.z_entry * r.z_exit > 0),
        "cheap_and_rich_tails": lambda r: bool(r.long_is_cheapest and r.short_is_richest),
    }

    def score_rules(part: pd.DataFrame, title: str) -> None:
        print(f"\n--- rules on {title} ---")
        y = part["remain"].astype(bool)
        for name, fn in rules.items():
            pred = part.apply(fn, axis=1)
            tp = int((pred & y).sum())
            fp = int((pred & ~y).sum())
            fn_ = int((~pred & y).sum())
            tn = int((~pred & ~y).sum())
            table = [[tp, fp], [fn_, tn]]
            p = float(fisher_exact([[tp, fn_], [fp, tn]]).pvalue)
            prec = tp / (tp + fp) if (tp + fp) else float("nan")
            print(f"{name:24} catch {tp}/{int(y.sum())} remains, false remain {fp}/{int((~y).sum())} changes, precision {prec:.2f}, fisher {p:.3f}")
            tests.append(
                {
                    "sample": title,
                    "feature": "rule:" + name,
                    "remain_mean": tp,
                    "change_mean": fp,
                    "p": p,
                }
            )

    score_rules(fresh, "after a fresh pair")

    # A two-day cap: once a pair has already been repeated, the next signal changes.
    # On a fresh pair, apply the single best-looking economic rule only as a report of that rule,
    # not as a search. The cap itself is a property of this tape (see the count above).
    print("\n--- two-day cap plus 'repeat a fresh pair only if it paid and the long leg is still cheap' ---")
    pred = []
    actual = []
    for _, r in df.iterrows():
        if r.held_already >= 2:
            guess = False
        else:
            guess = bool(r.spread_ret > 0 and r.z_exit < 0)
        pred.append(guess)
        actual.append(bool(r.remain))
    pred = np.array(pred)
    actual = np.array(actual)
    tp = int((pred & actual).sum())
    fp = int((pred & ~actual).sum())
    print(f"catch {tp}/{int(actual.sum())} remains, false remain {fp}/{int((~actual).sum())}")

    pd.DataFrame(tests).to_csv(OUT / "repeat_tests.csv", index=False)

    if "night_spread" in df.columns:
        covered = fresh.dropna(subset=["night_spread"])
        rem = covered.loc[covered["remain"], "night_spread"]
        chg = covered.loc[~covered["remain"], "night_spread"]
        print("\n--- night spread on a fresh pair, where the 5-minute file covers the night ---")
        print(f"remain n={len(rem)} mean {rem.mean():.4f}   change n={len(chg)} mean {chg.mean():.4f}")
        if len(rem) and len(chg):
            p = float(mannwhitneyu(rem, chg, alternative="two-sided").pvalue)
            print(f"mann-whitney p {p:.3f}")
        cols = ["date", "prev_pair", "remain", "held_already", "night_spread", "day_spread", "last_hour_spread"]
        print(df.dropna(subset=["night_spread"])[cols].to_string(index=False, float_format=lambda v: f"{v * 100:.2f}%"))

    print(f"\nwrote {OUT / 'repeat_handoffs.csv'}")


if __name__ == "__main__":
    main()
