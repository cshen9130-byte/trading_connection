# -*- coding: utf-8 -*-
"""Test the falsifiable hypotheses H1-H22 on the 19 published signals.

Each test uses only information that the cached daily files can support.
A hypothesis that needs announcement timestamps, the order book, strategy
logs, or a longer signal tape is marked untestable and is not scored.

    python analyze_hypotheses_h1_h22.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, fisher_exact, mannwhitneyu, ttest_1samp, ttest_ind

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
SEED = 20261221
REPS = 8000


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


def load_daily(product: str, month: str = "2701") -> pd.DataFrame:
    frame = pd.read_csv(DATA / f"{product}{month}_daily.csv")
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ("open", "high", "low", "close", "volume", "hold", "settle"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.drop_duplicates("date").set_index("date").sort_index()


def load_warrants() -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    for path in sorted(FACTOR.glob("warrant_*.csv")):
        raw = pd.read_csv(path)
        raw["date"] = pd.to_datetime(path.stem.split("_")[1])
        rows.append(raw)
    frame = pd.concat(rows, ignore_index=True)
    frame["receipt"] = pd.to_numeric(frame["receipt"], errors="coerce")
    frame["receipt_chg"] = pd.to_numeric(frame["receipt_chg"], errors="coerce")
    receipt = frame.pivot(index="date", columns="product", values="receipt").sort_index()
    change = frame.pivot(index="date", columns="product", values="receipt_chg").sort_index()
    return receipt, change


def load_inventory() -> pd.DataFrame:
    rows = []
    for product in PRODUCTS:
        raw = pd.read_csv(FACTOR / f"inventory_{product}.csv")
        raw = raw.rename(columns={"\u65e5\u671f": "date", "\u5e93\u5b58": "inventory"})
        raw["date"] = pd.to_datetime(raw["date"])
        raw["inventory"] = pd.to_numeric(raw["inventory"], errors="coerce")
        raw["product"] = product
        rows.append(raw[["date", "product", "inventory"]])
    frame = pd.concat(rows, ignore_index=True)
    return frame.pivot(index="date", columns="product", values="inventory").sort_index()


def load_spot(day: pd.Timestamp) -> dict[str, float]:
    path = FACTOR / f"spot_{day.strftime('%Y%m%d')}.csv"
    raw = pd.read_csv(path)
    out = {}
    for _, row in raw.iterrows():
        product = SPOT_NAME.get(str(row.iloc[0]).strip())
        if product:
            out[product] = float(row["\u73b0\u8d27\u4ef7\u683c"])
    return out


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


def mean_gap(longs: list[str], shorts: list[str]) -> float:
    return float(
        np.mean([n for _, n in segments(shorts)]) - np.mean([n for _, n in segments(longs)])
    )


def kaplan_meier(lengths: list[int], censored: list[bool]) -> list[tuple[int, float]]:
    order = sorted(zip(lengths, censored), key=lambda item: item[0])
    n = len(order)
    surv = 1.0
    curve = [(0, 1.0)]
    i = 0
    at_risk = n
    while i < n:
        t = order[i][0]
        deaths = 0
        cens = 0
        while i < n and order[i][0] == t:
            if order[i][1]:
                cens += 1
            else:
                deaths += 1
            i += 1
        if at_risk > 0 and deaths:
            surv *= 1.0 - deaths / at_risk
        curve.append((t, surv))
        at_risk -= deaths + cens
    return curve


def logrank(len_a, cen_a, len_b, cen_b) -> tuple[float, float]:
    # Two-sample log-rank. Returns chi-square and a chi-square survival p.
    times = sorted(set(len_a + len_b))
    observed = 0.0
    expected = 0.0
    var = 0.0
    for t in times:
        d1 = sum((length == t) and (not cen) for length, cen in zip(len_a, cen_a))
        d2 = sum((length == t) and (not cen) for length, cen in zip(len_b, cen_b))
        n1 = sum(length >= t for length in len_a)
        n2 = sum(length >= t for length in len_b)
        d = d1 + d2
        n = n1 + n2
        if n <= 1 or d == 0:
            continue
        observed += d1
        expected += d * n1 / n
        var += (n1 / n) * (1.0 - n1 / n) * d * (n - d) / (n - 1)
    if var <= 0:
        return 0.0, 1.0
    chi = (observed - expected) ** 2 / var
    # survival function of chi-square df=1
    from scipy.stats import chi2

    return float(chi), float(chi2.sf(chi, 1))


def bh_adjust(pvalues: list[float]) -> list[float]:
    n = len(pvalues)
    order = np.argsort(pvalues)
    adj = np.empty(n)
    running = 1.0
    for i in range(n - 1, -1, -1):
        raw = pvalues[order[i]]
        running = min(running, raw * n / (i + 1))
        adj[order[i]] = running
    return [float(min(1.0, x)) for x in adj]


def pair_stats(pairs: list[tuple[str, str]]) -> dict[str, float]:
    counts = Counter(tuple(sorted(pair)) for pair in pairs)
    freq = np.array([counts.get(pair, 0) for pair in PAIRS], dtype=float)
    share = freq / freq.sum()
    top3 = float(np.sort(freq)[-3:].sum())
    hhi = float((share ** 2).sum())
    entropy = float(-(share[share > 0] * np.log(share[share > 0])).sum())
    return {"top3": top3, "hhi": hhi, "entropy": entropy, "max": float(freq.max())}


def config_pairs(counts: dict[str, int], rng: np.random.Generator) -> list[tuple[str, str]] | None:
    pool = []
    for metal, count in counts.items():
        pool.extend([metal] * count)
    for _ in range(400):
        rng.shuffle(pool)
        pairs = [(pool[i], pool[i + 1]) for i in range(0, len(pool), 2)]
        if all(a != b for a, b in pairs):
            return pairs
    return None


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    signals = load_signals()
    daily = {p: load_daily(p) for p in PRODUCTS}
    close = pd.DataFrame({p: daily[p]["close"] for p in PRODUCTS}).sort_index()
    hold = pd.DataFrame({p: daily[p]["hold"] for p in PRODUCTS}).sort_index()
    volume = pd.DataFrame({p: daily[p]["volume"] for p in PRODUCTS}).sort_index()
    settle = pd.DataFrame({p: daily[p]["settle"] for p in PRODUCTS}).sort_index()
    rets = close.pct_change()
    market = rets.mean(axis=1)
    receipt, warrant_chg = load_warrants()
    inventory = load_inventory()
    warrant_rate = warrant_chg / (receipt - warrant_chg)

    # Inventory cache matches registered warrants on overlapping dates.
    overlap = receipt.index.intersection(inventory.index)
    inv_match = {}
    for product in PRODUCTS:
        left = receipt.loc[overlap, product]
        right = inventory.loc[overlap, product]
        inv_match[product] = bool(np.allclose(left.to_numpy(), right.to_numpy(), equal_nan=True))

    rows = []
    for i, sig in enumerate(signals):
        day = sig["date"]
        asof = close.index[close.index.get_loc(day) - 1]
        prev = close.index[close.index.get_loc(asof) - 1]
        spot = load_spot(asof)
        spot_prev = load_spot(prev)
        feat = {}
        betas = {}
        for product in PRODUCTS:
            hist = close[product].loc[:asof]
            mhist = market.loc[:asof].iloc[-60:]
            rhist = rets[product].loc[:asof].iloc[-60:]
            aligned = pd.concat([rhist, mhist], axis=1).dropna()
            if len(aligned) >= 20 and float(aligned.iloc[:, 1].var()) > 0:
                betas[product] = float(
                    np.cov(aligned.iloc[:, 0], aligned.iloc[:, 1], ddof=1)[0, 1]
                    / aligned.iloc[:, 1].var(ddof=1)
                )
            else:
                betas[product] = 1.0
            prem = spot[product] / float(settle.loc[asof, product]) - 1.0
            prem_prev = spot_prev[product] / float(settle.loc[prev, product]) - 1.0
            feat[product] = {
                "r1": float(hist.iloc[-1] / hist.iloc[-2] - 1.0),
                "r3": float(hist.iloc[-1] / hist.iloc[-4] - 1.0),
                "r5": float(hist.iloc[-1] / hist.iloc[-6] - 1.0),
                "prem": prem,
                "prem_chg": prem - prem_prev,
                "warrant": float(receipt.loc[asof, product]),
                "wrate": float(warrant_rate.loc[asof, product]),
                "dollar": float(volume.loc[asof, product] * close.loc[asof, product] * MULT[product]),
                "hold": float(hold.loc[asof, product]),
                "hold_chg": float(hold.loc[asof, product] / hold.loc[prev, product] - 1.0),
                "vol_chg": float(volume.loc[asof, product] / volume.loc[prev, product] - 1.0),
            }
        mkt_r1 = float(market.loc[asof])
        mkt_r5 = float(close.mean(axis=1).loc[asof] / close.mean(axis=1).shift(5).loc[asof] - 1.0)
        long_p, short_p = sig["long"], sig["short"]
        row = {
            "date": day.strftime("%Y-%m-%d"),
            "asof": asof.strftime("%Y-%m-%d"),
            "long": long_p,
            "short": short_p,
            "pair": "/".join(sorted((long_p, short_p))),
            "mkt_r1": mkt_r1,
            "mkt_r5": mkt_r5,
            "long_beta": betas[long_p],
            "short_beta": betas[short_p],
        }
        for key in ("r1", "r3", "r5", "prem", "prem_chg", "warrant", "wrate", "dollar", "hold", "hold_chg", "vol_chg"):
            row[f"long_{key}"] = feat[long_p][key]
            row[f"short_{key}"] = feat[short_p][key]
            row[f"gap_{key}"] = feat[long_p][key] - feat[short_p][key]
        # Market-neutral prior returns. Equal-weight market cancels in a raw long-short gap
        # only when both betas are 1; beta adjustment is the stricter version.
        row["long_r1_neu"] = feat[long_p]["r1"] - betas[long_p] * mkt_r1
        row["short_r1_neu"] = feat[short_p]["r1"] - betas[short_p] * mkt_r1
        row["gap_r1_neu"] = row["long_r1_neu"] - row["short_r1_neu"]
        mkt_r5_legs = float(
            np.mean([close[p].loc[asof] / close[p].shift(5).loc[asof] - 1.0 for p in PRODUCTS])
        )
        row["mkt_r5"] = mkt_r5_legs
        row["long_r5_neu"] = feat[long_p]["r5"] - betas[long_p] * mkt_r5_legs
        row["short_r5_neu"] = feat[short_p]["r5"] - betas[short_p] * mkt_r5_legs
        row["gap_r5_neu"] = row["long_r5_neu"] - row["short_r5_neu"]
        mkt_r3 = float(
            np.mean([close[p].loc[asof] / close[p].shift(3).loc[asof] - 1.0 for p in PRODUCTS])
        )
        row["long_r3_neu"] = feat[long_p]["r3"] - betas[long_p] * mkt_r3
        row["short_r3_neu"] = feat[short_p]["r3"] - betas[short_p] * mkt_r3
        row["gap_r3_neu"] = row["long_r3_neu"] - row["short_r3_neu"]
        rows.append(row)
    panel = pd.DataFrame(rows)
    panel.to_csv(OUT / "hypothesis_days.csv", index=False)

    longs = panel["long"].tolist()
    shorts = panel["short"].tolist()
    long_seg = segments(longs)
    short_seg = segments(shorts)
    obs_gap = mean_gap(longs, shorts)

    # ----- H19 / original stickiness p -----
    gap_ge = 0
    turn_ge = 0
    obs_turn = (sum(a != b for a, b in zip(longs, longs[1:])) - sum(a != b for a, b in zip(shorts, shorts[1:]))) / 18
    for _ in range(REPS):
        sim_long = []
        sim_short = []
        for _day in range(19):
            a, b = rng.choice(PRODUCTS, size=2, replace=False)
            sim_long.append(str(a))
            sim_short.append(str(b))
        gap_ge += int(mean_gap(sim_long, sim_short) >= obs_gap - 1e-12)
        turn = (
            sum(x != y for x, y in zip(sim_long, sim_long[1:]))
            - sum(x != y for x, y in zip(sim_short, sim_short[1:]))
        ) / 18
        turn_ge += int(turn >= obs_turn - 1e-12)
    p_gap = gap_ge / REPS
    p_turn = turn_ge / REPS

    def block_boot(block: int) -> dict[str, float]:
        gaps = []
        n = len(panel)
        n_blocks = int(np.ceil(n / block))
        for _ in range(REPS):
            starts = rng.integers(0, n - block + 1, size=n_blocks)
            idx = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
            sample = panel.iloc[idx]
            gaps.append(mean_gap(sample["long"].tolist(), sample["short"].tolist()))
        gaps = np.array(gaps)
        return {
            "block": block,
            "mean": float(gaps.mean()),
            "p05": float(np.quantile(gaps, 0.05)),
            "p50": float(np.quantile(gaps, 0.50)),
            "p95": float(np.quantile(gaps, 0.95)),
            "share_le_0": float((gaps <= 0).mean()),
        }

    boot = [block_boot(block) for block in (2, 3, 5)]

    # Rolling halves for H21 within the only available tape.
    half = len(panel) // 2
    first = panel.iloc[:half]
    second = panel.iloc[half:]
    roll = {
        "first_n": int(len(first)),
        "first_gap": mean_gap(first["long"].tolist(), first["short"].tolist()),
        "second_n": int(len(second)),
        "second_gap": mean_gap(second["long"].tolist(), second["short"].tolist()),
    }

    # ----- H2 -----
    long_len = [n for _, n in long_seg]
    short_len = [n for _, n in short_seg]
    # Final run on each side is censored: 18 December has no following signal.
    long_cen = [False] * (len(long_len) - 1) + [True]
    short_cen = [False] * (len(short_len) - 1) + [True]
    chi, p_logrank = logrank(long_len, long_cen, short_len, short_cen)
    km_long = kaplan_meier(long_len, long_cen)
    km_short = kaplan_meier(short_len, short_cen)

    # Leave one short segment out: drop that run's days and recompute the mean gap
    # on the remaining tape. Also drop the two longest short runs.
    loo = []
    cursor = 0
    for product, length in short_seg:
        keep = [i for i in range(19) if not (cursor <= i < cursor + length)]
        sub_long = [longs[i] for i in keep]
        sub_short = [shorts[i] for i in keep]
        loo.append(
            {
                "dropped": f"{product}x{length}",
                "gap": mean_gap(sub_long, sub_short) if len(keep) >= 2 else float("nan"),
                "short_mean": float(np.mean([n for _, n in segments(sub_short)])) if len(keep) >= 2 else float("nan"),
                "long_mean": float(np.mean([n for _, n in segments(sub_long)])) if len(keep) >= 2 else float("nan"),
            }
        )
        cursor += length

    drop_idx = set()
    cursor = 0
    for product, length in short_seg:
        if (product, length) in (("CU", 5), ("PB", 3)):
            drop_idx.update(range(cursor, cursor + length))
        cursor += length
    keep = [i for i in range(19) if i not in drop_idx]
    drop_gap = mean_gap([longs[i] for i in keep], [shorts[i] for i in keep])

    # ----- H1: short-run length vs metal features at run start -----
    short_runs = []
    cursor = 0
    for product, length in short_seg:
        start = panel.iloc[cursor]
        short_runs.append(
            {
                "product": product,
                "length": length,
                "warrant": float(start["short_warrant"]),
                "prem": float(start["short_prem"]),
                "dollar": float(start["short_dollar"]),
                "hold": float(start["short_hold"]),
            }
        )
        cursor += length
    run_frame = pd.DataFrame(short_runs)
    h1_corr = {
        "warrant": float(run_frame["length"].corr(run_frame["warrant"], method="spearman")),
        "prem": float(run_frame["length"].corr(run_frame["prem"], method="spearman")),
        "dollar": float(run_frame["length"].corr(run_frame["dollar"], method="spearman")),
        "hold": float(run_frame["length"].corr(run_frame["hold"], method="spearman")),
    }

    # ----- H3: persistence of slow vs fast inputs on the chosen legs -----
    def ac1(series: pd.Series) -> float:
        return float(series.autocorr(lag=1))

    h3 = {}
    for product in PRODUCTS:
        w = warrant_rate[product].dropna()
        px = rets[product].dropna()
        h3[product] = {"warrant_ac1": ac1(w), "return_ac1": ac1(px)}
    # On days the short stays, did the short metal's warrant sign stay the same?
    short_stay_same_wsign = 0
    short_stay = 0
    long_stay_same_r1sign = 0
    long_stay = 0
    for i in range(1, 19):
        if shorts[i] == shorts[i - 1]:
            short_stay += 1
            prev_sign = np.sign(panel.loc[i - 1, "short_wrate"])
            now_sign = np.sign(panel.loc[i, "short_wrate"])
            short_stay_same_wsign += int(prev_sign == now_sign)
        if longs[i] == longs[i - 1]:
            long_stay += 1
            prev_sign = np.sign(panel.loc[i - 1, "long_r1"])
            now_sign = np.sign(panel.loc[i, "long_r1"])
            long_stay_same_r1sign += int(prev_sign == now_sign)

    # ----- H4: market state and segment continuation -----
    # A short continues on the next signal. Split handoffs by the asof market return.
    handoff = []
    for i in range(18):
        handoff.append(
            {
                "mkt_r1": float(panel.loc[i, "mkt_r1"]),
                "short_stay": int(shorts[i] == shorts[i + 1]),
                "long_stay": int(longs[i] == longs[i + 1]),
            }
        )
    hand = pd.DataFrame(handoff)
    down = hand[hand["mkt_r1"] < 0]
    up = hand[hand["mkt_r1"] >= 0]
    h4 = {
        "down_n": int(len(down)),
        "up_n": int(len(up)),
        "short_stay_down": float(down["short_stay"].mean()) if len(down) else float("nan"),
        "short_stay_up": float(up["short_stay"].mean()) if len(up) else float("nan"),
        "long_stay_down": float(down["long_stay"].mean()) if len(down) else float("nan"),
        "long_stay_up": float(up["long_stay"].mean()) if len(up) else float("nan"),
        "market_5d_neg_days": int((panel["mkt_r5"] < 0).sum()),
        "long_r5_neg": int((panel["long_r5"] < 0).sum()),
        "long_r5_neu_neg": int((panel["long_r5_neu"] < 0).sum()),
        "short_r5_neg": int((panel["short_r5"] < 0).sum()),
    }

    # ----- H6 configuration model -----
    appear = Counter(longs) + Counter(shorts)
    obs_pairs = list(zip(longs, shorts))
    obs_stats = pair_stats(obs_pairs)
    conf_top = []
    conf_hhi = []
    conf_ent = []
    failed = 0
    for _ in range(REPS):
        drawn = config_pairs(dict(appear), rng)
        if drawn is None:
            failed += 1
            continue
        stats = pair_stats(drawn)
        conf_top.append(stats["top3"])
        conf_hhi.append(stats["hhi"])
        conf_ent.append(stats["entropy"])
    conf_top = np.array(conf_top)
    h6 = {
        "margins": dict(appear),
        "obs": obs_stats,
        "n_ok": int(len(conf_top)),
        "failed": failed,
        "top3_p": float((conf_top >= obs_stats["top3"]).mean()) if len(conf_top) else float("nan"),
        "hhi_p": float((np.array(conf_hhi) >= obs_stats["hhi"]).mean()) if conf_hhi else float("nan"),
        "entropy_p": float((np.array(conf_ent) <= obs_stats["entropy"]).mean()) if conf_ent else float("nan"),
        "top3_mean": float(conf_top.mean()) if len(conf_top) else float("nan"),
        "hhi_mean": float(np.mean(conf_hhi)) if conf_hhi else float("nan"),
    }

    # Uniform pair null for the same statistics.
    uni_top = []
    for _ in range(REPS):
        drawn = []
        for _day in range(19):
            a, b = rng.choice(PRODUCTS, size=2, replace=False)
            drawn.append((str(a), str(b)))
        uni_top.append(pair_stats(drawn)["top3"])
    h6["uniform_top3_p"] = float((np.array(uni_top) >= obs_stats["top3"]).mean())
    h6["uniform_top3_mean"] = float(np.mean(uni_top))

    # ----- H7 / H9 spread z -----
    zpanel = pd.read_csv(OUT / "pair_corr_days.csv")
    zpanel["date"] = zpanel["date"].astype(str)
    merged = panel.merge(zpanel[["date", "z20", "abs_z20", "corr20"]], on="date", how="left")
    repeat = [False]
    reverse = [False]
    seen = {}
    for i, sig in enumerate(signals):
        direction = (sig["long"], sig["short"])
        unordered = tuple(sorted(direction))
        if i:
            repeat.append(direction == (signals[i - 1]["long"], signals[i - 1]["short"]))
            reverse.append(unordered in seen and seen[unordered] != direction)
        seen[unordered] = direction
    merged["repeat"] = repeat
    merged["reverse"] = reverse
    # The first day of a reverse pair is the day the opposite direction appears.
    h7 = {
        "repeat_abs_z_median": float(merged.loc[merged["repeat"], "abs_z20"].median()),
        "other_abs_z_median": float(merged.loc[~merged["repeat"], "abs_z20"].median()),
        "reverse_abs_z_median": float(merged.loc[merged["reverse"], "abs_z20"].median()),
        "nonreverse_abs_z_median": float(merged.loc[~merged["reverse"], "abs_z20"].median()),
        "repeat_n": int(merged["repeat"].sum()),
        "reverse_n": int(merged["reverse"].sum()),
        "long_cheap": int((merged["z20"] < 0).sum()),
        "reverse_long_cheap": int(((merged["reverse"]) & (merged["z20"] < 0)).sum()),
        "repeat_long_cheap": int(((merged["repeat"]) & (merged["z20"] < 0)).sum()),
    }
    if h7["repeat_n"] and h7["reverse_n"]:
        h7["repeat_vs_other_p"] = float(
            mannwhitneyu(
                merged.loc[merged["repeat"], "abs_z20"],
                merged.loc[~merged["repeat"], "abs_z20"],
                alternative="greater",
            ).pvalue
        )
        h7["reverse_vs_other_p"] = float(
            mannwhitneyu(
                merged.loc[merged["reverse"], "abs_z20"],
                merged.loc[~merged["reverse"], "abs_z20"],
                alternative="greater",
            ).pvalue
        )

    # Gap between reverse appearance and the previous appearance of that pair.
    last_seen = {}
    reverse_gaps = []
    repeat_gaps = []
    for i, sig in enumerate(signals):
        unordered = tuple(sorted((sig["long"], sig["short"])))
        direction = (sig["long"], sig["short"])
        if unordered in last_seen:
            prev_i, prev_dir = last_seen[unordered]
            gap = i - prev_i
            if direction != prev_dir:
                reverse_gaps.append(gap)
            else:
                repeat_gaps.append(gap)
        last_seen[unordered] = (i, direction)
    h9 = {
        "reverse_gaps": reverse_gaps,
        "repeat_gaps": repeat_gaps,
        "reverse_abs_z": merged.loc[merged["reverse"], "abs_z20"].tolist(),
        "repeat_abs_z": merged.loc[merged["repeat"], "abs_z20"].tolist(),
    }

    # ----- H8 pair frequency vs correlation -----
    corr_panel = pd.read_csv(OUT / "pair_corr_panel.csv")
    # Use median 20-day correlation of each unordered pair across signal asof dates.
    pair_freq = Counter(merged["pair"])
    corr_rows = []
    if {"pair", "corr20"}.issubset(corr_panel.columns):
        for pair, group in corr_panel.groupby("pair"):
            corr_rows.append(
                {
                    "pair": pair,
                    "freq": int(pair_freq.get(pair, 0)),
                    "corr20": float(group["corr20"].median()),
                }
            )
    else:
        # Fall back to the traded-day file only; rebuild from daily closes.
        asofs = pd.to_datetime(panel["asof"])
        for a, b in PAIRS:
            vals = []
            for asof in asofs:
                window = rets[[a, b]].loc[:asof].iloc[-20:].dropna()
                if len(window) == 20:
                    vals.append(float(window[a].corr(window[b])))
            key = "/".join(sorted((a, b)))
            # pair labels in earlier files may be unsorted or sorted; store both later
            corr_rows.append({"pair": key, "freq": int(pair_freq.get(key, 0)), "corr20": float(np.median(vals))})
    corr_frame = pd.DataFrame(corr_rows)
    # Normalize pair key to sorted slash form if needed.
    if corr_frame["freq"].sum() == 0:
        corr_frame["pair"] = corr_frame["pair"].map(lambda text: "/".join(sorted(str(text).replace("-", "/").split("/"))))
        corr_frame["freq"] = corr_frame["pair"].map(lambda key: int(pair_freq.get(key, 0)))
    h8 = {
        "spearman": float(corr_frame["freq"].corr(corr_frame["corr20"], method="spearman")),
        "rows": corr_frame.sort_values(["freq", "corr20"], ascending=False).to_dict(orient="records"),
    }

    # ----- H10 / H13 copper timing -----
    cu_rows = []
    for i, sig in enumerate(signals):
        day = sig["date"]
        asof = close.index[close.index.get_loc(day) - 1]
        side = "long" if sig["long"] == "CU" else "short" if sig["short"] == "CU" else "absent"
        loc = receipt.index.get_loc(asof)
        def rate_at(offset: int) -> float:
            pos = loc + offset
            if pos < 0 or pos >= len(receipt.index):
                return float("nan")
            stamp = receipt.index[pos]
            return float(warrant_rate.loc[stamp, "CU"])

        cu_rows.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "asof": asof.strftime("%Y-%m-%d"),
                "side": side,
                "w_m2": rate_at(-2),
                "w_m1": rate_at(-1),
                "w_0": rate_at(0),
                "w_p1": rate_at(1),
                "cu_r_asof": float(rets.loc[asof, "CU"]),
                "cu_hold_chg": float(hold.loc[asof, "CU"] / hold.shift(1).loc[asof, "CU"] - 1.0),
            }
        )
    cu = pd.DataFrame(cu_rows)
    cu.to_csv(OUT / "hypothesis_copper_timing.csv", index=False)
    traded_cu = cu[cu["side"] != "absent"]

    def side_split(col: str) -> dict[str, float]:
        short = traded_cu.loc[traded_cu["side"] == "short", col]
        long = traded_cu.loc[traded_cu["side"] == "long", col]
        return {
            "short_up": int((short > 0).sum()),
            "short_n": int(short.notna().sum()),
            "long_down": int((long < 0).sum()),
            "long_n": int(long.notna().sum()),
            "short_mean": float(short.mean()),
            "long_mean": float(long.mean()),
        }

    h10 = {col: side_split(col) for col in ("w_m2", "w_m1", "w_0", "w_p1")}

    # Lead-lag on the full copper daily window covering the warrants.
    cu_w = warrant_rate["CU"].dropna()
    cu_r = rets["CU"].dropna()
    cu_h = hold["CU"].pct_change().dropna()
    common = cu_w.index.intersection(cu_r.index).intersection(cu_h.index)
    lead = {}
    for lag in range(-3, 4):
        # lag > 0: warrant leads return by lag days, corr(w_t, r_{t+lag})
        w = cu_w.loc[common]
        r = cu_r.shift(-lag).loc[common]
        h = cu_h.shift(-lag).loc[common]
        aligned_r = pd.concat([w, r], axis=1).dropna()
        aligned_h = pd.concat([w, h], axis=1).dropna()
        lead[str(lag)] = {
            "warrant_vs_return": float(aligned_r.iloc[:, 0].corr(aligned_r.iloc[:, 1])),
            "warrant_vs_hold": float(aligned_h.iloc[:, 0].corr(aligned_h.iloc[:, 1])),
            "n": int(len(aligned_r)),
        }

    # ----- H11 copper warrant path vs other metals, and distance to January -----
    h11_path = []
    for stamp in receipt.index:
        if stamp < pd.Timestamp("2026-11-20") or stamp > pd.Timestamp("2026-12-18"):
            continue
        item = {"date": stamp.strftime("%Y-%m-%d")}
        for product in PRODUCTS:
            item[product] = float(receipt.loc[stamp, product])
        h11_path.append(item)
    cu_level = receipt["CU"].loc["2026-11-20":"2026-12-18"]
    h11 = {
        "cu_min": float(cu_level.min()),
        "cu_max": float(cu_level.max()),
        "cu_start": float(receipt.loc[pd.Timestamp("2026-11-20"), "CU"]),
        "cu_end": float(receipt["CU"].dropna().iloc[-1]),
        "cu_end_date": str(receipt["CU"].dropna().index[-1].date()),
        "other_max_over_min": {
            product: float(
                receipt[product].loc["2026-11-20":"2026-12-18"].max()
                / receipt[product].loc["2026-11-20":"2026-12-18"].min()
            )
            for product in PRODUCTS
        },
    }

    # ----- H12 inventory, which matches warrants in this cache -----
    h12 = {"inventory_equals_warrant": inv_match}

    # ----- H14 / H15 -----
    def gap_report(col: str) -> dict[str, float]:
        diff = panel[col]
        pos = int((diff > 0).sum())
        t_stat, t_two = ttest_1samp(diff, 0.0)
        return {
            "long_gt_short": pos,
            "mean": float(diff.mean()),
            "t": float(t_stat),
            "p_two": float(t_two),
            "sign_p": float(binomtest(pos, len(diff), 0.5, alternative="greater").pvalue),
        }

    h14 = {
        "raw_r1": gap_report("gap_r1"),
        "raw_r3": gap_report("gap_r3"),
        "raw_r5": gap_report("gap_r5"),
        "neu_r1": gap_report("gap_r1_neu"),
        "neu_r3": gap_report("gap_r3_neu"),
        "neu_r5": gap_report("gap_r5_neu"),
        "long_r5_neg": int((panel["long_r5"] < 0).sum()),
        "long_r5_neu_neg": int((panel["long_r5_neu"] < 0).sum()),
        "market_r5_neg": int((panel["mkt_r5"] < 0).sum()),
        "long_r5_neg_and_market_neg": int(((panel["long_r5"] < 0) & (panel["mkt_r5"] < 0)).sum()),
    }

    # H15: residual of r1 gap after r5 gap and market r1.
    y = panel["gap_r1"].to_numpy()
    x = np.column_stack(
        [
            np.ones(len(panel)),
            panel["gap_r5"].to_numpy(),
            panel["mkt_r1"].to_numpy(),
        ]
    )
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ beta
    # Also the uncontrolled sign count, and whether long r1 > short r1 after the long had weak r5.
    h15 = {
        "r1_gap": gap_report("gap_r1"),
        "coef_intercept": float(beta[0]),
        "coef_r5_gap": float(beta[1]),
        "coef_mkt": float(beta[2]),
        "resid_mean": float(resid.mean()),
        "resid_pos": int((resid > 0).sum()),
        "resid_t_p": float(ttest_1samp(resid, 0.0).pvalue),
        "corr_r1_r5": float(panel["gap_r1"].corr(panel["gap_r5"])),
        "long_r1_gt_and_long_r5_neg": int(((panel["gap_r1"] > 0) & (panel["long_r5"] < 0)).sum()),
    }

    # ----- H16 basis change -----
    h16 = {
        "prem_level": gap_report("gap_prem"),
        "prem_chg": gap_report("gap_prem_chg"),
        "short_prem_pos": int((panel["short_prem"] > 0).sum()),
        "prem_chg_vs_hold_gap_corr": float(panel["gap_prem_chg"].corr(panel["gap_r1"])),
    }

    # ----- H18 hold and volume before a short run ends -----
    end_rows = []
    stay_rows = []
    for i in range(18):
        item = {
            "date": panel.loc[i, "date"],
            "short": shorts[i],
            "hold_chg": float(panel.loc[i, "short_hold_chg"]),
            "vol_chg": float(panel.loc[i, "short_vol_chg"]),
            "wrate": float(panel.loc[i, "short_wrate"]),
        }
        if shorts[i] != shorts[i + 1]:
            end_rows.append(item)
        else:
            stay_rows.append(item)
    ends = pd.DataFrame(end_rows)
    stays = pd.DataFrame(stay_rows)
    h18 = {
        "end_n": int(len(ends)),
        "stay_n": int(len(stays)),
        "end_hold_chg_mean": float(ends["hold_chg"].mean()),
        "stay_hold_chg_mean": float(stays["hold_chg"].mean()),
        "end_vol_chg_mean": float(ends["vol_chg"].mean()),
        "stay_vol_chg_mean": float(stays["vol_chg"].mean()),
        "end_hold_down": int((ends["hold_chg"] < 0).sum()),
        "stay_hold_down": int((stays["hold_chg"] < 0).sum()),
    }
    if len(ends) and len(stays):
        h18["hold_p"] = float(mannwhitneyu(ends["hold_chg"], stays["hold_chg"], alternative="less").pvalue)
        h18["vol_p"] = float(mannwhitneyu(ends["vol_chg"], stays["vol_chg"], alternative="greater").pvalue)

    # ----- H20 multiple testing on the six earlier checks -----
    # Recompute the six primary p-values on this tape.
    r1_pos = int((panel["gap_r1"] > 0).sum())
    prem_pos = int((panel["gap_prem"] > 0).sum())
    # ATR not rebuilt here; use the earlier short-higher count only if needed.
    # Short ATR higher was 8/19, one-sided binomial greater is not the claim.
    # Use two-sided binomial vs 0.5 for the volatility check that short is higher.
    atr_short_higher = 8
    p_atr = float(binomtest(atr_short_higher, 19, 0.5, alternative="two-sided").pvalue)
    chi_pair = 18.1
    # Use the previously simulated pair p only as a label; recompute quickly.
    expected = np.full(15, 19 / 15)
    chi_ge = 0
    for _ in range(REPS):
        draw = rng.integers(0, 15, size=19)
        sim = np.bincount(draw, minlength=15)
        sim_chi = float(((sim - expected) ** 2 / expected).sum())
        chi_ge += int(sim_chi >= chi_pair - 1e-12)
    p_pair = chi_ge / REPS
    cu_short = traded_cu[traded_cu["side"] == "short"]
    cu_long = traded_cu[traded_cu["side"] == "long"]
    table = [
        [int((cu_short["w_0"] > 0).sum()), int((cu_short["w_0"] <= 0).sum())],
        [int((cu_long["w_0"] > 0).sum()), int((cu_long["w_0"] <= 0).sum())],
    ]
    p_cu = float(fisher_exact(table, alternative="greater").pvalue)
    family = [
        ("short_mean_gap", p_gap),
        ("pair_chi", p_pair),
        ("r1_long_stronger", float(binomtest(r1_pos, 19, 0.5, alternative="greater").pvalue)),
        ("copper_warrant_side", p_cu),
        ("spot_premium_long_higher", float(binomtest(prem_pos, 19, 0.5, alternative="greater").pvalue)),
        ("short_atr_higher", p_atr),
    ]
    raw_p = [p for _, p in family]
    fdr = bh_adjust(raw_p)
    bonf = [min(1.0, p * len(family)) for p in raw_p]
    h20 = [
        {"name": name, "p": p, "fdr": f, "bonferroni": b}
        for (name, p), f, b in zip(family, fdr, bonf)
    ]

    # Missing pairs and their median correlation, for H22 description only.
    seen_pairs = set(tuple(sorted((a, b))) for a, b in zip(longs, shorts))
    missing = ["/".join(pair) for pair in PAIRS if pair not in seen_pairs]

    summary = {
        "inventory_equals_warrant": inv_match,
        "segments": {"long": long_seg, "short": short_seg},
        "obs_gap": obs_gap,
        "p_gap": p_gap,
        "p_turn": p_turn,
        "boot": boot,
        "roll": roll,
        "h2": {
            "long_median": float(np.median(long_len)),
            "short_median": float(np.median(short_len)),
            "long_q75": float(np.quantile(long_len, 0.75)),
            "short_q75": float(np.quantile(short_len, 0.75)),
            "long_max": int(max(long_len)),
            "short_max": int(max(short_len)),
            "long_len": long_len,
            "short_len": short_len,
            "logrank_chi": chi,
            "logrank_p": p_logrank,
            "km_long": km_long,
            "km_short": km_short,
            "loo": loo,
            "drop_cu_pb_gap": drop_gap,
            "drop_cu_pb_n": len(keep),
        },
        "h1_corr": h1_corr,
        "h1_runs": short_runs,
        "h3_ac": h3,
        "h3_stay": {
            "short_stay": short_stay,
            "short_stay_same_wsign": short_stay_same_wsign,
            "long_stay": long_stay,
            "long_stay_same_r1sign": long_stay_same_r1sign,
        },
        "h4": h4,
        "h6": h6,
        "h7": h7,
        "h8": h8,
        "h9": h9,
        "h10": h10,
        "h11": h11,
        "h12": h12,
        "h13": lead,
        "h14": h14,
        "h15": h15,
        "h16": h16,
        "h18": h18,
        "h20": h20,
        "missing_pairs": missing,
        "untestable": {
            "H5": "no strategy logs or discretionary exit rules",
            "H10_timestamp": "warrant files have dates, not announcement clock times",
            "H13_intraday": "no intraday warrant or open-interest path",
            "H17": "no bid-ask or impact-cost series",
            "H21": "signal file still ends on 2026-12-18; no second delivery month of signals",
            "H8_cross_sector": "the universe is six metals in one sector",
        },
    }
    (OUT / "hypothesis_h1_h22.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")

    print("INV MATCH", inv_match)
    print("GAP", obs_gap, "p", p_gap, "turn p", p_turn)
    print("BOOT", boot)
    print("ROLL", roll)
    print("H2 medians", summary["h2"]["long_median"], summary["h2"]["short_median"], "logrank", chi, p_logrank)
    print("H2 lengths long", long_len, "short", short_len)
    print("H2 drop gap", drop_gap, "loo", loo)
    print("KM long", km_long)
    print("KM short", km_short)
    print("H1", h1_corr, short_runs)
    print("H3", h3, summary["h3_stay"])
    print("H4", h4)
    print("H6", {k: h6[k] for k in h6 if k != "margins"}, "margins", h6["margins"])
    print("H7", h7)
    print("H8", h8["spearman"], h8["rows"])
    print("H9", h9)
    print("H10", h10)
    print("H11", h11)
    print("H13", lead)
    print("H14", h14)
    print("H15", h15)
    print("H16", h16)
    print("H18", h18)
    print("H20", h20)
    print("MISSING", missing)
    print("CU TIMING")
    print(cu.to_string(index=False))


if __name__ == "__main__":
    main()
