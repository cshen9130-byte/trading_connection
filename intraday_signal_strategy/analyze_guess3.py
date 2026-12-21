# -*- coding: utf-8 -*-
"""Score the close-to-open factor list against the published pairs.

Every input is known after the previous 15:00 close and before the 21:00
open. The LME move from 15:00 to 20:30 is not scored: the only minute
series found covers the current London day, and the London daily close
prints after the 21:00 entry.

    python analyze_guess3.py
"""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

DATA = ROOT / "data"
FACTOR = DATA / "factors"
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
LME = {"CU": "CAD", "AL": "AHD", "ZN": "ZSD", "PB": "PBD", "NI": "NID", "SN": "SND"}
OPTION_NAME = {
    "CU": "\u94dc\u671f\u6743",
    "AL": "\u94dd\u671f\u6743",
    "ZN": "\u950c\u671f\u6743",
    "PB": "\u94c5\u671f\u6743",
    "NI": "\u954d\u671f\u6743",
    "SN": "\u9521\u671f\u6743",
}
WARRANT_NAME = {
    "\u94dc": "CU",
    "\u94dd": "AL",
    "\u950c": "ZN",
    "\u94c5": "PB",
    "\u954d": "NI",
    "\u9521": "SN",
}
SPOT_NAME = dict(WARRANT_NAME)
VAT = 1.13
CHANCE = 1.0 / 30.0
HEADERS = {"User-Agent": "Mozilla/5.0"}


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


def cached_csv(path: Path, fetch) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path)
    last = None
    for attempt in range(4):
        try:
            frame = fetch()
            if frame is None or len(frame) == 0:
                raise RuntimeError("empty frame")
            path.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(path, index=False)
            return frame
        except Exception as exc:
            last = exc
            time.sleep(1.4 * (attempt + 1))
    raise RuntimeError(f"{path.name}: {last}")


def load_daily(symbol: str) -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{symbol}_daily.csv")
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.dropna(subset=["date", "close"]).drop_duplicates("date").set_index("date").sort_index()


def load_minute(product: str) -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{product}2701_5m.csv")
    frame["datetime"] = pd.to_datetime(frame["datetime"])
    return frame.set_index("datetime").sort_index()


def load_lme() -> dict[str, pd.Series]:
    out = {}
    for product, symbol in LME.items():
        raw = pd.read_csv(FACTOR / f"lme_{symbol}.csv")
        raw["date"] = pd.to_datetime(raw["date"])
        raw["close"] = pd.to_numeric(raw["close"], errors="coerce")
        out[product] = raw.dropna(subset=["date", "close"]).drop_duplicates("date").set_index("date")["close"].sort_index()
    return out


def load_fx() -> pd.Series:
    raw = pd.read_csv(FACTOR / "usdcnh.csv")
    raw = raw.rename(columns={"\u65e5\u671f": "date", "\u4e2d\u884c\u6298\u7b97\u4ef7": "close"})
    raw["date"] = pd.to_datetime(raw["date"])
    raw["close"] = pd.to_numeric(raw["close"], errors="coerce")
    series = raw.dropna(subset=["date", "close"]).drop_duplicates("date").set_index("date")["close"].sort_index()
    # Bank of China quotes yuan per 100 dollars.
    if float(series.median()) > 20:
        series = series / 100.0
    return series


def last_on_or_before(series: pd.Series, day: pd.Timestamp) -> float:
    prior = series.loc[series.index <= day]
    if prior.empty:
        return float("nan")
    return float(prior.iloc[-1])


def last_strictly_before(series: pd.Series, day: pd.Timestamp) -> float:
    prior = series.loc[series.index < day]
    if prior.empty:
        return float("nan")
    return float(prior.iloc[-1])


def fetch_warrant(stamp: str) -> pd.DataFrame:
    url = f"https://www.shfe.com.cn/data/tradedata/future/stockdata/dailystock_{stamp}/ZH/all.html"
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    tables = pd.read_html(StringIO(response.text))
    rows = []
    for table in tables:
        if table.shape[1] < 4 or table.empty:
            continue
        head = str(table.iloc[0, 0]).strip()
        product = WARRANT_NAME.get(head)
        if product is None:
            continue
        total = table.loc[table.iloc[:, 0].astype(str).str.strip() == "\u603b\u8ba1"]
        if total.empty:
            total = table.tail(1)
        receipt = pd.to_numeric(total.iloc[-1, 2], errors="coerce")
        change = pd.to_numeric(total.iloc[-1, 3], errors="coerce")
        rows.append({"product": product, "receipt": receipt, "receipt_chg": change})
    frame = pd.DataFrame(rows)
    if len(frame) != 6:
        raise RuntimeError(f"warrant {stamp} metals {len(frame)}")
    return frame


