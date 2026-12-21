# -*- coding: utf-8 -*-
"""Score the second factor list against the published pairs.

Features use the previous SHFE close, and LME or FX prints that had already
finished before the 21:00 decision. Both directions are scored: long the low
reading and short the high reading, and the reverse.

    python analyze_guess2.py
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from itertools import combinations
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
LME = {"CU": "CAD", "AL": "AHD", "ZN": "ZSD", "PB": "PBD", "NI": "NID", "SN": "SND"}
MULT = {"CU": 5.0, "AL": 5.0, "ZN": 5.0, "PB": 5.0, "NI": 1.0, "SN": 1.0}
CHANCE = 1.0 / 30.0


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


def cached(path: Path, fetch) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path)
    last = None
    for attempt in range(4):
        try:
            frame = fetch()
            path.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(path, index=False)
            return frame
        except Exception as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{path.name}: {last}")


def load_daily(product: str) -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{product}2701_daily.csv")
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.set_index("date").sort_index()


def load_minute(product: str) -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{product}2701_5m.csv")
    frame["datetime"] = pd.to_datetime(frame["datetime"])
    return frame.set_index("datetime").sort_index()


def load_lme() -> dict[str, pd.Series]:
    import akshare as ak

    out = {}
    for product, symbol in LME.items():
        raw = cached(FACTOR / f"lme_{symbol}.csv", lambda s=symbol: ak.futures_foreign_hist(symbol=s))
        raw["date"] = pd.to_datetime(raw["date"])
        raw["close"] = pd.to_numeric(raw["close"], errors="coerce")
        out[product] = raw.dropna(subset=["date", "close"]).drop_duplicates("date").set_index("date")["close"].sort_index()
        print(f"lme {product} .. {out[product].index.max().date()}")
    return out


def load_fx() -> pd.Series:
    import akshare as ak

    # Offshore USDCNH history was unreachable. Bank of China USD/CNY is the rate used here.
    raw = cached(
        FACTOR / "usdcnh.csv",
        lambda: ak.currency_boc_sina(symbol="\u7f8e\u5143", start_date="20261001", end_date="20261221"),
    )
    raw = raw.rename(columns={"\u65e5\u671f": "date", "\u4e2d\u884c\u6298\u7b97\u4ef7": "close"})
    raw["date"] = pd.to_datetime(raw["date"])
    raw["close"] = pd.to_numeric(raw["close"], errors="coerce")
    series = raw.dropna(subset=["date", "close"]).drop_duplicates("date").set_index("date")["close"].sort_index()
    print(f"usdcnh .. {series.index.max().date()}")
    return series


def bar(frame: pd.DataFrame, ts: datetime, field: str) -> float:
    stamp = pd.Timestamp(ts)
    if stamp not in frame.index:
        return float("nan")
    return float(frame.loc[stamp, field])


def night_return(frame: pd.DataFrame, session: pd.Timestamp) -> float:
    night = signal_rules.night_of(session.date())
    if night is None:
        return float("nan")
    start = datetime(night.year, night.month, night.day, 21, 5)
    morning = night + timedelta(days=1)
    end = datetime(morning.year, morning.month, morning.day, 1, 0)
    opened = bar(frame, start, "open")
    closed = bar(frame, end, "close")
    if not np.isfinite(opened) or not np.isfinite(closed) or opened == 0:
        return float("nan")
    return closed / opened - 1.0


def morning_gap(frame: pd.DataFrame, session: pd.Timestamp) -> float:
    night = signal_rules.night_of(session.date())
    if night is None:
        return float("nan")
    morning = night + timedelta(days=1)
    end = datetime(morning.year, morning.month, morning.day, 1, 0)
    reopen = datetime(session.year, session.month, session.day, 9, 5)
    left = bar(frame, end, "close")
    right = bar(frame, reopen, "open")
    if not np.isfinite(left) or not np.isfinite(right) or left == 0:
        return float("nan")
    return right / left - 1.0


def last_known(series: pd.Series, before: pd.Timestamp) -> tuple[pd.Timestamp, float] | tuple[None, float]:
    prior = series.loc[series.index < before]
    if prior.empty:
        return None, float("nan")
    return prior.index[-1], float(prior.iloc[-1])


def build(signals, daily, minute, lme, fx, panel) -> pd.DataFrame:
    index = daily["CU"].index
    for product in PRODUCTS:
        index = index.intersection(daily[product].index)
    close = pd.DataFrame({p: daily[p]["close"].reindex(index) for p in PRODUCTS})
    high = pd.DataFrame({p: daily[p]["high"].reindex(index) for p in PRODUCTS})
    low = pd.DataFrame({p: daily[p]["low"].reindex(index) for p in PRODUCTS})
    volume = pd.DataFrame({p: daily[p]["volume"].reindex(index) for p in PRODUCTS})
    hold = pd.DataFrame({p: daily[p]["hold"].reindex(index) for p in PRODUCTS})
    rets = close.pct_change()
    basket = rets.mean(axis=1)
    rows = []
    for sig in signals:
        day = sig["date"]
        if day not in index:
            continue
        loc = index.get_loc(day)
        asof = index[loc - 1]
        fx_day, fx_px = last_known(fx, asof)
        fx_prev = fx.loc[:fx_day].iloc[-2] if fx_day is not None and len(fx.loc[:fx_day]) >= 2 else np.nan
        fx_ret = fx_px / fx_prev - 1.0 if np.isfinite(fx_prev) and fx_prev else np.nan
        for product in PRODUCTS:
            hist = close[product].loc[:asof]
            ret = hist.pct_change()
            vol20 = float(ret.iloc[-20:].std(ddof=1))
            vol5 = float(ret.iloc[-5:].std(ddof=1))
            prev_close = close[product].shift(1)
            tr = pd.concat(
                [
                    high[product] - low[product],
                    (high[product] - prev_close).abs(),
                    (low[product] - prev_close).abs(),
                ],
                axis=1,
            ).max(axis=1)
            atr = float(tr.loc[:asof].iloc[-14:].mean())
            px = float(close.loc[asof, product])
            vol_ma = float(volume[product].loc[:asof].iloc[-20:].mean())
            vol_now = float(volume.loc[asof, product])
            dollar = vol_now * px * MULT[product]
            cc1 = float(ret.iloc[-1])
            cc3 = float(hist.iloc[-1] / hist.iloc[-4] - 1.0)
            cc5 = float(hist.iloc[-1] / hist.iloc[-6] - 1.0)
            window = rets[product].loc[:asof].iloc[-20:]
            mkt = basket.loc[:asof].iloc[-20:]
            if window.std(ddof=1) > 0 and mkt.std(ddof=1) > 0:
                beta = float(np.cov(window, mkt, ddof=1)[0, 1] / np.var(mkt, ddof=1))
            else:
                beta = float("nan")
            fx_window = fx.pct_change().reindex(rets.index).loc[:asof].iloc[-20:]
            aligned = pd.concat([rets[product].loc[:asof].iloc[-20:], fx_window], axis=1).dropna()
            if len(aligned) >= 12 and aligned.iloc[:, 1].std(ddof=1) > 0:
                fx_beta = float(np.cov(aligned.iloc[:, 0], aligned.iloc[:, 1], ddof=1)[0, 1] / np.var(aligned.iloc[:, 1], ddof=1))
            else:
                fx_beta = float("nan")
            lme_day, lme_px = last_known(lme[product], asof)
            lme_hist = lme[product].loc[:lme_day] if lme_day is not None else pd.Series(dtype=float)
            lme_ret = float(lme_hist.iloc[-1] / lme_hist.iloc[-2] - 1.0) if len(lme_hist) >= 2 else float("nan")
            # SHFE yuan per tonne versus LME dollars converted at USDCNH.
            if np.isfinite(lme_px) and np.isfinite(fx_px) and lme_px > 0 and fx_px > 0:
                ratio = px / (lme_px * fx_px)
            else:
                ratio = float("nan")
            base = panel.loc[(panel["date"] == day) & (panel["product"] == product)]
            spot_basis = float(-base["basis"].iloc[0]) if len(base) else float("nan")
            inv_chg_5 = float(base["inv_chg_5"].iloc[0]) if len(base) else float("nan")
            rows.append(
                {
                    "date": day,
                    "asof": asof,
                    "product": product,
                    "cc_3": cc3,
                    "cc_5": cc5,
                    "vol_adj_1": cc1 / vol20 if vol20 else float("nan"),
                    "vol_adj_5": cc5 / vol20 if vol20 else float("nan"),
                    "atr_pct": atr / px if px else float("nan"),
                    "ret_atr": cc1 / (atr / px) if atr and px else float("nan"),
                    "volume_ratio": vol_now / vol_ma if vol_ma else float("nan"),
                    "signed_volume": (vol_now / vol_ma) * np.sign(cc1) if vol_ma else float("nan"),
                    "oi_chg_1": float(hold.loc[asof, product] / hold[product].shift(1).loc[asof] - 1.0),
                    "vol_oi": vol_now / float(hold.loc[asof, product]) if hold.loc[asof, product] else float("nan"),
                    "amihud": abs(cc1) / dollar if dollar else float("nan"),
                    "range_1": float((high.loc[asof, product] - low.loc[asof, product]) / px),
                    "vol_chg": vol5 / vol20 - 1.0 if vol20 else float("nan"),
                    "skew_20": float(ret.iloc[-20:].skew()),
                    "beta_20": beta,
                    "resid_1": cc1 - beta * float(basket.loc[asof]) if np.isfinite(beta) else float("nan"),
                    "night_ret": night_return(minute[product], asof),
                    "morning_gap": morning_gap(minute[product], asof),
                    "lme_ret": lme_ret,
                    "shfe_minus_lme": cc1 - lme_ret if np.isfinite(lme_ret) else float("nan"),
                    "fx_map": fx_beta * fx_ret if np.isfinite(fx_beta) and np.isfinite(fx_ret) else float("nan"),
                    "shfe_lme": ratio,
                    "spot_basis": spot_basis,
                    "inv_chg_5": inv_chg_5,
                    "vol_20": vol20,
                }
            )
    return pd.DataFrame(rows)


FEATURES = [
    ("1 momentum", "cc_3"),
    ("1 momentum", "vol_adj_1"),
    ("1 momentum", "vol_adj_5"),
    ("1 momentum", "ret_atr"),
    ("1 momentum", "signed_volume"),
    ("1 momentum", "night_ret"),
    ("3 foreign", "lme_ret"),
    ("3 foreign", "shfe_minus_lme"),
    ("3 foreign", "shfe_lme"),
    ("3 foreign", "fx_map"),
    ("4 liquidity", "volume_ratio"),
    ("4 liquidity", "oi_chg_1"),
    ("4 liquidity", "vol_oi"),
    ("4 liquidity", "amihud"),
    ("5 risk", "atr_pct"),
    ("5 risk", "range_1"),
    ("5 risk", "vol_chg"),
    ("5 risk", "skew_20"),
    ("5 risk", "beta_20"),
    ("8 residual", "resid_1"),
    ("9 session", "morning_gap"),
]


def pick(scores: pd.Series, direction: str):
    clean = scores.dropna()
    if len(clean) < 6 or clean.nunique() < 2:
        return None
    if direction == "low_long":
        return str(clean.idxmin()), str(clean.idxmax())
    return str(clean.idxmax()), str(clean.idxmin())


def score_feature(panel: pd.DataFrame, labels: dict, feature: str, direction: str) -> dict:
    exact = unordered = long_hit = n = within = within_n = 0
    for day, part in panel.groupby("date"):
        scores = part.set_index("product")[feature]
        choice = pick(scores, direction)
        actual = labels.get(pd.Timestamp(day))
        if choice is None or actual is None:
            continue
        n += 1
        pred_long, pred_short = choice
        exact += int((pred_long, pred_short) == actual)
        unordered += int({pred_long, pred_short} == set(actual))
        long_hit += int(pred_long == actual[0])
        a, b = scores.get(actual[0], np.nan), scores.get(actual[1], np.nan)
        if np.isfinite(a) and np.isfinite(b) and a != b:
            within_n += 1
            within += int(a < b) if direction == "low_long" else int(a > b)
    return {
        "feature": feature,
        "direction": direction,
        "n": n,
        "exact": exact,
        "exact_p": float(binomtest(exact, n, CHANCE, alternative="greater").pvalue) if n else float("nan"),
        "unordered": unordered,
        "long": long_hit,
        "within": within,
        "within_n": within_n,
        "within_p": float(binomtest(within, within_n, 0.5, alternative="greater").pvalue) if within_n else float("nan"),
    }


def z_cross(part: pd.DataFrame, column: str) -> pd.Series:
    series = part.set_index("product")[column]
    scale = series.std(ddof=0)
    if not np.isfinite(scale) or scale == 0:
        return pd.Series(0.0, index=series.index)
    return (series - series.mean()) / scale


def combined_score(panel: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for day, part in panel.groupby("date"):
        score = (
            z_cross(part, "cc_5")
            + z_cross(part, "spot_basis")
            - z_cross(part, "inv_chg_5")
            + z_cross(part, "lme_ret")
            - z_cross(part, "vol_20")
            - z_cross(part, "amihud")
        )
        for product, value in score.items():
            rows.append({"date": day, "product": product, "combo": float(value)})
    return panel.merge(pd.DataFrame(rows), on=["date", "product"], how="left")


def pair_z_rule(daily, signals, labels) -> dict:
    index = daily["CU"].index
    for product in PRODUCTS:
        index = index.intersection(daily[product].index)
    close = pd.DataFrame({p: daily[p]["close"].reindex(index) for p in PRODUCTS})
    exact = n = 0
    for sig in signals:
        day = sig["date"]
        if day not in index:
            continue
        asof = index[index.get_loc(day) - 1]
        best = None
        for a, b in combinations(PRODUCTS, 2):
            spread = np.log(close[a].loc[:asof]) - np.log(close[b].loc[:asof])
            hist = spread.iloc[-20:]
            scale = float(hist.std(ddof=1))
            if not np.isfinite(scale) or scale == 0:
                continue
            z = float((hist.iloc[-1] - hist.mean()) / scale)
            # Reversion: long the cheap leg of the most stretched pair.
            if z < 0:
                choice = (a, b, abs(z))
            else:
                choice = (b, a, abs(z))
            if best is None or choice[2] > best[2]:
                best = choice
        if best is None:
            continue
        n += 1
        exact += int((best[0], best[1]) == labels[day])
    return {"feature": "pair_z_20", "direction": "reversion", "n": n, "exact": exact}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    FACTOR.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    labels = {sig["date"]: (sig["long"], sig["short"]) for sig in signals}
    daily = {p: load_daily(p) for p in PRODUCTS}
    minute = {p: load_minute(p) for p in PRODUCTS}
    panel0 = pd.read_csv(OUT / "factor_panel.csv", parse_dates=["date", "asof"])
    lme = load_lme()
    fx = load_fx()
    panel = build(signals, daily, minute, lme, fx, panel0)
    panel = combined_score(panel)
    panel.to_csv(OUT / "guess2_panel.csv", index=False)

    rows = []
    for group, feature in FEATURES + [("combo", "combo")]:
        for direction in ("low_long", "high_long"):
            row = score_feature(panel, labels, feature, direction)
            row["factor"] = group
            rows.append(row)
    tests = pd.DataFrame(rows).sort_values(["exact", "within"], ascending=False)
    tests.to_csv(OUT / "guess2_tests.csv", index=False)
    print(tests.to_string(index=False))
    pair = pair_z_rule(daily, signals, labels)
    print("pair rule", pair)
    print("best exact", int(tests["exact"].max()))


if __name__ == "__main__":
    main()
