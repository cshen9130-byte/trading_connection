# -*- coding: utf-8 -*-
"""Score the guessed factors against the published long/short pairs.

Every feature is taken from the previous session's close, or from a figure
published after that close and before the 21:00 open. The signal date's own
night session is not an input.

    python analyze_factors.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
FACTOR = DATA / "factors"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
CONTRACT = {p: p + "2701" for p in PRODUCTS}
NEXT = {p: p + "2702" for p in PRODUCTS}
SPOT_NAME = {
    "\u94dc": "CU",
    "\u94dd": "AL",
    "\u950c": "ZN",
    "\u94c5": "PB",
    "\u954d": "NI",
    "\u9521": "SN",
}
OPTION_NAME = {
    "CU": "\u94dc\u671f\u6743",
    "AL": "\u94dd\u671f\u6743",
    "ZN": "\u950c\u671f\u6743",
    "PB": "\u94c5\u671f\u6743",
    "NI": "\u954d\u671f\u6743",
    "SN": "\u9521\u671f\u6743",
}
CHANCE_EXACT = 1.0 / 30.0
CHANCE_LEG = 1.0 / 6.0


def load_signals() -> list[dict]:
    found = signal_rules.parse_signals((ROOT / "signals.txt").read_text(encoding="utf-8"))
    by_date: dict[str, dict] = {}
    for item in found:
        key = (item["long"]["product"], item["short"]["product"])
        previous = by_date.get(item["trade_date"])
        if previous is None:
            by_date[item["trade_date"]] = {
                "date": pd.Timestamp(item["trade_date"]),
                "long": item["long"]["product"],
                "short": item["short"]["product"],
            }
        elif (previous["long"], previous["short"]) != key:
            raise ValueError(f"{item['trade_date']} recorded twice with different legs")
    return [by_date[k] for k in sorted(by_date)]


def cached_csv(path: Path, fetch) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path)
    last = None
    for attempt in range(3):
        try:
            frame = fetch()
            path.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(path, index=False)
            return frame
        except Exception as exc:
            last = exc
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"{path.name}: {last}")


def load_daily(symbol: str) -> pd.DataFrame:
    import akshare as ak

    path = DATA / f"{symbol}_daily.csv"
    # 2701 files were refreshed on the last run. Refresh only if the last bar is stale.
    raw = pd.read_csv(path) if path.exists() else None
    if raw is None or str(raw["date"].iloc[-1]) < "2026-12-18":
        raw = ak.futures_zh_daily_sina(symbol=symbol)
        raw.to_csv(path, index=False)
    frame = raw.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ("open", "high", "low", "close", "settle"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.dropna(subset=["date", "close"]).sort_values("date").drop_duplicates("date").set_index("date")


def load_minute(product: str) -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{product}2701_5m.csv")
    frame["datetime"] = pd.to_datetime(frame["datetime"])
    return frame.set_index("datetime").sort_index()


def load_spot(dates: list[pd.Timestamp]) -> pd.DataFrame:
    import akshare as ak

    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        path = FACTOR / f"spot_{stamp}.csv"
        raw = cached_csv(path, lambda s=stamp: ak.futures_spot_price_previous(date=s))
        name_col = "\u5546\u54c1"
        spot_col = "\u73b0\u8d27\u4ef7\u683c"
        for _, row in raw.iterrows():
            product = SPOT_NAME.get(str(row[name_col]).strip())
            if product is None:
                continue
            rows.append({"date": day, "product": product, "spot": float(row[spot_col])})
        print(f"spot {stamp}")
    return pd.DataFrame(rows)


def load_inventory() -> pd.DataFrame:
    import akshare as ak

    rows = []
    for product in PRODUCTS:
        path = FACTOR / f"inventory_{product}.csv"
        raw = cached_csv(path, lambda p=product: ak.futures_inventory_em(symbol=p.lower()))
        raw = raw.rename(columns={"\u65e5\u671f": "date", "\u5e93\u5b58": "inventory"})
        raw["date"] = pd.to_datetime(raw["date"])
        raw["inventory"] = pd.to_numeric(raw["inventory"], errors="coerce")
        raw["product"] = product
        rows.append(raw[["date", "product", "inventory"]])
        print(f"inventory {product} {raw['date'].min().date()} .. {raw['date'].max().date()}")
    return pd.concat(rows, ignore_index=True)


def load_iv(dates: list[pd.Timestamp]) -> pd.DataFrame:
    import akshare as ak

    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        for product in PRODUCTS:
            path = FACTOR / f"iv_{product}_{stamp}.csv"
            raw = cached_csv(
                path,
                lambda p=product, s=stamp: ak.option_vol_shfe(symbol=OPTION_NAME[p], trade_date=s),
            )
            series = product.lower() + "2701"
            hit = raw.loc[raw.iloc[:, 0].astype(str).str.strip() == series]
            iv = float(pd.to_numeric(hit.iloc[0, -1], errors="coerce")) if len(hit) else float("nan")
            rows.append({"date": day, "product": product, "iv": iv})
        print(f"iv {stamp}")
    return pd.DataFrame(rows)


def rsi(close: pd.Series, window: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(window).mean()
    loss = (-delta.clip(upper=0)).rolling(window).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100.0 - 100.0 / (1.0 + rs)


def bar_close(frame: pd.DataFrame, ts: pd.Timestamp) -> float:
    if ts not in frame.index:
        return float("nan")
    return float(frame.loc[ts, "close"])


def session_slice(frame: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    start = day - pd.Timedelta(days=1)
    # Night of this trading day can start on the previous calendar evening, including Friday for Monday.
    piece = frame.loc[(frame.index > start) & (frame.index <= day + pd.Timedelta(hours=15))]
    return piece


def build_features(signals, daily, nxt, minute, spot, inventory, iv) -> tuple[pd.DataFrame, list[pd.Timestamp]]:
    index = daily["CU"].index
    for product in PRODUCTS:
        index = index.intersection(daily[product].index)
    close = pd.DataFrame({p: daily[p]["close"].reindex(index) for p in PRODUCTS})
    opened = pd.DataFrame({p: daily[p]["open"].reindex(index) for p in PRODUCTS})
    settle = pd.DataFrame({p: daily[p]["settle"].reindex(index) for p in PRODUCTS})
    high = pd.DataFrame({p: daily[p]["high"].reindex(index) for p in PRODUCTS})
    low = pd.DataFrame({p: daily[p]["low"].reindex(index) for p in PRODUCTS})
    far = pd.DataFrame({p: nxt[p]["close"].reindex(index) for p in PRODUCTS})
    gap = opened / close.shift(1) - 1.0
    spot_px = spot.pivot(index="date", columns="product", values="spot").reindex(index)
    inv = inventory.pivot(index="date", columns="product", values="inventory").sort_index()
    iv_px = iv.pivot(index="date", columns="product", values="iv").sort_index()

    rows = []
    asofs = []
    for sig in signals:
        day = sig["date"]
        if day not in index:
            continue
        loc = index.get_loc(day)
        if loc < 21:
            continue
        asof = index[loc - 1]
        asofs.append(asof)
        for product in PRODUCTS:
            hist = close[product].loc[:asof]
            ret = hist.pct_change()
            m5 = minute[product]
            day_bars = m5.loc[(m5.index.normalize() == asof) & (m5.index.hour >= 9) & (m5.index.hour <= 15)]
            # Previous session including its night, for a one-day realized vol.
            night_start = asof - pd.Timedelta(days=4)
            sess = m5.loc[(m5.index >= night_start) & (m5.index <= asof + pd.Timedelta(hours=15))]
            sess = sess.iloc[-80:] if len(sess) else sess
            px_1500 = bar_close(m5, asof + pd.Timedelta(hours=15))
            px_1455 = bar_close(m5, asof + pd.Timedelta(hours=14, minutes=55))
            px_1445 = bar_close(m5, asof + pd.Timedelta(hours=14, minutes=45))
            px_1400 = bar_close(m5, asof + pd.Timedelta(hours=14))
            px_1100 = bar_close(m5, asof + pd.Timedelta(hours=11))
            inv_hist = inv[product].loc[:asof].dropna() if product in inv.columns else pd.Series(dtype=float)
            iv_hist = iv_px[product].loc[:asof].dropna() if product in iv_px.columns else pd.Series(dtype=float)
            spot_now = float(spot_px.loc[asof, product]) if asof in spot_px.index else float("nan")
            settle_now = float(settle.loc[asof, product])
            ma20 = float(hist.iloc[-20:].mean())
            hi20 = float(high[product].loc[:asof].iloc[-20:].max())
            lo20 = float(low[product].loc[:asof].iloc[-20:].min())
            slope = float("nan")
            if len(day_bars) >= 6:
                y = day_bars["close"].to_numpy(dtype=float)
                x = np.arange(len(y), dtype=float)
                slope = float(np.polyfit(x, y, 1)[0] / np.mean(y))
            vol_1h = float(day_bars["close"].pct_change().iloc[-12:].std(ddof=1)) if len(day_bars) >= 13 else float("nan")
            vol_day = float(day_bars["close"].pct_change().std(ddof=1)) if len(day_bars) >= 8 else float("nan")
            vol_sess = float(sess["close"].pct_change().std(ddof=1)) if len(sess) >= 20 else float("nan")
            rows.append(
                {
                    "date": sig["date"],
                    "asof": asof,
                    "product": product,
                    "gap_1": float(gap.loc[asof, product]),
                    "gap_3": float(gap[product].loc[:asof].iloc[-3:].sum()),
                    "basis": settle_now / spot_now - 1.0 if spot_now else float("nan"),
                    "curve": float(far.loc[asof, product] / close.loc[asof, product] - 1.0),
                    "inv_chg_1": float(inv_hist.iloc[-1] / inv_hist.iloc[-2] - 1.0) if len(inv_hist) >= 2 else float("nan"),
                    "inv_chg_5": float(inv_hist.iloc[-1] / inv_hist.iloc[-6] - 1.0) if len(inv_hist) >= 6 else float("nan"),
                    "inv_vs_20": float(inv_hist.iloc[-1] / inv_hist.iloc[-20:].mean() - 1.0) if len(inv_hist) >= 20 else float("nan"),
                    "cc_1": float(ret.iloc[-1]),
                    "cc_5": float(hist.iloc[-1] / hist.iloc[-6] - 1.0),
                    "cc_10": float(hist.iloc[-1] / hist.iloc[-11] - 1.0),
                    "cc_20": float(hist.iloc[-1] / hist.iloc[-21] - 1.0),
                    "rsi_14": float(rsi(hist).iloc[-1]),
                    "ma_20": float(hist.iloc[-1] / ma20 - 1.0),
                    "range_20": float((hist.iloc[-1] - lo20) / (hi20 - lo20)) if hi20 > lo20 else float("nan"),
                    "trend_5m": slope,
                    "day_ret": float(close.loc[asof, product] / opened.loc[asof, product] - 1.0),
                    "ret_5m": px_1500 / px_1455 - 1.0 if px_1455 else float("nan"),
                    "ret_15m": px_1500 / px_1445 - 1.0 if px_1445 else float("nan"),
                    "ret_1h": px_1500 / px_1400 - 1.0 if px_1400 else float("nan"),
                    "ret_4h": px_1500 / px_1100 - 1.0 if px_1100 else float("nan"),
                    "vol_1h": vol_1h,
                    "vol_day": vol_day,
                    "vol_sess": vol_sess,
                    "vol_5": float(ret.iloc[-5:].std(ddof=1)),
                    "vol_20": float(ret.iloc[-20:].std(ddof=1)),
                    "iv": float(iv_hist.iloc[-1]) if len(iv_hist) else float("nan"),
                    "iv_chg_1": float(iv_hist.iloc[-1] / iv_hist.iloc[-2] - 1.0) if len(iv_hist) >= 2 else float("nan"),
                    "iv_minus_rv": (
                        float(iv_hist.iloc[-1]) - float(ret.iloc[-20:].std(ddof=1) * np.sqrt(252))
                        if len(iv_hist) and len(ret) >= 20
                        else float("nan")
                    ),
                }
            )
    return pd.DataFrame(rows), asofs


# Factor groups follow guess_factor.txt. Each score is ranked across the six metals.
FACTORS = [
    ("1 gap", "gap_1"),
    ("1 gap", "gap_3"),
    ("2 basis", "basis"),
    ("3 curve", "curve"),
    ("4 inventory", "inv_chg_1"),
    ("4 inventory", "inv_chg_5"),
    ("4 inventory", "inv_vs_20"),
    ("5 relative strength", "cc_1"),
    ("5 relative strength", "cc_5"),
    ("5 relative strength", "cc_10"),
    ("5 relative strength", "cc_20"),
    ("6 technical", "rsi_14"),
    ("6 technical", "ma_20"),
    ("6 technical", "range_20"),
    ("7 5-minute trend", "trend_5m"),
    ("7 5-minute trend", "day_ret"),
    ("8 horizon return", "ret_5m"),
    ("8 horizon return", "ret_15m"),
    ("8 horizon return", "ret_1h"),
    ("8 horizon return", "ret_4h"),
    ("8 horizon return", "cc_1"),
    ("9 volatility", "vol_1h"),
    ("9 volatility", "vol_day"),
    ("9 volatility", "vol_sess"),
    ("9 volatility", "vol_5"),
    ("9 volatility", "vol_20"),
    ("10 implied vol", "iv"),
    ("10 implied vol", "iv_chg_1"),
    ("10 implied vol", "iv_minus_rv"),
]


def pick(scores: pd.Series, direction: str) -> tuple[str, str] | None:
    clean = scores.dropna()
    if len(clean) < 6 or clean.nunique() < 2:
        return None
    if direction == "low_long":
        return str(clean.idxmin()), str(clean.idxmax())
    return str(clean.idxmax()), str(clean.idxmin())


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    FACTOR.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    daily = {p: load_daily(CONTRACT[p]) for p in PRODUCTS}
    nxt = {p: load_daily(NEXT[p]) for p in PRODUCTS}
    minute = {p: load_minute(p) for p in PRODUCTS}
    index = daily["CU"].index
    for product in PRODUCTS:
        index = index.intersection(daily[product].index)
    asof_dates = []
    for sig in signals:
        if sig["date"] not in index:
            continue
        loc = index.get_loc(sig["date"])
        asof_dates.append(index[loc - 1])
    # One extra session so a one-day change in inventory and IV exists on the first asof.
    first = index[index.get_loc(asof_dates[0]) - 1]
    need = [first] + asof_dates
    spot = load_spot(need)
    inventory = load_inventory()
    iv = load_iv(need)
    panel, _ = build_features(signals, daily, nxt, minute, spot, inventory, iv)
    panel.to_csv(OUT / "factor_panel.csv", index=False)

    by_date = {sig["date"]: sig for sig in signals}
    test_rows = []
    within_rows = []
    for group, feature in FACTORS:
        for direction in ("low_long", "high_long"):
            exact = unordered = long_hit = short_hit = n = 0
            within = within_n = 0
            for day, part in panel.groupby("date"):
                scores = part.set_index("product")[feature]
                choice = pick(scores, direction)
                if choice is None or day not in by_date:
                    continue
                n += 1
                pred_long, pred_short = choice
                actual = by_date[day]
                exact += int(pred_long == actual["long"] and pred_short == actual["short"])
                unordered += int({pred_long, pred_short} == {actual["long"], actual["short"]})
                long_hit += int(pred_long == actual["long"])
                short_hit += int(pred_short == actual["short"])
                long_score = scores.get(actual["long"], np.nan)
                short_score = scores.get(actual["short"], np.nan)
                if np.isfinite(long_score) and np.isfinite(short_score) and long_score != short_score:
                    within_n += 1
                    if direction == "low_long":
                        within += int(long_score < short_score)
                    else:
                        within += int(long_score > short_score)
            if n == 0:
                continue
            test_rows.append(
                {
                    "factor": group,
                    "feature": feature,
                    "direction": direction,
                    "n": n,
                    "exact": exact,
                    "exact_p": float(binomtest(exact, n, CHANCE_EXACT, alternative="greater").pvalue),
                    "unordered": unordered,
                    "long": long_hit,
                    "long_p": float(binomtest(long_hit, n, CHANCE_LEG, alternative="greater").pvalue),
                    "short": short_hit,
                    "within": within,
                    "within_n": within_n,
                    "within_p": float(binomtest(within, within_n, 0.5, alternative="greater").pvalue) if within_n else float("nan"),
                }
            )
        # Within-pair, direction-free record: how often the long leg had the lower score.
        low = n = 0
        for day, part in panel.groupby("date"):
            scores = part.set_index("product")[feature]
            actual = by_date.get(day)
            if actual is None:
                continue
            a, b = scores.get(actual["long"], np.nan), scores.get(actual["short"], np.nan)
            if np.isfinite(a) and np.isfinite(b) and a != b:
                n += 1
                low += int(a < b)
        within_rows.append({"factor": group, "feature": feature, "long_lower": low, "n": n})

    tests = pd.DataFrame(test_rows).sort_values(["exact", "within", "long"], ascending=False)
    within = pd.DataFrame(within_rows)
    tests.to_csv(OUT / "factor_tests.csv", index=False)
    within.to_csv(OUT / "factor_within_pair.csv", index=False)
    print(tests.to_string(index=False))
    print("--- long leg lower than short leg ---")
    print(within.to_string(index=False))
    print(f"rules {len(tests)}  best exact {int(tests['exact'].max()) if len(tests) else 0}")


if __name__ == "__main__":
    main()