def load_warrants(dates: list[pd.Timestamp]) -> pd.DataFrame:
    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        raw = cached_csv(FACTOR / f"warrant_{stamp}.csv", lambda s=stamp: fetch_warrant(s))
        raw["date"] = day
        rows.append(raw)
        print(f"warrant {stamp}")
    return pd.concat(rows, ignore_index=True)


def fetch_rank(stamp: str) -> pd.DataFrame:
    import akshare as ak

    tables = ak.get_shfe_rank_table(date=stamp, vars_list=list(PRODUCTS))
    rows = []
    for product in PRODUCTS:
        key = f"{product.lower()}2701"
        frame = tables.get(key)
        if frame is None or frame.empty:
            rows.append({"product": product})
            continue
        piece = frame.loc[pd.to_numeric(frame["rank"], errors="coerce").between(1, 20)].copy()
        for col in (
            "long_open_interest",
            "short_open_interest",
            "long_open_interest_chg",
            "short_open_interest_chg",
        ):
            piece[col] = pd.to_numeric(piece[col], errors="coerce")
        long_oi = float(piece["long_open_interest"].sum())
        short_oi = float(piece["short_open_interest"].sum())
        long_chg = float(piece["long_open_interest_chg"].sum())
        short_chg = float(piece["short_open_interest_chg"].sum())
        top5 = piece.loc[pd.to_numeric(piece["rank"], errors="coerce") <= 5]
        rows.append(
            {
                "product": product,
                "broker_net": long_oi - short_oi,
                "broker_net_chg": long_chg - short_chg,
                "broker_long_chg": long_chg,
                "broker_short_chg": short_chg,
                "top5_long_share": float(top5["long_open_interest"].sum()) / long_oi if long_oi else np.nan,
            }
        )
    return pd.DataFrame(rows)


def load_ranks(dates: list[pd.Timestamp]) -> pd.DataFrame:
    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        raw = cached_csv(FACTOR / f"rank_{stamp}.csv", lambda s=stamp: fetch_rank(s))
        raw["date"] = day
        rows.append(raw)
        print(f"rank {stamp}")
    return pd.concat(rows, ignore_index=True)


def fetch_option(product: str, stamp: str) -> pd.DataFrame:
    import akshare as ak

    return ak.option_hist_shfe(symbol=OPTION_NAME[product], trade_date=stamp)


def option_skew(frame: pd.DataFrame, product: str, futures: float) -> dict:
    code_col = "\u5408\u7ea6\u4ee3\u7801"
    settle_col = "\u7ed3\u7b97\u4ef7"
    delta_col = "\u5fb7\u5c14\u5854"
    empty = {"skew_rr": np.nan, "pc_atm": np.nan, "put25": np.nan, "call25": np.nan}
    if frame is None or frame.empty or not np.isfinite(futures) or futures <= 0:
        return empty
    work = frame.copy()
    work["code"] = work[code_col].astype(str).str.lower()
    prefix = product.lower() + "2701"
    work = work.loc[work["code"].str.startswith(prefix)]
    if work.empty:
        return empty
    work["settle"] = pd.to_numeric(work[settle_col], errors="coerce")
    work["delta"] = pd.to_numeric(work[delta_col], errors="coerce")
    work = work.loc[work["settle"] > 0]
    calls = work.loc[work["code"].str.contains(prefix + "c")]
    puts = work.loc[work["code"].str.contains(prefix + "p")]
    if calls.empty or puts.empty:
        return empty

    def nearest(piece: pd.DataFrame, target: float) -> float:
        usable = piece.loc[piece["delta"].between(-0.95, 0.95)]
        if usable.empty:
            return float("nan")
        idx = (usable["delta"] - target).abs().idxmin()
        return float(usable.loc[idx, "settle"])

    call25 = nearest(calls, 0.25)
    put25 = nearest(puts, -0.25)
    call_atm = nearest(calls, 0.50)
    put_atm = nearest(puts, -0.50)
    skew = put25 / call25 - 1.0 if np.isfinite(put25) and np.isfinite(call25) and call25 else np.nan
    pc = put_atm / call_atm - 1.0 if np.isfinite(put_atm) and np.isfinite(call_atm) and call_atm else np.nan
    return {"skew_rr": skew, "pc_atm": pc, "put25": put25, "call25": call25}


