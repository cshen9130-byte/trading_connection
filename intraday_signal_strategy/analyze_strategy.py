# -*- coding: utf-8 -*-
"""What the intraday base-metal book is doing, and whether the next pair is forecastable.

The signal file is a long/short pair on SHFE copper, aluminum, zinc, lead,
nickel and tin (the 2701 contract). The written date is the day session.
That session opens at 21:00 the previous weekday night and closes at 15:00,
so a daily bar's open and close are the entry and the exit.

Run from anywhere:

    python analyze_strategy.py
    python analyze_strategy.py --offline

Network is used only to refresh Sina daily bars, 5-minute bars and the
exchange fee table via akshare. --offline reuses data/ if a refresh fails
or is skipped. Outputs land in output/ and REPORT.md next to this file.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import logsumexp
from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402  same calendar the execution path uses

DATA = ROOT / "data"
OUT = ROOT / "output"

PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
NAMES = {"CU": "copper", "AL": "aluminum", "ZN": "zinc", "PB": "lead", "NI": "nickel", "SN": "tin"}
# Fallback if the fee table is unavailable. SHFE tonnes per lot and minimum price fluctuation.
MULT = {"CU": 5.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 1.0, "SN": 1.0}
TICK = {"CU": 10.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 10.0, "SN": 10.0}
CONTRACT = {p: p + "2701" for p in PRODUCTS}

# A pair chosen at random among 6 products is one of 6*5 ordered pairs.
CHANCE_EXACT = 1.0 / 30.0
CHANCE_LEG = 1.0 / 6.0

# Price-only features of the rank logit. Fixed before looking at hit counts.
LOGIT_FEATURES = ("cc_1", "cc_5", "cc_10", "oc_1", "rich_20")
LOGIT_L2 = 1.0
# Extra model, reported as a check, not selected on its score.
LOGIT_POS_FEATURES = LOGIT_FEATURES + ("oi_chg_1", "vol_ratio_20")

MIN_WALK = 6
# Common history for the economic backtest: 20 sessions so rich_20 and pairz_20 exist.
LOOKBACK_READY = 20
# Known before the open. Drops the first months of 2701, when open interest is a few hundred lots.
MIN_PREV_OI = 10000


def log(msg: str) -> None:
    print(msg, flush=True)


def rmb(value: float) -> str:
    sign = "-" if value < 0 else ""
    return sign + f"{abs(value):,.0f}"


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def round_half_up(value: float) -> int:
    return max(1, int(math.floor(value + 0.5)))


def zscore(values) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    center = np.nanmean(arr)
    scale = np.nanstd(arr, ddof=0)
    out = np.zeros_like(arr) if not np.isfinite(scale) or scale < 1e-12 else (arr - center) / scale
    return np.nan_to_num(out, nan=0.0)


def parse_signals(path: Path) -> list[dict]:
    """Unique signals in date order. The file repeats the same tape several times."""
    found = signal_rules.parse_signals(path.read_text(encoding="utf-8"))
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
                "open_at": item["open_at"],
                "close_at": item["close_at"],
                "copies": 1,
            }
        else:
            prev_key = (previous["long"], previous["long_lots"], previous["short"], previous["short_lots"])
            if prev_key != key:
                raise ValueError(f"{item['trade_date']} is recorded twice with different legs: {prev_key} vs {key}")
            previous["copies"] += 1
    signals = [by_date[k] for k in sorted(by_date)]
    if len(signals) < 2:
        raise ValueError("need at least two signals")
    return signals


def missing_sessions(signals: list[dict]) -> list[date]:
    start = signals[0]["date"].date()
    end = signals[-1]["date"].date()
    have = {row["date"].date() for row in signals}
    missing = []
    day = start
    while day <= end:
        if signal_rules.day_session(day) and day not in have:
            missing.append(day)
        day += timedelta(days=1)
    return missing


def _fetch(what: str, fn, path: Path, offline: bool) -> pd.DataFrame:
    if not offline:
        last = None
        for attempt in range(3):
            try:
                frame = fn()
                path.parent.mkdir(parents=True, exist_ok=True)
                frame.to_csv(path, index=False)
                return frame
            except Exception as exc:  # akshare raises a mix of requests and parser errors
                last = exc
                log(f"  retry {what}: {exc}")
                time.sleep(1.5 * (attempt + 1))
        log(f"  download failed for {what}: {last}")
    if path.exists():
        log(f"  using cache {path.name}")
        return pd.read_csv(path)
    raise RuntimeError(f"no data for {what}")


def load_daily(offline: bool) -> dict[str, pd.DataFrame]:
    import akshare as ak

    frames = {}
    for product in PRODUCTS:
        symbol = CONTRACT[product]
        path = DATA / f"{symbol}_daily.csv"
        log(f"daily {symbol}")
        raw = _fetch(symbol, lambda s=symbol: ak.futures_zh_daily_sina(symbol=s), path, offline)
        frame = raw.copy()
        frame["date"] = pd.to_datetime(frame["date"])
        for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna(subset=["date", "open", "close"])
        frame = frame[frame["close"] > 0]
        frame = frame.sort_values("date").drop_duplicates("date")
        frames[product] = frame.set_index("date")
        log(f"  {len(frames[product])} sessions {frames[product].index.min().date()} .. {frames[product].index.max().date()}")
    return frames


def load_fees(offline: bool) -> dict[str, dict]:
    """Today's SHFE fee schedule. The close is 平今: open at 21:00 and out at 14:55, same trading day."""
    import akshare as ak

    path = DATA / "fees.csv"
    log("fee table")
    raw = _fetch("fees", ak.futures_fees_info, path, offline)
    raw.to_csv(path, index=False)
    out = {}
    code = raw["合约代码"].astype(str).str.upper()
    for product in PRODUCTS:
        hit = raw.loc[code == CONTRACT[product]]
        if hit.empty:
            log(f"  no fee row for {CONTRACT[product]}")
            continue
        row = hit.iloc[0]

        def num(name: str) -> float:
            return float(pd.to_numeric(row[name], errors="coerce"))

        info = {
            "mult": num("合约乘数"),
            "tick": num("最小跳动"),
            "open_fixed": num("开仓费用/手"),
            "open_rate": num("开仓费率"),
            "close_fixed": num("平今费用/手"),
            "close_rate": num("平今费率"),
            "margin_long": num("做多保证金率"),
            "margin_short": num("做空保证金率"),
            "table_open_fee": num("1手开仓费用"),
            "table_close_fee": num("1手平今费用"),
            "last": num("最新价"),
            "updated": str(row["更新时间"]),
        }
        if np.isfinite(info["mult"]) and info["mult"] > 0:
            MULT[product] = info["mult"]
        if np.isfinite(info["tick"]) and info["tick"] > 0:
            TICK[product] = info["tick"]
        # The table's per-lot fee is fixed yuan plus rate times notional at the snapshot price.
        check = info["open_fixed"] + info["open_rate"] * info["last"] * MULT[product]
        info["fee_formula_gap"] = check - info["table_open_fee"]
        out[product] = info
        log(
            f"  {product} mult={MULT[product]:.0f} tick={TICK[product]:.0f} "
            f"open {info['open_fixed']:.2f}+{info['open_rate']:.6f} "
            f"close-today {info['close_fixed']:.2f}+{info['close_rate']:.6f} "
            f"margin {info['margin_long']:.2%} formula gap {info['fee_formula_gap']:.2f}"
        )
    return out