def load_options(dates: list[pd.Timestamp], daily: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        for product in PRODUCTS:
            path = FACTOR / f"opt_{product}_{stamp}.csv"
            raw = cached_csv(path, lambda p=product, s=stamp: fetch_option(p, s))
            futures = float(daily[product].loc[day, "close"]) if day in daily[product].index else float("nan")
            skew = option_skew(raw, product, futures)
            skew.update({"date": day, "product": product})
            rows.append(skew)
        print(f"option {stamp}")
    return pd.DataFrame(rows)


def load_spot(dates: list[pd.Timestamp]) -> pd.DataFrame:
    rows = []
    for day in dates:
        stamp = day.strftime("%Y%m%d")
        path = FACTOR / f"spot_{stamp}.csv"
        if not path.exists():
            print(f"spot missing {stamp}")
            continue
        raw = pd.read_csv(path)
        name_col = "\u5546\u54c1"
        spot_col = "\u73b0\u8d27\u4ef7\u683c"
        for _, row in raw.iterrows():
            product = SPOT_NAME.get(str(row[name_col]).strip())
            if product is None:
                continue
            rows.append({"date": day, "product": product, "spot": float(row[spot_col])})
    return pd.DataFrame(rows)


def session_bars(frame: pd.DataFrame, session: pd.Timestamp) -> pd.DataFrame:
    night = signal_rules.night_of(session.date())
    end = datetime(session.year, session.month, session.day, 15, 0)
    if night is None:
        start = datetime(session.year, session.month, session.day, 9, 0)
    else:
        start = datetime(night.year, night.month, night.day, 21, 0)
    piece = frame.loc[(frame.index > pd.Timestamp(start)) & (frame.index <= pd.Timestamp(end))]
    return piece


def day_bars(frame: pd.DataFrame, session: pd.Timestamp) -> pd.DataFrame:
    start = datetime(session.year, session.month, session.day, 9, 0)
    end = datetime(session.year, session.month, session.day, 15, 0)
    return frame.loc[(frame.index > pd.Timestamp(start)) & (frame.index <= pd.Timestamp(end))]


def night_bars(frame: pd.DataFrame, session: pd.Timestamp) -> pd.DataFrame:
    night = signal_rules.night_of(session.date())
    if night is None:
        return frame.iloc[0:0]
    start = datetime(night.year, night.month, night.day, 21, 0)
    morning = night + timedelta(days=1)
    end = datetime(morning.year, morning.month, morning.day, 1, 0)
    return frame.loc[(frame.index > pd.Timestamp(start)) & (frame.index <= pd.Timestamp(end))]


def vwap_gap(frame: pd.DataFrame, session: pd.Timestamp) -> float:
    piece = session_bars(frame, session)
    if len(piece) < 40 or piece["volume"].sum() <= 0:
        return float("nan")
    close = float(piece["close"].iloc[-1])
    vwap = float((piece["close"] * piece["volume"]).sum() / piece["volume"].sum())
    if vwap == 0:
        return float("nan")
    return close / vwap - 1.0


def night_return(frame: pd.DataFrame, session: pd.Timestamp) -> float:
    piece = night_bars(frame, session)
    if len(piece) < 10:
        return float("nan")
    opened = float(piece["open"].iloc[0])
    closed = float(piece["close"].iloc[-1])
    if opened == 0:
        return float("nan")
    return closed / opened - 1.0


def lead_scores(minute: dict[str, pd.DataFrame], session: pd.Timestamp, which: str) -> dict[str, float]:
    rets = {}
    for product in PRODUCTS:
        piece = day_bars(minute[product], session) if which == "day" else night_bars(minute[product], session)
        if len(piece) < 12:
            return {p: float("nan") for p in PRODUCTS}
        rets[product] = piece["close"].pct_change()
    panel = pd.DataFrame(rets).dropna()
    if len(panel) < 10:
        return {p: float("nan") for p in PRODUCTS}
    basket = panel.mean(axis=1)
    out = {}
    for product in PRODUCTS:
        lead = panel[product].iloc[:-1].reset_index(drop=True)
        follow = basket.iloc[1:].reset_index(drop=True)
        if lead.std(ddof=1) == 0 or follow.std(ddof=1) == 0:
            out[product] = float("nan")
        else:
            out[product] = float(lead.corr(follow))
    return out


def build(signals, daily, nxt, minute, warrants, ranks, options, spot, lme, fx) -> pd.DataFrame:
    index = daily["CU"].index
    for product in PRODUCTS:
        index = index.intersection(daily[product].index).intersection(nxt[product].index)
    close = pd.DataFrame({p: daily[p]["close"].reindex(index) for p in PRODUCTS})
    settle = pd.DataFrame({p: daily[p]["settle"].reindex(index) for p in PRODUCTS})
    hold1 = pd.DataFrame({p: daily[p]["hold"].reindex(index) for p in PRODUCTS})
    hold2 = pd.DataFrame({p: nxt[p]["hold"].reindex(index) for p in PRODUCTS})
    rets = close.pct_change()
    warrant = warrants.pivot(index="date", columns="product", values="receipt").sort_index()
    warrant_chg = warrants.pivot(index="date", columns="product", values="receipt_chg").sort_index()
    spot_px = spot.pivot(index="date", columns="product", values="spot")
    rows = []
    for sig in signals:
        day = sig["date"]
        if day not in index:
            continue
        loc = index.get_loc(day)
        asof = index[loc - 1]
        prev = index[loc - 2]
        fx_px = last_on_or_before(fx, asof)
        lead_day = lead_scores(minute, asof, "day")
        lead_night = lead_scores(minute, asof, "night")
        night = {p: night_return(minute[p], asof) for p in PRODUCTS}
        night_vals = [night[p] for p in PRODUCTS if np.isfinite(night[p])]
        night_mean = float(np.mean(night_vals)) if len(night_vals) == 6 else float("nan")
        corr = rets.loc[:asof].iloc[-40:]
        for product in PRODUCTS:
            px = float(close.loc[asof, product])
            st = float(settle.loc[asof, product])
            h1 = float(hold1.loc[asof, product])
            h2 = float(hold2.loc[asof, product])
            h1_prev = float(hold1.loc[prev, product])
            share = h1 / (h1 + h2) if (h1 + h2) else float("nan")
            share_prev_h1 = float(hold1.loc[prev, product])
            share_prev_h2 = float(hold2.loc[prev, product])
            share_prev = share_prev_h1 / (share_prev_h1 + share_prev_h2) if (share_prev_h1 + share_prev_h2) else float("nan")
            h1_5 = float(hold1[product].loc[:asof].iloc[-6]) if len(hold1[product].loc[:asof]) >= 6 else float("nan")
            spot_now = float(spot_px.loc[asof, product]) if asof in spot_px.index and product in spot_px.columns else float("nan")
            spot_prev = float(spot_px.loc[prev, product]) if prev in spot_px.index and product in spot_px.columns else float("nan")
            prem = spot_now / st - 1.0 if np.isfinite(spot_now) and st else float("nan")
            prem_prev = spot_prev / float(settle.loc[prev, product]) - 1.0 if np.isfinite(spot_prev) and settle.loc[prev, product] else float("nan")
            lme_px = last_strictly_before(lme[product], asof)
            lme_prev_day = last_strictly_before(lme[product], prev)
            fx_prev = last_on_or_before(fx, prev)
            if np.isfinite(lme_px) and np.isfinite(fx_px) and lme_px > 0 and fx_px > 0:
                parity = lme_px * fx_px * VAT
                window = px / parity - 1.0
                spot_window = spot_now / parity - 1.0 if np.isfinite(spot_now) else float("nan")
            else:
                window = float("nan")
                spot_window = float("nan")
            if np.isfinite(lme_prev_day) and np.isfinite(fx_prev) and lme_prev_day > 0 and fx_prev > 0:
                parity_prev = lme_prev_day * fx_prev * VAT
                window_prev = float(close.loc[prev, product]) / parity_prev - 1.0
            else:
                window_prev = float("nan")
            w_now = float(warrant.loc[asof, product]) if asof in warrant.index else float("nan")
            w_prev = float(warrant.loc[prev, product]) if prev in warrant.index else float("nan")
            w_hist = warrant[product].loc[:asof] if product in warrant.columns else pd.Series(dtype=float)
            w_5 = float(w_hist.iloc[-6]) if len(w_hist) >= 6 else float("nan")
            rank = ranks.loc[(ranks["date"] == asof) & (ranks["product"] == product)]
            opt = options.loc[(options["date"] == asof) & (options["product"] == product)]
            others = [p for p in PRODUCTS if p != product]
            best_corr = float("nan")
            hedge = ""
            if len(corr) >= 20:
                scores = {}
                for other in others:
                    pair = corr[[product, other]].dropna()
                    if len(pair) >= 20 and pair[product].std(ddof=1) and pair[other].std(ddof=1):
                        scores[other] = float(pair[product].corr(pair[other]))
                if scores:
                    hedge = max(scores, key=scores.get)
                    best_corr = scores[hedge]
            rows.append(
                {
                    "date": day,
                    "asof": asof,
                    "product": product,
                    "spot_prem": prem,
                    "spot_prem_chg": prem - prem_prev if np.isfinite(prem) and np.isfinite(prem_prev) else float("nan"),
                    "import_window": window,
                    "import_window_chg": window - window_prev if np.isfinite(window) and np.isfinite(window_prev) else float("nan"),
                    "spot_vs_import": spot_window,
                    "warrant": w_now,
                    "warrant_chg": float(warrant_chg.loc[asof, product]) if asof in warrant_chg.index else float("nan"),
                    "warrant_chg_pct": (w_now / w_prev - 1.0) if np.isfinite(w_now) and np.isfinite(w_prev) and w_prev else float("nan"),
                    "warrant_chg_5": (w_now / w_5 - 1.0) if np.isfinite(w_now) and np.isfinite(w_5) and w_5 else float("nan"),
                    "oi_share": share,
                    "oi_share_chg": share - share_prev if np.isfinite(share) and np.isfinite(share_prev) else float("nan"),
                    "oi_2701_chg_1": h1 / h1_prev - 1.0 if h1_prev else float("nan"),
                    "oi_2701_chg_5": h1 / h1_5 - 1.0 if np.isfinite(h1_5) and h1_5 else float("nan"),
                    "broker_net": float(rank["broker_net"].iloc[0]) if len(rank) else float("nan"),
                    "broker_net_chg": float(rank["broker_net_chg"].iloc[0]) if len(rank) else float("nan"),
                    "broker_net_share": float(rank["broker_net"].iloc[0]) / h1 if len(rank) and h1 else float("nan"),
                    "top5_long_share": float(rank["top5_long_share"].iloc[0]) if len(rank) else float("nan"),
                    "skew_rr": float(opt["skew_rr"].iloc[0]) if len(opt) else float("nan"),
                    "pc_atm": float(opt["pc_atm"].iloc[0]) if len(opt) else float("nan"),
                    "close_vwap": vwap_gap(minute[product], asof),
                    "night_ret": night[product],
                    "night_rel": night[product] - night_mean if np.isfinite(night[product]) and np.isfinite(night_mean) else float("nan"),
                    "lead_day": lead_day[product],
                    "lead_night": lead_night[product],
                    "hedge": hedge,
                    "hedge_corr": best_corr,
                }
            )
    return pd.DataFrame(rows)


FEATURES = [
    ("spot", "spot_prem"),
    ("spot", "spot_prem_chg"),
    ("import", "import_window"),
    ("import", "import_window_chg"),
    ("import", "spot_vs_import"),
    ("warrant", "warrant"),
    ("warrant", "warrant_chg"),
    ("warrant", "warrant_chg_pct"),
    ("warrant", "warrant_chg_5"),
    ("roll", "oi_share"),
    ("roll", "oi_share_chg"),
    ("roll", "oi_2701_chg_1"),
    ("roll", "oi_2701_chg_5"),
    ("broker", "broker_net"),
    ("broker", "broker_net_chg"),
    ("broker", "broker_net_share"),
    ("broker", "top5_long_share"),
    ("option", "skew_rr"),
    ("option", "pc_atm"),
    ("session", "close_vwap"),
    ("session", "night_ret"),
    ("session", "night_rel"),
    ("session", "lead_day"),
    ("session", "lead_night"),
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
    hits = []
    for day, part in panel.groupby("date"):
        scores = part.set_index("product")[feature]
        choice = pick(scores, direction)
        actual = labels.get(pd.Timestamp(day))
        if choice is None or actual is None:
            continue
        n += 1
        pred_long, pred_short = choice
        matched = (pred_long, pred_short) == actual
        exact += int(matched)
        unordered += int({pred_long, pred_short} == set(actual))
        long_hit += int(pred_long == actual[0])
        if matched:
            hits.append(pd.Timestamp(day).strftime("%m-%d"))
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
        "hit_days": " ".join(hits),
    }


def hedge_rule(panel: pd.DataFrame, labels: dict, feature: str, view: str, side: str) -> dict:
    """Pick one metal from the factor, then use its highest-correlation hedge."""
    exact = n = 0
    hits = []
    for day, part in panel.groupby("date"):
        scores = part.set_index("product")[feature].dropna()
        actual = labels.get(pd.Timestamp(day))
        if actual is None or len(scores) < 6 or scores.nunique() < 2:
            continue
        metal = str(scores.idxmin() if view == "low" else scores.idxmax())
        hedge = str(part.set_index("product").loc[metal, "hedge"])
        if hedge not in PRODUCTS or hedge == metal:
            continue
        choice = (metal, hedge) if side == "long_view" else (hedge, metal)
        n += 1
        if choice == actual:
            exact += 1
            hits.append(pd.Timestamp(day).strftime("%m-%d"))
    return {
        "feature": feature,
        "view": view,
        "side": side,
        "n": n,
        "exact": exact,
        "exact_p": float(binomtest(exact, n, CHANCE, alternative="greater").pvalue) if n else float("nan"),
        "hit_days": " ".join(hits),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    FACTOR.mkdir(parents=True, exist_ok=True)
    signals = load_signals()
    labels = {sig["date"]: (sig["long"], sig["short"]) for sig in signals}
    daily = {p: load_daily(f"{p}2701") for p in PRODUCTS}
    nxt = {p: load_daily(f"{p}2702") for p in PRODUCTS}
    minute = {p: load_minute(p) for p in PRODUCTS}
    index = daily["CU"].index
    asofs = []
    warrant_dates = []
    for sig in signals:
        loc = index.get_loc(sig["date"])
        asofs.append(index[loc - 1])
        warrant_dates.append(index[loc - 1])
        warrant_dates.append(index[loc - 2])
    # Five sessions before the first as-of, for the 5-day warrant change.
    first = index.get_loc(asofs[0])
    warrant_dates.extend(list(index[max(0, first - 5) : first]))
    warrant_dates = sorted(set(warrant_dates))
    spot_dates = sorted(set(asofs + [index[index.get_loc(sig["date"]) - 2] for sig in signals]))
    warrants = load_warrants(warrant_dates)
    ranks = load_ranks(asofs)
    options = load_options(asofs, daily)
    spot = load_spot(spot_dates)
    lme = load_lme()
    fx = load_fx()
    panel = build(signals, daily, nxt, minute, warrants, ranks, options, spot, lme, fx)
    panel.to_csv(OUT / "guess3_panel.csv", index=False)

    rows = []
    for group, feature in FEATURES:
        for direction in ("low_long", "high_long"):
            row = score_feature(panel, labels, feature, direction)
            row["factor"] = group
            rows.append(row)
    tests = pd.DataFrame(rows).sort_values(["exact", "within"], ascending=False)
    tests.to_csv(OUT / "guess3_tests.csv", index=False)

    hedge_rows = []
    for feature in (
        "warrant_chg",
        "warrant_chg_5",
        "oi_share",
        "oi_2701_chg_5",
        "broker_net_chg",
        "skew_rr",
        "spot_prem_chg",
        "import_window",
        "night_rel",
        "close_vwap",
        "lead_day",
    ):
        for view in ("low", "high"):
            for side in ("long_view", "short_view"):
                hedge_rows.append(hedge_rule(panel, labels, feature, view, side))
    hedges = pd.DataFrame(hedge_rows).sort_values(["exact", "n"], ascending=False)
    hedges.to_csv(OUT / "guess3_hedge.csv", index=False)

    print(tests.to_string(index=False))
    print("hedge best")
    print(hedges.head(8).to_string(index=False))
    print("best exact", int(tests["exact"].max()), "hedge", int(hedges["exact"].max()))
    cols = ["warrant", "broker_net", "skew_rr", "close_vwap", "import_window", "lead_day", "night_rel"]
    print(panel[cols].isna().sum().to_string())


if __name__ == "__main__":
    main()