def load_minute(offline: bool) -> dict[str, pd.DataFrame]:
    import akshare as ak

    frames = {}
    for product in PRODUCTS:
        symbol = CONTRACT[product]
        path = DATA / f"{symbol}_5m.csv"
        log(f"5-minute {symbol}")
        raw = _fetch(symbol + " 5m", lambda s=symbol: ak.futures_zh_minute_sina(symbol=s, period="5"), path, offline)
        frame = raw.copy()
        frame["datetime"] = pd.to_datetime(frame["datetime"])
        for col in ("open", "high", "low", "close", "volume", "hold"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna(subset=["datetime", "open", "close"]).sort_values("datetime")
        frames[product] = frame
        log(f"  {len(frame)} bars {frame['datetime'].iloc[0]} .. {frame['datetime'].iloc[-1]}")
    return frames


def build_market(daily: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    index = None
    for product in PRODUCTS:
        dates = set(daily[product].index)
        index = dates if index is None else index & dates
    index = pd.DatetimeIndex(sorted(index))
    market = {}
    for field in ("open", "high", "low", "close", "settle", "volume", "hold"):
        market[field] = pd.DataFrame({p: daily[p][field].reindex(index) for p in PRODUCTS})
    close = market["close"]
    opened = market["open"]
    settle = market["settle"]
    market["cc_1"] = close.pct_change(1)
    market["cc_5"] = close.pct_change(5)
    market["cc_10"] = close.pct_change(10)
    market["cc_20"] = close.pct_change(20)
    market["oc_1"] = close / opened - 1.0
    market["on_1"] = opened / close.shift(1) - 1.0
    market["settle_1"] = settle.pct_change(1)
    market["settle_5"] = settle.pct_change(5)
    market["oi_chg_1"] = market["hold"].pct_change(1)
    vol_mean = market["volume"].rolling(20).mean()
    market["vol_ratio_20"] = market["volume"] / vol_mean - 1.0
    log_price = np.log(close)
    relative = log_price.sub(log_price.mean(axis=1), axis=0)
    # Positive means expensive versus its own history against the other five.
    market["rich_20"] = (relative - relative.rolling(20).mean()) / relative.rolling(20).std(ddof=1)
    market["rich_10"] = (relative - relative.rolling(10).mean()) / relative.rolling(10).std(ddof=1)
    market["rich_40"] = (relative - relative.rolling(40).mean()) / relative.rolling(40).std(ddof=1)
    market["rich_60"] = (relative - relative.rolling(60).mean()) / relative.rolling(60).std(ddof=1)
    market["cc5_minus_cc1"] = market["cc_5"] - market["cc_1"]
    market["cc10_minus_cc1"] = market["cc_10"] - market["cc_1"]
    return market


def previous_session(index: pd.DatetimeIndex, day: pd.Timestamp) -> pd.Timestamp | None:
    prior = index[index < day]
    if len(prior) == 0:
        return None
    return pd.Timestamp(prior[-1])


def next_session(day: pd.Timestamp) -> pd.Timestamp:
    cursor = day.date() + timedelta(days=1)
    while not signal_rules.day_session(cursor):
        cursor += timedelta(days=1)
    return pd.Timestamp(cursor)


def pick_extremes(scores: pd.Series, direction: str) -> tuple[str, str] | None:
    """Long the high score and short the low score, or the reverse.

    Ties break by product code so a re-run cannot flip the pair.
    """
    frame = scores.rename("score").dropna().reset_index()
    frame.columns = ["product", "score"]
    if len(frame) < 2 or frame["score"].nunique() < 1:
        return None
    high = frame.sort_values(["score", "product"], ascending=[False, True], kind="mergesort").iloc[0]["product"]
    low = frame.sort_values(["score", "product"], ascending=[True, True], kind="mergesort").iloc[0]["product"]
    if high == low:
        return None
    if direction == "mom":
        return str(high), str(low)
    return str(low), str(high)


def pair_z_choice(close: pd.DataFrame, asof: pd.Timestamp, window: int, direction: str) -> tuple[str, str] | None:
    """Most stretched log-price ratio over `window` sessions ending at asof."""
    hist = close.loc[:asof].tail(window)
    if len(hist) < window:
        return None
    best = None
    logs = np.log(hist)
    for i, left in enumerate(PRODUCTS):
        for right in PRODUCTS[i + 1 :]:
            spread = logs[left] - logs[right]
            scale = float(spread.std(ddof=1))
            if not np.isfinite(scale) or scale < 1e-12:
                continue
            zeta = (float(spread.iloc[-1]) - float(spread.mean())) / scale
            if best is None or abs(zeta) > best[0]:
                # zeta > 0: left is rich versus right, relative to its own history.
                if direction == "rev":
                    long_p, short_p = (right, left) if zeta > 0 else (left, right)
                else:
                    long_p, short_p = (left, right) if zeta > 0 else (right, left)
                best = (abs(zeta), long_p, short_p)
    if best is None:
        return None
    return best[1], best[2]


def score_row(market: dict[str, pd.DataFrame], feature: str, asof: pd.Timestamp) -> pd.Series | None:
    if feature not in market:
        return None
    row = market[feature].loc[asof]
    if row.notna().sum() < 2:
        return None
    return row


def fee_on(info: dict | None, price: float, mult: float, kind: str) -> float:
    if not info:
        return 0.0
    if kind == "open":
        fixed, rate = info["open_fixed"], info["open_rate"]
    else:
        fixed, rate = info["close_fixed"], info["close_rate"]
    if not np.isfinite(fixed):
        fixed = 0.0
    if not np.isfinite(rate):
        rate = 0.0
    return fixed + rate * price * mult


def trade_pnl(long_p, short_p, long_lots, short_lots, long_entry, long_exit, short_entry, short_exit, fees) -> dict:
    gross = 0.0
    fee = 0.0
    slip = 0.0
    notional = 0.0
    margin = 0.0
    legs = (
        (long_p, long_lots, long_entry, long_exit, 1.0, "margin_long"),
        (short_p, short_lots, short_entry, short_exit, -1.0, "margin_short"),
    )
    for product, lots, entry, exit_, side, margin_key in legs:
        mult = MULT[product]
        gross += side * (exit_ - entry) * mult * lots
        info = fees.get(product)
        fee += (fee_on(info, entry, mult, "open") + fee_on(info, exit_, mult, "close")) * lots
        slip += TICK[product] * mult * lots * 2.0
        notional += entry * mult * lots
        rate = info[margin_key] if info else float("nan")
        if np.isfinite(rate):
            margin += entry * mult * lots * rate
    net = gross - fee - slip
    return {
        "gross": gross,
        "fee": fee,
        "slippage": slip,
        "net": net,
        "notional": notional,
        "margin": margin,
        "ret_on_notional": net / notional if notional else float("nan"),
        "ret_on_margin": net / margin if margin else float("nan"),
    }


def night_print(minute: pd.DataFrame, trade_date: pd.Timestamp) -> float | None:
    """First 5-minute bar of the night that opens this trading day. Sina labels that bar 21:05."""
    evening = signal_rules.night_of(trade_date.date())
    if evening is None:
        return None
    mask = (minute["datetime"].dt.date == evening) & (minute["datetime"].dt.hour >= 21)
    sub = minute.loc[mask]
    if sub.empty:
        return None
    return float(sub.iloc[0]["open"])


def latest_price(minute: pd.DataFrame) -> tuple[pd.Timestamp, float]:
    row = minute.iloc[-1]
    return pd.Timestamp(row["datetime"]), float(row["close"])


def open_proxy_check(market, minute) -> pd.DataFrame:
    rows = []
    for product in PRODUCTS:
        for day in market["open"].index:
            printed = night_print(minute[product], pd.Timestamp(day))
            if printed is None:
                continue
            official = float(market["open"].loc[day, product])
            rows.append(
                {
                    "date": pd.Timestamp(day).date().isoformat(),
                    "product": product,
                    "daily_open": official,
                    "night_5m_open": printed,
                    "ticks": (printed - official) / TICK[product],
                }
            )
    return pd.DataFrame(rows)


def summarize_pnl(frame: pd.DataFrame) -> dict:
    if frame.empty:
        return {"n": 0}
    net = frame["net"].to_numpy()
    gross = frame["gross"].to_numpy()
    cum = np.cumsum(net)
    peak = np.maximum.accumulate(cum)
    wins = net[net > 0].sum()
    losses = net[net < 0].sum()
    return {
        "n": int(len(frame)),
        "gross": float(gross.sum()),
        "fee": float(frame["fee"].sum()),
        "slippage": float(frame["slippage"].sum()),
        "net": float(net.sum()),
        "win_rate": float((net > 0).mean()),
        "avg_net": float(net.mean()),
        "median_net": float(np.median(net)),
        "profit_factor": float(wins / abs(losses)) if losses < 0 else float("inf"),
        "max_drawdown": float((cum - peak).min()) if len(cum) else 0.0,
        "sharpe": float(net.mean() / net.std(ddof=1) * math.sqrt(252)) if len(net) > 1 and net.std(ddof=1) > 0 else float("nan"),
        "avg_ret_on_margin": float(frame["ret_on_margin"].mean()),
        "avg_notional": float(frame["notional"].mean()),
        "avg_margin": float(frame["margin"].mean()) if "margin" in frame else float("nan"),
    }


def fit_lot_model(signals, market) -> dict:
    """Lots track a yuan target, not a fixed table. Search the target on previous close and settle."""
    legs = []
    index = market["close"].index
    for row in signals:
        asof = previous_session(index, row["date"])
        if asof is None:
            continue
        for side in ("long", "short"):
            product = row[side]
            legs.append(
                {
                    "date": row["date"],
                    "side": side,
                    "product": product,
                    "lots": row[side + "_lots"],
                    "close": float(market["close"].loc[asof, product]),
                    "settle": float(market["settle"].loc[asof, product]),
                }
            )
    mode_lots = {}
    for product in PRODUCTS:
        chosen = [leg["lots"] for leg in legs if leg["product"] == product]
        if chosen:
            mode_lots[product] = max(set(chosen), key=chosen.count)
    mode_hits = sum(1 for leg in legs if mode_lots.get(leg["product"]) == leg["lots"])

    best = None
    for field in ("close", "settle"):
        for target in range(600_000, 1_500_001, 10_000):
            hits = 0
            for leg in legs:
                price = leg[field]
                pred = round_half_up(target / (price * MULT[leg["product"]]))
                hits += int(pred == leg["lots"])
            record = {"field": field, "target": target, "hits": hits, "n": len(legs)}
            if best is None or hits > best["hits"] or (hits == best["hits"] and target < best["target"]):
                best = record
    notionals = []
    for leg in legs:
        price = leg[best["field"]]
        notionals.append(leg["lots"] * price * MULT[leg["product"]])
    best["mode_lots"] = mode_lots
    best["mode_hits"] = mode_hits
    best["notional_median"] = float(np.median(notionals))
    best["notional_min"] = float(np.min(notionals))
    best["notional_max"] = float(np.max(notionals))
    return best


def lots_for(product: str, price: float, target: float) -> int:
    return round_half_up(target / (price * MULT[product]))


def metal_rank(scores: pd.Series, product: str) -> float:
    """1 = highest score among the six. Average rank on a tie."""
    clean = scores.dropna()
    value = clean.loc[product]
    # Rank 1 is the largest. method=average so a tie does not depend on order.
    ranked = clean.rank(ascending=False, method="average")
    return float(ranked.loc[product]) if np.isfinite(value) else float("nan")


def build_rules() -> list[dict]:
    """Pre-committed family first. Exploratory rules are a search, not the headline test."""
    rules = []

    def add(name, kind, family, feature=None, direction=None, window=None, path=None):
        rules.append(
            {
                "name": name,
                "kind": kind,
                "family": family,
                "feature": feature,
                "direction": direction,
                "window": window,
                "path": path,
            }
        )

    precommitted = [
        ("rev_cc_1", "cc_1", "rev"),
        ("mom_cc_1", "cc_1", "mom"),
        ("rev_oc_1", "oc_1", "rev"),
        ("mom_oc_1", "oc_1", "mom"),
        ("rev_settle_1", "settle_1", "rev"),
        ("mom_settle_1", "settle_1", "mom"),
        ("rev_cc_5", "cc_5", "rev"),
        ("mom_cc_5", "cc_5", "mom"),
        ("rev_settle_5", "settle_5", "rev"),
        ("mom_settle_5", "settle_5", "mom"),
        ("rev_cc_10", "cc_10", "rev"),
        ("mom_cc_10", "cc_10", "mom"),
        ("rev_rich_20", "rich_20", "rev"),
        ("mom_rich_20", "rich_20", "mom"),
        ("rev_pairz_20", None, "rev"),
        ("mom_pairz_20", None, "mom"),
    ]
    for name, feature, direction in precommitted:
        kind = "pairz" if feature is None else "score"
        add(name, kind, "precommitted", feature, direction, 20 if feature is None else None)

    add("persist", "path", "precommitted", path="persist")
    add("flip", "path", "precommitted", path="flip")
    add("stick_if_win", "path", "precommitted", path="stick_if_win")

    for feature in ("cc_1", "oc_1", "on_1", "settle_1"):
        for look in (1, 2, 3, 4, 5, 8, 10, 15, 20, 40):
            # cc_1 is the 1-day case; longer lookbacks use pct columns built below on the fly for cc/settle.
            pass
    # Exploratory single-score rules use columns we add in attach_extra_features.
    for field, looks in (
        ("cc", (1, 2, 3, 4, 5, 8, 10, 15, 20, 40)),
        ("oc", (1,)),
        ("on", (1,)),
        ("settle", (1, 5, 10, 20)),
    ):
        for look in looks:
            feature = f"{field}_{look}" if not (field in ("oc", "on") and look == 1) else f"{field}_1"
            if field == "cc" and look == 1:
                feature = "cc_1"
            if field == "settle" and look == 1:
                feature = "settle_1"
            for direction in ("mom", "rev"):
                name = f"{direction}_{feature}"
                if any(rule["name"] == name for rule in rules):
                    continue
                add(name, "score", "exploratory", feature, direction)
    for feature in ("cc5_minus_cc1", "cc10_minus_cc1", "rich_10", "rich_40", "rich_60"):
        for direction in ("mom", "rev"):
            add(f"{direction}_{feature}", "score", "exploratory", feature, direction)
    for window in (10, 20, 40, 60):
        for direction in ("mom", "rev"):
            name = f"{direction}_pairz_{window}"
            if any(rule["name"] == name for rule in rules):
                continue
            add(name, "pairz", "exploratory", direction=direction, window=window)
    return rules


def attach_extra_features(market: dict[str, pd.DataFrame]) -> None:
    close = market["close"]
    settle = market["settle"]
    for look in (2, 3, 4, 8, 15, 40):
        market[f"cc_{look}"] = close.pct_change(look)
    for look in (10, 20):
        market[f"settle_{look}"] = settle.pct_change(look)


def session_gross_sign(market, day, long_p, short_p, long_lots, short_lots) -> float:
    long_move = (float(market["close"].loc[day, long_p]) - float(market["open"].loc[day, long_p])) * MULT[long_p] * long_lots
    short_move = (float(market["open"].loc[day, short_p]) - float(market["close"].loc[day, short_p])) * MULT[short_p] * short_lots
    return long_move + short_move


def predict_rule(rule: dict, market, asof: pd.Timestamp, history: list[dict] | None = None) -> tuple[str, str] | None:
    if rule["kind"] == "score":
        row = score_row(market, rule["feature"], asof)
        if row is None:
            return None
        return pick_extremes(row, rule["direction"])
    if rule["kind"] == "pairz":
        return pair_z_choice(market["close"], asof, int(rule["window"]), rule["direction"])
    if not history:
        return None
    previous = history[-1]
    if rule["path"] == "persist":
        return previous["long"], previous["short"]
    if rule["path"] == "flip":
        return previous["short"], previous["long"]
    if rule["path"] == "stick_if_win":
        won = session_gross_sign(
            market, previous["date"], previous["long"], previous["short"], previous["long_lots"], previous["short_lots"]
        )
        if won >= 0:
            return previous["long"], previous["short"]
        return previous["short"], previous["long"]
    return None


def evaluate_predictions(rows: list[dict]) -> dict:
    usable = [row for row in rows if row["pred_long"] is not None]
    n = len(usable)
    if n == 0:
        return {"n": 0, "exact": 0, "long": 0, "short": 0, "unordered": 0}
    exact = sum(row["exact"] for row in usable)
    long_hits = sum(row["long_hit"] for row in usable)
    short_hits = sum(row["short_hit"] for row in usable)
    unordered = sum(row["unordered"] for row in usable)

    def pvalue(hits, chance):
        return float(binomtest(hits, n, chance, alternative="greater").pvalue)

    return {
        "n": n,
        "exact": exact,
        "exact_rate": exact / n,
        "exact_p": pvalue(exact, CHANCE_EXACT),
        "long": long_hits,
        "long_rate": long_hits / n,
        "long_p": pvalue(long_hits, CHANCE_LEG),
        "short": short_hits,
        "short_rate": short_hits / n,
        "unordered": unordered,
        "unordered_rate": unordered / n,
        "unordered_p": pvalue(unordered, 1.0 / 15.0),
    }


def score_rules(rules, market, signals) -> tuple[pd.DataFrame, pd.DataFrame]:
    index = market["close"].index
    detail_rows = []
    summary_rows = []
    for rule in rules:
        per_day = []
        history = []
        for signal in signals:
            asof = previous_session(index, signal["date"])
            pred = None if asof is None else predict_rule(rule, market, asof, history)
            history.append(signal)
            if pred is None:
                pred_long = pred_short = None
                exact = long_hit = short_hit = unordered = False
            else:
                pred_long, pred_short = pred
                exact = pred_long == signal["long"] and pred_short == signal["short"]
                long_hit = pred_long == signal["long"]
                short_hit = pred_short == signal["short"]
                unordered = {pred_long, pred_short} == {signal["long"], signal["short"]}
            row = {
                "date": signal["date"].date().isoformat(),
                "rule": rule["name"],
                "family": rule["family"],
                "actual_long": signal["long"],
                "actual_short": signal["short"],
                "pred_long": pred_long,
                "pred_short": pred_short,
                "exact": bool(exact),
                "long_hit": bool(long_hit),
                "short_hit": bool(short_hit),
                "unordered": bool(unordered),
            }
            per_day.append(row)
            detail_rows.append(row)
        stats = evaluate_predictions(per_day)
        stats.update({"rule": rule["name"], "family": rule["family"], "kind": rule["kind"]})
        summary_rows.append(stats)
    summary = pd.DataFrame(summary_rows).sort_values(
        ["family", "exact", "long", "rule"], ascending=[True, False, False, True]
    )
    return summary, pd.DataFrame(detail_rows)


def walk_forward(rules, market, signals) -> pd.DataFrame:
    """At each signal, choose the pre-committed rule that fit the earlier signals, then predict this one."""
    pre = [rule for rule in rules if rule["family"] == "precommitted"]
    index = market["close"].index
    rows = []
    for i, signal in enumerate(signals):
        if i < MIN_WALK:
            continue
        past = signals[:i]
        # Re-score each rule on the past only. Same tie break as the full-sample sort.
        ranking = []
        for rule in pre:
            history = []
            per_day = []
            for earlier in past:
                asof = previous_session(index, earlier["date"])
                pred = None if asof is None else predict_rule(rule, market, asof, history)
                history.append(earlier)
                if pred is None:
                    continue
                per_day.append(
                    {
                        "pred_long": pred[0],
                        "pred_short": pred[1],
                        "exact": pred[0] == earlier["long"] and pred[1] == earlier["short"],
                        "long_hit": pred[0] == earlier["long"],
                        "short_hit": pred[1] == earlier["short"],
                        "unordered": {pred[0], pred[1]} == {earlier["long"], earlier["short"]},
                    }
                )
            stats = evaluate_predictions(per_day)
            ranking.append((stats["exact"], stats.get("long", 0), -pre.index(rule), rule, stats["n"]))
        ranking.sort(reverse=True)
        chosen = ranking[0][3]
        asof = previous_session(index, signal["date"])
        history = signals[:i]
        pred = None if asof is None else predict_rule(chosen, market, asof, history)
        pred_long, pred_short = (None, None) if pred is None else pred
        rows.append(
            {
                "date": signal["date"].date().isoformat(),
                "chosen_rule": chosen["name"],
                "train_exact": ranking[0][0],
                "train_n": ranking[0][4],
                "pred_long": pred_long,
                "pred_short": pred_short,
                "actual_long": signal["long"],
                "actual_short": signal["short"],
                "exact": pred_long == signal["long"] and pred_short == signal["short"],
                "long_hit": pred_long == signal["long"],
                "unordered": pred is not None and {pred_long, pred_short} == {signal["long"], signal["short"]},
            }
        )
    return pd.DataFrame(rows)


def best_precommitted(summary: pd.DataFrame) -> pd.Series:
    pre = summary[summary["family"] == "precommitted"].copy()
    pre = pre.sort_values(["exact", "long", "rule"], ascending=[False, False, True])
    return pre.iloc[0]


def logit_partition(utility: np.ndarray) -> float:
    score = utility[:, None] - utility[None, :]
    score = score.copy()
    np.fill_diagonal(score, -np.inf)
    return float(logsumexp(score))


def fit_logit(samples: list[dict], l2: float = LOGIT_L2) -> np.ndarray:
    """Bradley-Terry on ordered pairs. Utility is linear in the cross-sectional features.

    P(long a, short b) is proportional to exp(u_a - u_b). The mode is long the
    highest utility and short the lowest, so this is the probabilistic version
    of the extreme-pair rules. The loss is convex.
    """
    width = samples[0]["X"].shape[1]

    def nll(beta: np.ndarray) -> float:
        total = 0.5 * l2 * float(np.dot(beta, beta))
        for sample in samples:
            utility = sample["X"] @ beta
            total -= float(utility[sample["long_i"]] - utility[sample["short_i"]] - logit_partition(utility))
        return total

    result = minimize(nll, np.zeros(width), method="L-BFGS-B")
    if not result.success:
        # A convex function can still stop on a flat gradient. The point is usable if nll is finite.
        if not np.isfinite(result.fun):
            raise RuntimeError(result.message)
    return result.x


def logit_samples(market, signals, features: tuple[str, ...], extra_asof: dict | None = None) -> list[dict]:
    index = market["close"].index
    samples = []
    pairs = [(signal["date"], signal["long"], signal["short"]) for signal in signals]
    if extra_asof is not None:
        pairs = list(pairs)  # labels only; the forecast sample is built by the caller
    for signal in signals:
        asof = previous_session(index, signal["date"])
        if asof is None:
            continue
        columns = []
        ok = True
        for feature in features:
            row = score_row(market, feature, asof)
            if row is None:
                ok = False
                break
            columns.append(zscore(row.reindex(list(PRODUCTS)).to_numpy()))
        if not ok:
            continue
        samples.append(
            {
                "date": signal["date"],
                "X": np.column_stack(columns),
                "long_i": PRODUCTS.index(signal["long"]),
                "short_i": PRODUCTS.index(signal["short"]),
                "long": signal["long"],
                "short": signal["short"],
            }
        )
    return samples


def utilities_to_pairs(utility: np.ndarray, limit: int = 5) -> list[dict]:
    rows = []
    for i, long_p in enumerate(PRODUCTS):
        for j, short_p in enumerate(PRODUCTS):
            if i == j:
                continue
            rows.append({"long": long_p, "short": short_p, "score": float(utility[i] - utility[j])})
    scores = np.array([row["score"] for row in rows])
    weights = np.exp(scores - scores.max())
    weights = weights / weights.sum()
    for row, weight in zip(rows, weights):
        row["prob"] = float(weight)
    rows.sort(key=lambda row: row["prob"], reverse=True)
    return rows[:limit]


def run_logit(market, signals, features: tuple[str, ...]) -> dict:
    samples = logit_samples(market, signals, features)
    beta = fit_logit(samples)
    loo_rows = []
    for hold in range(len(samples)):
        beta_i = fit_logit([sample for j, sample in enumerate(samples) if j != hold])
        utility = samples[hold]["X"] @ beta_i
        pred = pick_extremes(pd.Series(utility, index=list(PRODUCTS)), "mom")
        actual_long, actual_short = samples[hold]["long"], samples[hold]["short"]
        loo_rows.append(
            {
                "date": samples[hold]["date"].date().isoformat(),
                "pred_long": pred[0],
                "pred_short": pred[1],
                "actual_long": actual_long,
                "actual_short": actual_short,
                "exact": pred[0] == actual_long and pred[1] == actual_short,
                "long_hit": pred[0] == actual_long,
                "unordered": {pred[0], pred[1]} == {actual_long, actual_short},
            }
        )
    loo = pd.DataFrame(loo_rows)
    full_pairs = []
    # Stored so the forecast can reuse the full-sample beta on a new feature row.
    return {
        "features": list(features),
        "beta": beta,
        "loo": loo,
        "exact": int(loo["exact"].sum()),
        "n": int(len(loo)),
        "long": int(loo["long_hit"].sum()),
        "unordered": int(loo["unordered"].sum()),
        "pairs_note": full_pairs,
    }


def feature_matrix_asof(market, asof: pd.Timestamp, features: tuple[str, ...]) -> np.ndarray | None:
    columns = []
    for feature in features:
        row = score_row(market, feature, asof)
        if row is None:
            return None
        columns.append(zscore(row.reindex(list(PRODUCTS)).to_numpy()))
    return np.column_stack(columns)


def append_provisional_session(market, minute) -> tuple[pd.Timestamp | None, pd.Timestamp | None, dict]:
    """Add today's unfinished session so a next-day forecast has a close proxy.

    The daily file stops at the last completed session. The next signal is
    decided after today's 15:00 close, which has not printed yet. The proxy
    close is the latest 5-minute trade. Entry, for the open-to-close feature,
    is the first night print of today's session.
    """
    last_daily = pd.Timestamp(market["close"].index.max())
    stamps = []
    night_opens = {}
    lasts = {}
    for product in PRODUCTS:
        stamp, last = latest_price(minute[product])
        stamps.append(stamp)
        lasts[product] = last
        today = pd.Timestamp(stamp.normalize())
        printed = night_print(minute[product], today)
        night_opens[product] = printed if printed is not None else float("nan")
    asof_clock = min(stamps)
    session = pd.Timestamp(asof_clock.normalize())
    info = {
        "asof_clock": str(asof_clock),
        "session": session.date().isoformat(),
        "last": lasts,
        "night_open": night_opens,
        "complete_through": last_daily.date().isoformat(),
    }
    if session <= last_daily:
        info["appended"] = False
        return last_daily, None, info
    info["appended"] = True
    for field in list(market.keys()):
        frame = market[field]
        if not isinstance(frame, pd.DataFrame):
            continue
        extra = {}
        for product in PRODUCTS:
            if field == "open":
                extra[product] = night_opens[product]
            elif field in ("close", "high", "low", "settle"):
                extra[product] = lasts[product]
            elif field == "volume":
                extra[product] = float("nan")
            elif field == "hold":
                extra[product] = float(market["hold"].loc[last_daily, product])
            else:
                extra[product] = float("nan")
        market[field] = pd.concat([frame, pd.DataFrame([extra], index=[session])])
    # Features that are simple transforms of the new row. Rolling features are rebuilt by the caller.
    return last_daily, session, info


def rebuild_features(market: dict[str, pd.DataFrame]) -> None:
    """Recompute feature columns after a provisional row is appended. In-place on the same dict."""
    close = market["close"]
    opened = market["open"]
    settle = market["settle"].copy()
    # Unfinished session has no settlement. Carry the last trade so settle-based rules have a proxy.
    settle = settle.fillna(close)
    market["settle"] = settle
    market["cc_1"] = close.pct_change(1)
    market["cc_5"] = close.pct_change(5)
    market["cc_10"] = close.pct_change(10)
    market["cc_20"] = close.pct_change(20)
    market["oc_1"] = close / opened - 1.0
    market["on_1"] = opened / close.shift(1) - 1.0
    market["settle_1"] = settle.pct_change(1)
    market["settle_5"] = settle.pct_change(5)
    market["oi_chg_1"] = market["hold"].pct_change(1)
    vol_mean = market["volume"].rolling(20).mean()
    market["vol_ratio_20"] = market["volume"] / vol_mean - 1.0
    log_price = np.log(close.astype(float))
    relative = log_price.sub(log_price.mean(axis=1), axis=0)
    market["rich_20"] = (relative - relative.rolling(20).mean()) / relative.rolling(20).std(ddof=1)
    market["rich_10"] = (relative - relative.rolling(10).mean()) / relative.rolling(10).std(ddof=1)
    market["rich_40"] = (relative - relative.rolling(40).mean()) / relative.rolling(40).std(ddof=1)
    market["rich_60"] = (relative - relative.rolling(60).mean()) / relative.rolling(60).std(ddof=1)
    market["cc5_minus_cc1"] = market["cc_5"] - market["cc_1"]
    market["cc10_minus_cc1"] = market["cc_10"] - market["cc_1"]
    attach_extra_features(market)


def backtest_signals(signals, market, fees, minute) -> tuple[pd.DataFrame, dict | None]:
    rows = []
    live = None
    index = market["close"].index
    for signal in signals:
        day = signal["date"]
        if day not in index:
            live = mark_open(signal, minute, fees)
            continue
        numbers = trade_pnl(
            signal["long"],
            signal["short"],
            signal["long_lots"],
            signal["short_lots"],
            float(market["open"].loc[day, signal["long"]]),
            float(market["close"].loc[day, signal["long"]]),
            float(market["open"].loc[day, signal["short"]]),
            float(market["close"].loc[day, signal["short"]]),
            fees,
        )
        long_night = night_print(minute[signal["long"]], day)
        short_night = night_print(minute[signal["short"]], day)
        gross_night = None
        if long_night is not None and short_night is not None:
            gross_night = trade_pnl(
                signal["long"],
                signal["short"],
                signal["long_lots"],
                signal["short_lots"],
                long_night,
                float(market["close"].loc[day, signal["long"]]),
                short_night,
                float(market["close"].loc[day, signal["short"]]),
                fees,
            )["gross"]
        rows.append(
            {
                "date": day.date().isoformat(),
                "long": signal["long"],
                "long_lots": signal["long_lots"],
                "short": signal["short"],
                "short_lots": signal["short_lots"],
                "long_entry": float(market["open"].loc[day, signal["long"]]),
                "long_exit": float(market["close"].loc[day, signal["long"]]),
                "short_entry": float(market["open"].loc[day, signal["short"]]),
                "short_exit": float(market["close"].loc[day, signal["short"]]),
                "gross_at_night_print": gross_night,
                **numbers,
                "status": "closed",
            }
        )
    return pd.DataFrame(rows), live


def mark_open(signal, minute, fees) -> dict:
    long_entry = night_print(minute[signal["long"]], signal["date"])
    short_entry = night_print(minute[signal["short"]], signal["date"])
    long_stamp, long_last = latest_price(minute[signal["long"]])
    short_stamp, short_last = latest_price(minute[signal["short"]])
    if long_entry is None or short_entry is None:
        return {"date": signal["date"].date().isoformat(), "status": "open", "error": "night print missing"}
    numbers = trade_pnl(
        signal["long"],
        signal["short"],
        signal["long_lots"],
        signal["short_lots"],
        long_entry,
        long_last,
        short_entry,
        short_last,
        fees,
    )
    return {
        "date": signal["date"].date().isoformat(),
        "long": signal["long"],
        "long_lots": signal["long_lots"],
        "short": signal["short"],
        "short_lots": signal["short_lots"],
        "long_entry": long_entry,
        "long_mark": long_last,
        "short_entry": short_entry,
        "short_mark": short_last,
        "asof": str(min(long_stamp, short_stamp)),
        "status": "open",
        **numbers,
    }


def backtest_rule(rule, market, fees, target: float, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Trade the rule from `start` through `end` inclusive. Lots come from the yuan target at the prior close.

    Open interest is known before the open. Same-day volume is not used as a filter, because it is not
    known at 21:00. Days with either leg's prior open interest below MIN_PREV_OI are skipped.
    """
    index = market["close"].index
    rows = []
    days = index[(index >= start) & (index <= end)]
    for day in days:
        asof = previous_session(index, pd.Timestamp(day))
        if asof is None:
            continue
        pred = predict_rule(rule, market, asof, history=None)
        if pred is None:
            continue
        long_p, short_p = pred
        if float(market["hold"].loc[asof, long_p]) < MIN_PREV_OI or float(market["hold"].loc[asof, short_p]) < MIN_PREV_OI:
            continue
        long_px = float(market["close"].loc[asof, long_p])
        short_px = float(market["close"].loc[asof, short_p])
        long_lots = lots_for(long_p, long_px, target)
        short_lots = lots_for(short_p, short_px, target)
        numbers = trade_pnl(
            long_p,
            short_p,
            long_lots,
            short_lots,
            float(market["open"].loc[day, long_p]),
            float(market["close"].loc[day, long_p]),
            float(market["open"].loc[day, short_p]),
            float(market["close"].loc[day, short_p]),
            fees,
        )
        rows.append(
            {
                "date": pd.Timestamp(day).date().isoformat(),
                "long": long_p,
                "long_lots": long_lots,
                "short": short_p,
                "short_lots": short_lots,
                **numbers,
            }
        )
    return pd.DataFrame(rows)


def direction_table(market, signals) -> pd.DataFrame:
    """Among the two metals they actually traded, did they short the one with the higher prior score?"""
    index = market["close"].index
    features = ["cc_1", "oc_1", "settle_1", "cc_5", "cc_10", "rich_20", "on_1"]
    rows = []
    for feature in features:
        lower = higher = ties = 0
        for signal in signals:
            asof = previous_session(index, signal["date"])
            row = None if asof is None else score_row(market, feature, asof)
            if row is None:
                continue
            long_v = float(row[signal["long"]])
            short_v = float(row[signal["short"]])
            if not np.isfinite(long_v) or not np.isfinite(short_v):
                continue
            if abs(long_v - short_v) < 1e-15:
                ties += 1
            elif long_v < short_v:
                lower += 1
            else:
                higher += 1
        decided = lower + higher
        rows.append(
            {
                "feature": feature,
                "long_had_lower_score": lower,
                "long_had_higher_score": higher,
                "ties": ties,
                "reversal_rate": lower / decided if decided else float("nan"),
                "n": decided,
            }
        )
    return pd.DataFrame(rows)


def rank_table(market, signals) -> pd.DataFrame:
    index = market["close"].index
    features = ["cc_1", "oc_1", "settle_1", "cc_5", "cc_10", "rich_20"]
    rows = []
    for signal in signals:
        asof = previous_session(index, signal["date"])
        for feature in features:
            row = None if asof is None else score_row(market, feature, asof)
            if row is None:
                continue
            rows.append(
                {
                    "date": signal["date"].date().isoformat(),
                    "feature": feature,
                    "long_rank": metal_rank(row, signal["long"]),
                    "short_rank": metal_rank(row, signal["short"]),
                    "long_score": float(row[signal["long"]]),
                    "short_score": float(row[signal["short"]]),
                }
            )
    return pd.DataFrame(rows)


def rule_by_name(rules, name: str) -> dict:
    for rule in rules:
        if rule["name"] == name:
            return rule
    raise KeyError(name)


def plot_equity(dates, values, title, path: Path, ylabel="Cumulative net PnL (RMB)") -> None:
    if len(values) == 0:
        return
    fig, ax = plt.subplots(figsize=(8.2, 4.4))
    ax.plot(pd.to_datetime(dates), values, color="#1f4e79", lw=1.6)
    ax.axhline(0, color="#888888", lw=0.8)
    ax.set_title(title)
    ax.set_xlabel("Session date")
    ax.set_ylabel(ylabel)
    ax.grid(True, axis="y", lw=0.4, color="#dddddd")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def plot_hits(summary: pd.DataFrame, path: Path) -> None:
    pre = summary[summary["family"] == "precommitted"].sort_values("exact", ascending=True)
    fig, ax = plt.subplots(figsize=(8.2, 6.2))
    colors = ["#1f4e79" if name == pre.iloc[-1]["rule"] else "#8aa0b8" for name in pre["rule"]]
    ax.barh(pre["rule"], pre["exact"], color=colors)
    ax.axvline(pre["n"].iloc[0] * CHANCE_EXACT, color="#a33b20", lw=0.9, label="Expected if the pair is random (n/30)")
    ax.set_xlabel("Exact pair matches")
    ax.set_ylabel("Rule")
    ax.set_title("Pre-committed rules: how often the pair matches the tape")
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def jsonable(value):
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, (np.floating, float)):
        if not np.isfinite(value):
            return None
        return float(value)
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return str(value)
    if isinstance(value, np.ndarray):
        return jsonable(value.tolist())
    return value


def write_report(ctx: dict) -> None:
    closed = ctx["closed_stats"]
    live = ctx["live"]
    lot = ctx["lots"]
    winner = ctx["winner"]
    wf_stats = ctx["wf_stats"]
    logit = ctx["logit"]
    logit_pos = ctx["logit_pos"]
    oos = ctx["oos_stats"]
    oos_rev = ctx["oos_rev_stats"]
    forecast = ctx["forecast"]
    direction = ctx["direction"]
    proxy = ctx["proxy"]
    signals = ctx["signals"]
    missing = ctx["missing"]
    rank_means = ctx["rank_means"]

    lines = []
    a = lines.append
    handoffs = list(zip(signals, signals[1:]))
    n_h = len(handoffs)
    same_pair = sum(a_["long"] == b["long"] and a_["short"] == b["short"] for a_, b in handoffs)
    same_short = sum(a_["short"] == b["short"] for a_, b in handoffs)
    same_long = sum(a_["long"] == b["long"] for a_, b in handoffs)
    nets = sorted((row["net"] for row in ctx["closed_rows"]), reverse=True)
    top3_share = sum(nets[:3]) / closed["net"] if closed.get("net") else float("nan")

    a("# Intraday base-metal pair")
    a("")
    a("Sixteen signals, 24 November through 15 December 2026, on the SHFE January 2027 contracts. The question is what the book is doing, what those trades made, and whether the next pair is something a price model can call.")
    a("")
    a("## Result")
    a("")
    a(
        "The book is one long leg and one short leg inside copper, aluminum, zinc, lead, nickel and tin, held from the night open to the 15:00 close. "
        f"Lots are not a separate signal: rounding a **{lot['target']:,.0f} yuan** target on the previous close to the nearest lot reproduces **{lot['hits']} of {lot['n']}** legs. "
        f"The {closed['n']} closed sessions made **{rmb(closed['net'])} yuan** net of today's fees and one tick of slippage per fill, "
        f"on about {rmb(closed['avg_margin'])} yuan of margin, with {closed['win_rate']*100:.0f}% of sessions positive. "
        f"The three largest sessions are {top3_share*100:.0f}% of that net."
    )
    a("")
    a(
        "A price model does not name the next pair. Leave-one-out, the rank logit has "
        f"**{logit['exact']} exact hits in {logit['n']}**. "
        f"Walk-forward selection among the pre-committed rules is **{wf_stats['exact']} of {wf_stats['n']}**. "
        f"A random pair would land about {wf_stats['n']/30:.1f} of those {wf_stats['n']}. "
        "The only regularity in the orders themselves is that the book sometimes stands pat: "
        f"the full pair was unchanged on {same_pair} of {n_h} handoffs, and the short leg alone on {same_short} of {n_h}. "
        "Treating that as a guess for the next session is a base rate, not a fit to prices."
    )
    a("")
    a("## What the strategy is")
    a("")
    a("It is a one-session cross-sectional pair inside the SHFE base-metal complex. The universe is copper, aluminum, zinc, lead, nickel and tin, all the 2701 contract. Each signal is one long leg and one short leg. They are opened together at 21:00, which is the start of that trading day, and closed together at 14:55 the same trading day. The hold is the night session plus the next morning, about eighteen hours, including the eight-hour break from 01:00 to 09:00. A Monday date opens on Friday night. Nothing in the file is a flat day: every weekday session in the window has a pair.")
    if missing:
        a("")
        a("Weekday sessions in the window with no signal: " + ", ".join(day.isoformat() for day in missing) + ".")
    a("")
    a("The two legs are sized to about the same yuan exposure, not the same number of lots. Contract size differs (nickel and tin are 1 tonne, the others are 5), and so does the price. Fitting a single yuan target to the 32 legs, the best match is **{target:,.0f} yuan per leg** using the previous session's {field}. That target reproduces **{hits} of {n}** legs. A fixed lot table, using each metal's most common lot, reproduces {mode_hits} of {n}. Observed notional on that price runs from {nmin:,.0f} to {nmax:,.0f} yuan, median {nmed:,.0f}. The 8-versus-9 lot flips on zinc and nickel are the rounding boundary, not a second signal.".format(
        target=lot["target"],
        field="settlement" if lot["field"] == "settle" else "close",
        hits=lot["hits"],
        n=lot["n"],
        mode_hits=lot["mode_hits"],
        nmin=lot["notional_min"],
        nmed=lot["notional_median"],
        nmax=lot["notional_max"],
    ))
    a("")
    a("Modal lots when a metal is used: "
      + ", ".join(f"{product} {lots}" for product, lots in lot["mode_lots"].items())
      + ".")
    a("")
    a("## The tape")
    a("")
    a("| Session | Open (21:00) | Close | Long | Short |")
    a("|---|---|---|---|---|")
    for row in signals:
        a(
            f"| {row['date'].date().isoformat()} | {row['open_at'][5:16]} | {row['close_at'][5:16]} | "
            f"{row['long']} {row['long_lots']} | {row['short']} {row['short_lots']} |"
        )
    a("")
    a(
        "The file repeats this list. Dates agree across copies. "
        f"Across the {n_h} handoffs from one session to the next, the full pair was unchanged {same_pair} times, "
        f"the long leg {same_long} times, and the short leg {same_short} times. "
        "The unchanged pairs are tin/zinc on 7–8 December, lead/copper on 10–11 December, and nickel/copper on 14–15 December. "
        f"A fresh random ordered pair would keep the short leg only about {n_h/6:.1f} times in {n_h} "
        f"(one-sided p {binomtest(same_short, n_h, 1/6, alternative='greater').pvalue:.3f}). "
        "That count is carried by three short streaks, lead, zinc and the current copper short, so it is a description of this fortnight rather than a stable transition probability."
    )
    a("")
    a("How often each metal is a leg, out of 16 sessions:")
    a("")
    a("| Metal | Sessions long | Sessions short |")
    a("|---|---:|---:|")
    for product in PRODUCTS:
        n_long = sum(row["long"] == product for row in signals)
        n_short = sum(row["short"] == product for row in signals)
        a(f"| {product} {NAMES[product]} | {n_long} | {n_short} |")
    a("")
    a("## Backtest of the published signals")
    a("")
    a("Entry is the daily open and exit is the daily close of that session. On these contracts the daily open is the night-session open and the daily close is the 15:00 print, which is the hold the signal describes. Where a 5-minute file still has the night, the first night bar (timestamped 21:05 by Sina) differs from the daily open by a median of "
      f"**{proxy['median_abs_ticks']:.1f} ticks** (max {proxy['max_abs_ticks']:.0f}, {proxy['n']} product-sessions). "
      "That gap is slippage-sized. Replacing the daily open with that night print, on the sessions where both legs have it, changes gross PnL by "
      f"**{rmb(ctx['night_gap'])} yuan**.")
    a("")
    a("Costs, both subtracted in the net column: the current SHFE schedule (open fee plus 平今, because the close is the same trading day), and one tick of adverse slippage on every fill, four fills per pair. The fee snapshot is "
      f"{ctx['fee_updated']}. Margin is today's exchange rate on each leg, summed, with no inter-commodity offset. Fees in yuan move a little with the price on the rate-based products; the formula matches the table's per-lot fee within "
      f"{ctx['fee_gap']:.2f} yuan at the snapshot price.")
    a("")
    a(f"Closed sessions: **{closed['n']}**. The latest signal is still open and is not in these totals.")
    a("")
    a(f"- Gross PnL **{rmb(closed['gross'])} yuan**.")
    a(f"- Fees **{rmb(closed['fee'])}**, one-tick slippage **{rmb(closed['slippage'])}**.")
    a(f"- Net **{rmb(closed['net'])} yuan**, {closed['win_rate']*100:.0f}% of sessions positive, median session {rmb(closed['median_net'])}.")
    a(f"- Average session net {rmb(closed['avg_net'])} on about {rmb(closed['avg_margin'])} yuan of margin ({closed['avg_ret_on_margin']*100:.2f}% of margin per session). Gross notional of the two legs averages {rmb(closed['avg_notional'])} yuan.")
    a(
        f"- Max drawdown of cumulative net {rmb(closed['max_drawdown'])} yuan. "
        f"The three best sessions contribute {top3_share*100:.0f}% of net. "
        f"An annualized Sharpe on {closed['n']} sessions prints as {closed['sharpe']:.1f}. "
        "That is what a short run of mostly green days does to the formula. It is not an expected return."
    )
    a("")
    if live and live.get("status") == "open" and "net" in live:
        a(
            f"Open session {live['date']}: long {live['long']} {live['long_lots']} from {live['long_entry']:.0f}, "
            f"short {live['short']} {live['short_lots']} from {live['short_entry']:.0f}. "
            f"Marked at {live['asof']} to {live['long_mark']:.0f} / {live['short_mark']:.0f}. "
            f"Unrealized gross {rmb(live['gross'])}, net of the same fee and slippage assumptions {rmb(live['net'])}. "
            "This mark uses the first 5-minute night print as the entry because today's daily bar is not closed."
        )
        a("")
    a("Per session, closed trades:")
    a("")
    a("| Session | Pair | Gross | Fee | Slippage | Net | On margin |")
    a("|---|---|---:|---:|---:|---:|---:|")
    for row in ctx["closed_rows"]:
        a(
            f"| {row['date']} | {row['long']} {row['long_lots']} / {row['short']} {row['short_lots']} | "
            f"{rmb(row['gross'])} | {rmb(row['fee'])} | {rmb(row['slippage'])} | {rmb(row['net'])} | "
            f"{row['ret_on_margin']*100:.2f}% |"
        )
    a("")
    a("## Does a price rule generate these signals?")
    a("")
    a("A random ordered pair hits 1 in 30. A random long leg hits 1 in 6. Sixteen sessions can support a simple rule. They cannot support a model with a free pair for every day.")
    a("")
    a("Information timing: the signal for session T is decided before 21:00, after the previous session has closed at 15:00. Every feature below is taken from that previous close. Session T's open is not an input.")
    a("")
    a("### Direction, given the pair they actually traded")
    a("")
    a("This is the easier question. Ignore which two metals were chosen. Ask only whether the long leg was the weaker of those two on the prior score. A coin flip is 50%.")
    a("")
    a("| Prior score | Long was weaker | Long was stronger | One-sided p of the larger side |")
    a("|---|---:|---:|---:|")
    for _, row in direction.iterrows():
        weaker = int(row["long_had_lower_score"])
        stronger = int(row["long_had_higher_score"])
        n_dir = int(row["n"])
        side = max(weaker, stronger)
        side_p = float(binomtest(side, n_dir, 0.5, alternative="greater").pvalue) if n_dir else float("nan")
        a(f"| {row['feature']} | {weaker} / {n_dir} | {stronger} / {n_dir} | {side_p:.3f} |")
    a("")
    def _side(feature: str) -> tuple[int, int, int]:
        row = direction.loc[direction["feature"] == feature].iloc[0]
        return int(row["long_had_lower_score"]), int(row["long_had_higher_score"]), int(row["n"])

    cc10_w, cc10_s, cc10_n = _side("cc_10")
    cc1_w, cc1_s, cc1_n = _side("cc_1")
    a(
        f"The two largest gaps, before any penalty for looking at seven scores: "
        f"on the 10-day close-to-close return the long leg was the weaker of the two on {cc10_w} of {cc10_n} days, "
        f"and on the 1-day return the long leg was the stronger of the two on {cc1_s} of {cc1_n}. "
        "The same 10-day reversal written as an extreme-pair rule (long the worst of the six, short the best) is `rev_cc_10` in the table below. "
        "Mean ranks stay near 3.5, which is what a randomly chosen leg scores. "
        "The tilt, if it is one, sits inside a pair that was not the cross-sectional tail. It does not name the two metals."
    )
    a("")
    a("Ranks of the chosen legs, 1 = highest prior score of the six, 6 = lowest. A reversal book longs a high rank number and shorts a low one. The average of a random leg is 3.5.")
    a("")
    a("| Prior score | Mean rank of the long | Mean rank of the short |")
    a("|---|---:|---:|")
    for feature, means in rank_means.items():
        a(f"| {feature} | {means['long']:.2f} | {means['short']:.2f} |")
    a("")
    a("### Pre-committed rules")
    a("")
    a("These rules were written down as the plausible mechanical versions of this book: one-day and multi-day momentum or reversal on the close, the settlement and the session move; a 20-day rich/cheap score against the other five; the single most stretched pairwise log-ratio; and three path rules (repeat yesterday, flip yesterday, keep the pair only if it made money). The path rules need a previous signal, so they are scored on 15 sessions. The price rules are scored on all 16.")
    a("")
    a("| Rule | Exact pairs | Exact rate | Long leg | Same two metals, either way | Exact-match p |")
    a("|---|---:|---:|---:|---:|---:|")
    for _, row in ctx["pre_table"].iterrows():
        a(
            f"| {row['rule']} | {int(row['exact'])} / {int(row['n'])} | {pct(row['exact_rate'])} | "
            f"{int(row['long'])} / {int(row['n'])} | {int(row['unordered'])} / {int(row['n'])} | {row['exact_p']:.3f} |"
        )
    a("")
    a(
        f"Best on the tape: **{winner['rule']}**, {int(winner['exact'])} of {int(winner['n'])} exact. "
        f"One-sided binomial p against a 1-in-30 baseline is {winner['exact_p']:.4f}. "
        f"There are {ctx['n_pre']} pre-committed rules, so a Bonferroni cut is {min(1.0, winner['exact_p'] * ctx['n_pre']):.3f}. "
        "That correction is the right scale for 'we searched this list and kept the winner.'"
    )
    a("")
    a("### Walk-forward, which is the number that matters for a forecast")
    a("")
    a(
        f"From session {MIN_WALK + 1} onward, the rule used to predict that session is the pre-committed rule with the most exact hits on the earlier sessions only. "
        f"Tie break is the long-leg hits, then the rule name. This produces **{wf_stats['exact']} of {wf_stats['n']}** "
        f"({pct(wf_stats['exact_rate'])}, binomial p {wf_stats['exact_p']:.3f}) and {wf_stats['long']} long-leg hits. "
        "In-sample fit of the winner is not this number. A rule that only works on the days used to crown it does not show up here."
    )
    a("")
    a("| Session | Rule chosen from the past | Predicted | Actual | Hit |")
    a("|---|---|---|---|---|")
    for _, row in ctx["wf"].iterrows():
        pred = f"{row['pred_long']} / {row['pred_short']}" if isinstance(row["pred_long"], str) else "—"
        a(
            f"| {row['date']} | {row['chosen_rule']} | {pred} | {row['actual_long']} / {row['actual_short']} | "
            f"{'yes' if row['exact'] else 'no'} |"
        )
    a("")
    a("### Rank logit")
    a("")
    a(
        "The model is a Bradley-Terry ranking. Each metal has a utility linear in its cross-sectional z-scores, "
        f"features {', '.join(LOGIT_FEATURES)}, L2 penalty {LOGIT_L2:g} fixed in advance. "
        "The probability of an ordered pair is proportional to exp(utility of the long minus utility of the short). "
        "The mode is always an extreme pair of that utility. Coefficients below are the full-sample fit. "
        "A positive coefficient means a higher score raises the chance of being the long leg, which is momentum in that feature. "
        "A negative coefficient is reversal."
    )
    a("")
    a("| Feature | Coefficient | Reading |")
    a("|---|---:|---|")
    for name, beta in zip(LOGIT_FEATURES, logit["beta"]):
        reading = "momentum" if beta > 0.15 else "reversal" if beta < -0.15 else "near zero"
        a(f"| {name} | {beta:.2f} | {reading} |")
    coef = dict(zip(LOGIT_FEATURES, logit["beta"]))
    if coef.get("cc_1", 0) > 0 and coef.get("cc_10", 0) < 0:
        a("")
        a(
            "Those two signs match the within-pair counts: positive on the 1-day return, negative on the 10-day return. "
            "The model sees the same tilt. Leave-one-out still does not name the pair, because a tilt inside the chosen pair is not a rule for which pair gets chosen."
        )
    a("")
    a(
        f"Leave-one-out, refitting without that session: **{logit['exact']} exact hits in {logit['n']}** "
        f"({pct(logit['exact']/logit['n'])}), long leg {logit['long']} of {logit['n']}, "
        f"unordered pair {logit['unordered']} of {logit['n']}. "
        f"Chance would put about {logit['n'] / 30:.2f} exact hits in {logit['n']} tries."
    )
    a("")
    a(
        f"Adding prior open-interest change and a 20-day volume ratio, same penalty, leave-one-out exact hits "
        f"**{logit_pos['exact']} of {logit_pos['n']}**. Positioning does not improve the price model on this tape."
    )
    a("")
    a("### Wider search")
    a("")
    a(
        f"A larger grid ({ctx['n_explore']} rules: other lookbacks, the overnight gap, 5-day minus 1-day, other rich/cheap windows, other pair z-score windows) "
        f"is a search, not a second pre-committed test. Its best in-sample exact count is **{ctx['explore_best']['exact']} of {ctx['explore_best']['n']}** "
        f"on `{ctx['explore_best']['rule']}` (p {ctx['explore_best']['exact_p']:.4f} before any penalty for the size of the grid). "
        "That winner is not used for the forecast. With a grid this wide, the in-sample maximum is expected to move up even when nothing is there."
    )
    a("")
    a("## Does the one-day reversal make money before this tape?")
    a("")
    a(
        "Pair selection on these 16 labels is weak, so this is not 'the strategy's historical edge.' "
        "It is the economic record of the simplest pre-specified cousin: long yesterday's worst close-to-close return and short yesterday's best (`rev_cc_1`), "
        "sized to the same yuan target, from the first liquid 2701 session with 20 days of history through the day before the tape. "
        f"Prior open interest had to be at least {MIN_PREV_OI:,.0f} lots on both legs. "
        f"That window is {oos_rev['start']} to {oos_rev['end']}, **{oos_rev['n']} sessions**."
    )
    a("")
    a(f"- Net **{rmb(oos_rev['net'])} yuan**, gross {rmb(oos_rev['gross'])}, fees {rmb(oos_rev['fee'])}, slippage {rmb(oos_rev['slippage'])}.")
    a(f"- Win rate {oos_rev['win_rate']*100:.0f}%, average session {rmb(oos_rev['avg_net'])}, max drawdown {rmb(oos_rev['max_drawdown'])}, Sharpe {oos_rev['sharpe']:.2f}.")
    a(f"- Average return on summed single-leg margin {oos_rev['avg_ret_on_margin']*100:.3f}% per session.")
    months = oos_rev.get("by_month") or {}
    if months:
        month_txt = ", ".join(f"{month} {count}" for month, count in sorted(months.items()))
        a("")
        a(
            "The window is thin because the filter is on the two legs the rule actually picks. "
            f"Lead and tin 2701 open interest was a few hundred lots through the summer and only cleared {MIN_PREV_OI:,.0f} in mid-October, "
            f"zinc in September, nickel in August. Sessions by month: {month_txt}. "
            f"A drawdown of {rmb(oos_rev['max_drawdown'])} against a gain of {rmb(oos_rev['net'])} on {oos_rev['n']} sessions is not an established edge."
        )
    a("")
    if winner["rule"] != "rev_cc_1" and oos.get("n"):
        a(
            f"The in-sample label-winner `{winner['rule']}` over the same style of window ({oos['start']} to {oos['end']}, {oos['n']} sessions) "
            f"nets **{rmb(oos['net'])} yuan**, Sharpe {oos['sharpe']:.2f}. "
            "That rule was chosen because it matched these 16 labels, so this earlier PnL is a check, not a clean out-of-sample trial. "
            "The one-day reversal number above was specified without looking at which rule won."
        )
        a("")
    elif str(winner["kind"]) == "path":
        a(
            f"The label-count winner is `{winner['rule']}`, which repeats the previous order. "
            "It is not a price rule, so there is no pre-tape backtest of it. The one-day reversal above is the pre-specified price cousin."
        )
        a("")
    a("## The next signal")
    a("")
    a(
        "No price model in this study has a leave-one-out or walk-forward record that names the pair. "
        "What follows is the output of the rules anyway, so the cross-section and the repeat-guess are on the page, "
        "and the hit rates above are the part to use."
    )
    a("")
    a(forecast["prose"])
    a("")
    a(
        f"Walk-forward, that selection procedure hit {wf_stats['exact']} of {wf_stats['n']} published sessions. "
        f"Its call on the latest published session, made without that session's label: {forecast['last_wf']}. "
        f"Actual was {forecast['last_actual']}."
    )
    a("")
    a("Cross-section at the snapshot. These are the inputs. A reversal rule longs the low score and shorts the high score. On the historical tape, doing that with these columns did not recover the pairs.")
    a("")
    a("| Metal | Close-to-close into the snapshot | Session open-to-last | 5-day close-to-close | 20-day rich/cheap |")
    a("|---|---:|---:|---:|---:|")
    for product in PRODUCTS:
        a(
            f"| {product} | {pct(forecast['scores']['cc_1'][product])} | {pct(forecast['scores']['oc_1'][product])} | "
            f"{pct(forecast['scores']['cc_5'][product])} | {forecast['scores']['rich_20'][product]:+.2f} |"
        )
    a("")
    a(
        f"Rank-logit mode on the same snapshot, full-sample coefficients: **long {forecast['logit']['long']} / short {forecast['logit']['short']}**. "
        "Leave-one-out on the historical tape is the accuracy to attach to this, not the sharpness of the probabilities. "
        "The fitted distribution is over-confident at this sample size. Top five pairs by that distribution:"
    )
    a("")
    a("| Rank | Pair | Fitted probability |")
    a("|---:|---|---:|")
    for i, pair in enumerate(forecast["logit_top"], start=1):
        a(f"| {i} | long {pair['long']} / short {pair['short']} | {pct(pair['prob'])} |")
    a("")
    a(
        "Lots on the repeat-guess use the fitted yuan target and the snapshot price. "
        "A move into the 15:00 close can change a leg by one lot when the price sits on a rounding boundary. "
        "Re-run this script after the close. It replaces the proxy with the daily bar and, once that bar exists, folds the session into the closed backtest."
    )
    a("")
    a("## Limits")
    a("")
    a(
        "Sixteen decisions by one book can confirm a simple sizing rule, which this tape does, and can reject a loud price rule, which this tape also does. "
        "They cannot separate a weak tilt from noise. "
        "Inventory, smelter news, or a single-name headline would produce pairs that are not the previous day's extremes, and none of those inputs are in the file. "
        "The backtest charges today's fee schedule and one tick per fill. It does not charge a missed night auction or a day when 2701 is the wrong month. "
        "The open position's mark uses the first 5-minute night print, which sits about two ticks off the daily open on the sessions where both exist."
    )
    a("")
    a("## How to re-run")
    a("")
    a("```")
    a("python analyze_strategy.py")
    a("```")
    a("")
    a("Cached bars and the fee table are in `data/`. Tables and figures are in `output/`. This file is rewritten each run.")
    a("")
    a("Stack: pandas, numpy, scipy, matplotlib, akshare. Prices are Sina daily and 5-minute bars. Fees are `futures_fees_info`. The trading calendar is `signal_rules.py` in the parent project, the same one the executor uses.")
    (ROOT / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def forecast_block(rules, summary, wf, logit, market, minute_info, signals, lot) -> dict:
    """Point forecast for the next session after the snapshot, plus the honest call on the last published day."""
    winner_name = best_precommitted(summary)["rule"]
    winner = rule_by_name(rules, winner_name)
    asof = pd.Timestamp(market["close"].index.max())
    trade_date = next_session(asof)
    pred = predict_rule(winner, market, asof, history=signals)
    # Walk-forward rule using every published label, which is the live selection rule.
    # `winner` is that rule when the family sort matches the walk-forward tie break.
    # Recompute it explicitly so the forecast uses the same ordering as walk_forward.
    pre = [rule for rule in rules if rule["family"] == "precommitted"]
    index = market["close"].index
    # Features for a published signal must come from the completed daily history.
    # The provisional row, if present, is only for the forward call.
    ranking = []
    for rule in pre:
        per_day = []
        history = []
        for earlier in signals:
            # Previous completed session strictly before the signal, ignoring a provisional row dated on/after it.
            prior = index[(index < earlier["date"]) & (index <= pd.Timestamp(minute_info["complete_through"]))]
            if len(prior) == 0:
                continue
            asof_i = pd.Timestamp(prior[-1])
            got = predict_rule(rule, market, asof_i, history)
            history.append(earlier)
            if got is None:
                continue
            per_day.append(
                {
                    "pred_long": got[0],
                    "pred_short": got[1],
                    "exact": got == (earlier["long"], earlier["short"]),
                    "long_hit": got[0] == earlier["long"],
                    "short_hit": got[1] == earlier["short"],
                    "unordered": {got[0], got[1]} == {earlier["long"], earlier["short"]},
                }
            )
        stats = evaluate_predictions(per_day)
        ranking.append((stats["exact"], stats.get("long", 0), -pre.index(rule), rule))
    ranking.sort(reverse=True)
    chosen = ranking[0][3]
    pred = predict_rule(chosen, market, asof, history=signals)
    long_p, short_p = pred
    long_px = float(market["close"].loc[asof, long_p])
    short_px = float(market["close"].loc[asof, short_p])
    long_lots = lots_for(long_p, long_px, lot["target"])
    short_lots = lots_for(short_p, short_px, lot["target"])
    provisional = bool(minute_info.get("appended"))
    scores = {}
    for feature in ("cc_1", "oc_1", "cc_5", "rich_20"):
        row = market[feature].loc[asof]
        scores[feature] = {product: float(row[product]) for product in PRODUCTS}
    utility = feature_matrix_asof(market, asof, LOGIT_FEATURES) @ logit["beta"]
    mode = pick_extremes(pd.Series(utility, index=list(PRODUCTS)), "mom")
    top = utilities_to_pairs(utility, limit=5)
    last_wf = "not enough history"
    if len(wf):
        last = wf.iloc[-1]
        last_wf = (
            f"{last['date']}: {last['chosen_rule']} called long {last['pred_long']} / short {last['pred_short']} "
            f"({'hit' if last['exact'] else 'miss'})"
        )
    last_actual = f"long {signals[-1]['long']} {signals[-1]['long_lots']} / short {signals[-1]['short']} {signals[-1]['short_lots']}"
    if provisional:
        when = (
            f"The daily file is complete through {minute_info['complete_through']}. "
            f"The snapshot treats {minute_info['session']} as a finished session using the latest 5-minute trade at {minute_info['asof_clock']}, "
            f"and the night print as that session's open. The signal this prices is **{trade_date.date().isoformat()}**, "
            f"which opens at 21:00 on {asof.date().isoformat()} after the cash close. Until 15:00 the scores can still move."
        )
    else:
        when = (
            f"The latest completed session in the daily file is {asof.date().isoformat()}. "
            f"The signal this prices is **{trade_date.date().isoformat()}**."
        )
    prose = (
        f"{when} Fitting the pre-committed list on all {len(signals)} labels selects `{chosen['name']}` "
        f"({ranking[0][0]} exact in-sample). Its output for {trade_date.date().isoformat()} is "
        f"long {long_p} {long_lots} ({NAMES[long_p]}) / short {short_p} {short_lots} ({NAMES[short_p]}), "
        f"sized at {lot['target']:,.0f} yuan a leg on the snapshot price "
        f"({long_p} {long_px:.0f}, {short_p} {short_px:.0f})."
    )
    return {
        "prose": prose,
        "trade_date": trade_date.date().isoformat(),
        "rule": chosen["name"],
        "long": long_p,
        "long_lots": long_lots,
        "short": short_p,
        "short_lots": short_lots,
        "long_price": long_px,
        "short_price": short_px,
        "provisional": provisional,
        "scores": scores,
        "logit": {"long": mode[0], "short": mode[1]},
        "logit_top": top,
        "last_wf": last_wf,
        "last_actual": last_actual,
        "asof": asof.date().isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtest and model the intraday base-metal signals.")
    parser.add_argument("--offline", action="store_true", help="use data/ and do not refresh from Sina")
    args = parser.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    signals = parse_signals(ROOT / "signals.txt")
    missing = missing_sessions(signals)
    log(f"{len(signals)} unique signals, {signals[0]['date'].date()} .. {signals[-1]['date'].date()}")
    if missing:
        log("missing weekday sessions: " + ", ".join(day.isoformat() for day in missing))

    daily = load_daily(args.offline)
    fees = load_fees(args.offline)
    minute = load_minute(args.offline)
    market = build_market(daily)
    attach_extra_features(market)
    log(f"aligned sessions {market['close'].index.min().date()} .. {market['close'].index.max().date()} ({len(market['close'])})")

    proxy = open_proxy_check(market, minute)
    proxy.to_csv(OUT / "open_proxy_check.csv", index=False)
    proxy_stats = {
        "n": int(len(proxy)),
        "median_abs_ticks": float(proxy["ticks"].abs().median()) if len(proxy) else float("nan"),
        "max_abs_ticks": float(proxy["ticks"].abs().max()) if len(proxy) else float("nan"),
    }
    log(f"open proxy median abs ticks {proxy_stats['median_abs_ticks']:.2f} over {proxy_stats['n']} checks")

    closed, live = backtest_signals(signals, market, fees, minute)
    closed.to_csv(OUT / "backtest_closed.csv", index=False)
    if live:
        pd.DataFrame([live]).to_csv(OUT / "backtest_open.csv", index=False)
    closed_stats = summarize_pnl(closed)
    night_vals = closed["gross_at_night_print"].dropna()
    if len(night_vals):
        night_gap = float(night_vals.sum() - closed.loc[night_vals.index, "gross"].sum())
    else:
        night_gap = 0.0
    log(f"closed net {closed_stats['net']:.0f} on {closed_stats['n']} sessions; night-print gross gap {night_gap:.0f}")

    lot = fit_lot_model(signals, market)
    log(f"lot target {lot['target']} on {lot['field']}: {lot['hits']}/{lot['n']} (mode table {lot['mode_hits']}/{lot['n']})")

    direction = direction_table(market, signals)
    direction.to_csv(OUT / "direction_tests.csv", index=False)
    ranks = rank_table(market, signals)
    ranks.to_csv(OUT / "ranks.csv", index=False)
    rank_means = {}
    for feature, part in ranks.groupby("feature"):
        rank_means[feature] = {"long": float(part["long_rank"].mean()), "short": float(part["short_rank"].mean())}

    rules = build_rules()
    summary, detail = score_rules(rules, market, signals)
    summary.to_csv(OUT / "rule_search.csv", index=False)
    detail.to_csv(OUT / "rule_predictions.csv", index=False)
    winner = best_precommitted(summary)
    log(f"best precommitted {winner['rule']} exact {int(winner['exact'])}/{int(winner['n'])} p {winner['exact_p']:.4f}")

    wf = walk_forward(rules, market, signals)
    wf.to_csv(OUT / "walkforward.csv", index=False)
    wf_stats = evaluate_predictions(
        [
            {
                "pred_long": row.pred_long,
                "pred_short": row.pred_short,
                "exact": bool(row.exact),
                "long_hit": bool(row.long_hit),
                "short_hit": bool(row.pred_short == row.actual_short) if isinstance(row.pred_short, str) else False,
                "unordered": bool(row.unordered),
            }
            for row in wf.itertuples(index=False)
        ]
    )
    log(f"walk-forward exact {wf_stats['exact']}/{wf_stats['n']}")

    logit = run_logit(market, signals, LOGIT_FEATURES)
    logit["loo"].to_csv(OUT / "logit_loo.csv", index=False)
    logit_pos = run_logit(market, signals, LOGIT_POS_FEATURES)
    logit_pos["loo"].to_csv(OUT / "logit_positioning_loo.csv", index=False)
    pd.DataFrame({"feature": list(LOGIT_FEATURES), "beta": logit["beta"]}).to_csv(OUT / "logit_coefficients.csv", index=False)
    log(f"logit LOO {logit['exact']}/{logit['n']}  positioning {logit_pos['exact']}/{logit_pos['n']}")
    log("coefficients " + ", ".join(f"{n}={b:.2f}" for n, b in zip(LOGIT_FEATURES, logit["beta"])))

    # Economic backtests use completed sessions only. Slice before any provisional row is appended.
    ready_at = market["close"].index[LOOKBACK_READY]
    first_signal = signals[0]["date"]
    last_closed = pd.Timestamp(closed["date"].iloc[-1]) if len(closed) else first_signal - pd.Timedelta(days=1)
    pre_end = previous_session(market["close"].index, first_signal)
    oos_rev = backtest_rule(rule_by_name(rules, "rev_cc_1"), market, fees, lot["target"], ready_at, pre_end)
    oos_win = backtest_rule(rule_by_name(rules, winner["rule"]), market, fees, lot["target"], ready_at, pre_end)
    oos_rev.to_csv(OUT / "rule_rev_cc_1_before_tape.csv", index=False)
    winner_path = OUT / "rule_winner_before_tape.csv"
    if len(oos_win):
        oos_win.to_csv(winner_path, index=False)
    elif winner_path.exists():
        winner_path.unlink()
    oos_rev_stats = summarize_pnl(oos_rev)
    oos_stats = summarize_pnl(oos_win)
    oos_rev_stats["start"] = oos_rev["date"].iloc[0] if len(oos_rev) else ""
    oos_rev_stats["end"] = oos_rev["date"].iloc[-1] if len(oos_rev) else ""
    oos_rev_stats["by_month"] = (
        oos_rev.groupby(oos_rev["date"].str.slice(0, 7)).size().astype(int).to_dict() if len(oos_rev) else {}
    )
    oos_stats["start"] = oos_win["date"].iloc[0] if len(oos_win) else ""
    oos_stats["end"] = oos_win["date"].iloc[-1] if len(oos_win) else ""
    log(f"rev_cc_1 before tape net {oos_rev_stats['net']:.0f} on {oos_rev_stats['n']} sessions")

    # Forecast uses a provisional today. Rebuild features on a copy so the closed-trade numbers stay put.
    forecast_market = {key: frame.copy() for key, frame in market.items()}
    _last, _session, minute_info = append_provisional_session(forecast_market, minute)
    if minute_info.get("appended"):
        rebuild_features(forecast_market)
        log(f"provisional session {minute_info['session']} as of {minute_info['asof_clock']}")
    forecast = forecast_block(rules, summary, wf, logit, forecast_market, minute_info, signals, lot)
    log(
        f"forecast {forecast['trade_date']} via {forecast['rule']}: "
        f"long {forecast['long']} {forecast['long_lots']} / short {forecast['short']} {forecast['short_lots']}"
    )

    plot_equity(
        closed["date"],
        closed["net"].cumsum(),
        "Published signals, cumulative net PnL",
        OUT / "equity_signals.png",
    )
    if len(oos_rev):
        plot_equity(
            oos_rev["date"],
            oos_rev["net"].cumsum(),
            "Long yesterday's worst metal, short yesterday's best, before this tape",
            OUT / "equity_rev_cc_1_before_tape.png",
        )
    plot_hits(summary, OUT / "rule_hits.png")

    explore = summary[summary["family"] == "exploratory"].sort_values(["exact", "long"], ascending=False)
    pre_table = summary[summary["family"] == "precommitted"].sort_values(["exact", "long", "rule"], ascending=[False, False, True])
    fee_updated = next((info["updated"] for info in fees.values() if info.get("updated")), "unavailable")
    fee_gap = max((abs(info["fee_formula_gap"]) for info in fees.values()), default=float("nan"))

    signal_rows = []
    index = market["close"].index
    for row in signals:
        asof = previous_session(index, row["date"])
        copied = dict(row)
        copied["date"] = row["date"].date().isoformat()
        if asof is not None:
            for side in ("long", "short"):
                product = row[side]
                copied[f"{side}_prev_close"] = float(market["close"].loc[asof, product])
                copied[f"{side}_notional"] = row[side + "_lots"] * copied[f"{side}_prev_close"] * MULT[product]
        signal_rows.append(copied)
    pd.DataFrame(signal_rows).to_csv(OUT / "signals.csv", index=False)

    ctx = {
        "signals": signals,
        "missing": missing,
        "closed_stats": closed_stats,
        "closed_rows": closed.to_dict(orient="records"),
        "live": live,
        "lots": lot,
        "winner": winner,
        "wf": wf,
        "wf_stats": wf_stats,
        "logit": logit,
        "logit_pos": logit_pos,
        "oos_stats": oos_stats,
        "oos_rev_stats": oos_rev_stats,
        "forecast": forecast,
        "direction": direction,
        "proxy": proxy_stats,
        "night_gap": night_gap,
        "rank_means": rank_means,
        "pre_table": pre_table,
        "n_pre": int((summary["family"] == "precommitted").sum()),
        "n_explore": int((summary["family"] == "exploratory").sum()),
        "explore_best": explore.iloc[0].to_dict() if len(explore) else {"exact": 0, "n": 0, "rule": "", "exact_p": 1},
        "fee_updated": fee_updated,
        "fee_gap": fee_gap,
    }
    write_report(ctx)

    summary_payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "signals": signal_rows,
        "closed_stats": closed_stats,
        "closed": ctx["closed_rows"],
        "live": live,
        "lots": lot,
        "proxy": proxy_stats,
        "night_gap": night_gap,
        "direction": direction.to_dict(orient="records"),
        "rank_means": rank_means,
        "precommitted": pre_table.to_dict(orient="records"),
        "explore_best": ctx["explore_best"],
        "walkforward": wf.to_dict(orient="records"),
        "wf_stats": wf_stats,
        "logit": {
            "features": logit["features"],
            "beta": logit["beta"],
            "exact": logit["exact"],
            "n": logit["n"],
            "long": logit["long"],
            "loo": logit["loo"].to_dict(orient="records"),
        },
        "logit_positioning_exact": logit_pos["exact"],
        "oos_rev_cc_1": oos_rev_stats,
        "oos_winner": oos_stats,
        "forecast": forecast,
        "equity_signals": list(zip(closed["date"].tolist(), closed["net"].cumsum().tolist())),
        "equity_rev": list(zip(oos_rev["date"].tolist(), oos_rev["net"].cumsum().tolist())) if len(oos_rev) else [],
    }
    (OUT / "summary.json").write_text(json.dumps(jsonable(summary_payload), ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"wrote {ROOT / 'REPORT.md'}")


if __name__ == "__main__":
    main()
