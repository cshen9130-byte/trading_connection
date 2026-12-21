# -*- coding: utf-8 -*-
"""Test a stacked-rule reading of the published pairs.

Each day has 30 ordered long/short pairs. A rule stack keeps a pair only
when every rule in the stack is true. The checks are:

- whether the published pair survives
- how many of the 30 pairs survive
- whether yesterday's pair is rejected on the days the signal changed

Rules use the previous session only. Thresholds are median splits or
within-pair comparisons, not values fitted to the hit rate.

    python analyze_rule_stack.py
"""
from __future__ import annotations

import json
import sys
from itertools import permutations
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
ORDERED = list(permutations(PRODUCTS, 2))


def load_signals() -> list[dict]:
    found = signal_rules.parse_signals((ROOT / "signals.txt").read_text(encoding="utf-8"))
    by_date = {}
    for item in found:
        by_date[item["trade_date"]] = {
            "date": item["trade_date"],
            "long": item["long"]["product"],
            "short": item["short"]["product"],
        }
    return [by_date[k] for k in sorted(by_date)]


def median_flags(values: dict[str, float], high: bool) -> dict[str, bool]:
    med = float(np.median(list(values.values())))
    if high:
        return {p: values[p] >= med for p in PRODUCTS}
    return {p: values[p] <= med for p in PRODUCTS}


def main() -> None:
    signals = load_signals()
    factors = pd.read_csv(OUT / "factor_panel.csv")
    skew = pd.read_csv(OUT / "guess2_panel.csv")
    warrant = pd.read_csv(OUT / "warrant_by_metal_days.csv")
    corr = pd.read_csv(OUT / "pair_corr_panel.csv")

    day_rows = []
    pair_rows = []
    for i, sig in enumerate(signals):
        date = sig["date"]
        f = factors[factors["date"] == date].set_index("product")
        s = skew[skew["date"] == date].set_index("product")
        w = warrant[warrant["date"] == date].set_index("product")
        c = corr[corr["date"] == date].copy()
        c["key"] = c["pair"]
        corr_map = {}
        for _, row in c.iterrows():
            a, b = str(row["pair"]).split("/")
            corr_map[tuple(sorted((a, b)))] = float(row["corr20"])
        corr_med = float(np.median(list(corr_map.values())))

        cc1 = {p: float(f.loc[p, "cc_1"]) for p in PRODUCTS}
        cc10 = {p: float(f.loc[p, "cc_10"]) for p in PRODUCTS}
        inv = {p: float(f.loc[p, "inv_chg_1"]) for p in PRODUCTS}
        sk = {p: float(s.loc[p, "skew_20"]) for p in PRODUCTS}
        wr = {p: float(w.loc[p, "rate"]) for p in PRODUCTS}
        strong = median_flags(cc1, high=True)
        weak10 = median_flags(cc10, high=False)

        prev = signals[i - 1] if i else None
        published = (sig["long"], sig["short"])

        survivors = {name: [] for name in (
            "within_momentum",
            "within_skew",
            "within_inventory",
            "within_warrant",
            "within_all",
            "cross_long",
            "cross_then_within",
            "warrant_side",
            "corr_median",
            "stack_no_persist",
            "persist_short_then_stack",
            "stack_then_prefer_yesterday_short",
        )}

        scored = []
        for long_p, short_p in ORDERED:
            rules = {
                "w_cc1": cc1[long_p] > cc1[short_p],
                "w_cc10": cc10[long_p] < cc10[short_p],
                "w_skew": sk[long_p] < sk[short_p],
                "w_inv": inv[long_p] < inv[short_p],
                "w_warrant": wr[long_p] < wr[short_p],
                "cross_long": bool(strong[long_p] and weak10[long_p]),
                "short_warrant_up": wr[short_p] > 0,
                "long_cu_sn_warrant_down": (long_p not in ("CU", "SN")) or (wr[long_p] < 0),
                "corr_median": corr_map[tuple(sorted((long_p, short_p)))] >= corr_med,
                "persist_short": bool(prev and short_p == prev["short"]),
                "persist_pair": bool(prev and long_p == prev["long"] and short_p == prev["short"]),
            }
            score = sum(rules[k] for k in ("w_cc1", "w_cc10", "w_skew", "w_inv", "w_warrant"))
            scored.append((score, long_p, short_p, rules))
            pair_rows.append(
                {
                    "date": date,
                    "long": long_p,
                    "short": short_p,
                    "published": int((long_p, short_p) == published),
                    "score": score,
                    **{k: int(v) for k, v in rules.items()},
                }
            )

            if rules["w_cc1"] and rules["w_cc10"]:
                survivors["within_momentum"].append((long_p, short_p))
            if rules["w_skew"]:
                survivors["within_skew"].append((long_p, short_p))
            if rules["w_inv"]:
                survivors["within_inventory"].append((long_p, short_p))
            if rules["w_warrant"]:
                survivors["within_warrant"].append((long_p, short_p))
            if rules["w_cc1"] and rules["w_cc10"] and rules["w_skew"] and rules["w_inv"] and rules["w_warrant"]:
                survivors["within_all"].append((long_p, short_p))
            if rules["cross_long"]:
                survivors["cross_long"].append((long_p, short_p))
            if rules["cross_long"] and rules["w_cc1"] and rules["w_cc10"] and rules["w_skew"]:
                survivors["cross_then_within"].append((long_p, short_p))
            if rules["short_warrant_up"] and rules["long_cu_sn_warrant_down"]:
                survivors["warrant_side"].append((long_p, short_p))
            if rules["corr_median"]:
                survivors["corr_median"].append((long_p, short_p))
            stack = (
                rules["cross_long"]
                and rules["w_cc1"]
                and rules["w_cc10"]
                and rules["w_skew"]
                and rules["w_inv"]
                and rules["w_warrant"]
                and rules["corr_median"]
            )
            if stack:
                survivors["stack_no_persist"].append((long_p, short_p))
            if stack and (prev is None or rules["persist_short"]):
                survivors["persist_short_then_stack"].append((long_p, short_p))

        # Persistence as a tie-break: if yesterday's short still has a stacked pair, keep only those.
        if prev is not None:
            kept = [pair for pair in survivors["stack_no_persist"] if pair[1] == prev["short"]]
            survivors["stack_then_prefer_yesterday_short"] = kept if kept else survivors["stack_no_persist"]
        else:
            survivors["stack_then_prefer_yesterday_short"] = list(survivors["stack_no_persist"])

        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        best = scored[0][0]
        top = [(a, b) for score, a, b, _ in scored if score == best]
        pub_score = next(score for score, a, b, _ in scored if (a, b) == published)
        pub_rank = 1 + sum(score > pub_score for score, _, _, _ in scored)

        # Yesterday pair versus the within-pair stack, on change days.
        yday_passes = None
        if prev is not None:
            yday = (prev["long"], prev["short"])
            yday_rules = next(rules for _, a, b, rules in scored if (a, b) == yday)
            yday_passes = bool(
                yday_rules["w_cc1"]
                and yday_rules["w_cc10"]
                and yday_rules["w_skew"]
                and yday_rules["w_inv"]
                and yday_rules["w_warrant"]
            )

        row = {
            "date": date,
            "long": sig["long"],
            "short": sig["short"],
            "short_changed": int(prev is not None and sig["short"] != prev["short"]),
            "pair_changed": int(prev is not None and published != (prev["long"], prev["short"])),
            "pub_score": pub_score,
            "pub_rank": pub_rank,
            "top_score": best,
            "n_top": len(top),
            "published_is_top": int(published in top),
            "yday_passes_within": yday_passes,
            "long_cc1_strong": int(strong[sig["long"]]),
            "long_cc10_weak": int(weak10[sig["long"]]),
        }
        for name, kept in survivors.items():
            row[f"n_{name}"] = len(kept)
            row[f"hit_{name}"] = int(published in kept)
            row[f"kept_{name}"] = " ".join(f"{a}/{b}" for a, b in kept)
        day_rows.append(row)

    days = pd.DataFrame(day_rows)
    pairs = pd.DataFrame(pair_rows)
    days.to_csv(OUT / "rule_stack_days.csv", index=False)
    pairs.to_csv(OUT / "rule_stack_pairs.csv", index=False)

    stacks = [
        "within_momentum",
        "within_skew",
        "within_inventory",
        "within_warrant",
        "within_all",
        "cross_long",
        "cross_then_within",
        "warrant_side",
        "corr_median",
        "stack_no_persist",
        "persist_short_then_stack",
        "stack_then_prefer_yesterday_short",
    ]
    summary = []
    for name in stacks:
        hit = int(days[f"hit_{name}"].sum())
        # First day has no persistence history; persist stack is scored on 18 days.
        n = int(days[f"hit_{name}"].notna().sum())
        if name == "persist_short_then_stack":
            sub = days.iloc[1:]
            hit = int(sub[f"hit_{name}"].sum())
            n = int(len(sub))
            mean_n = float(sub[f"n_{name}"].mean())
            empty = int((sub[f"n_{name}"] == 0).sum())
        else:
            mean_n = float(days[f"n_{name}"].mean())
            empty = int((days[f"n_{name}"] == 0).sum())
        summary.append(
            {
                "stack": name,
                "published_survives": hit,
                "days": n,
                "mean_survivors": mean_n,
                "days_with_zero_survivors": empty,
                "random_survive_rate": mean_n / 30.0,
            }
        )
    summary_frame = pd.DataFrame(summary)
    summary_frame.to_csv(OUT / "rule_stack_summary.csv", index=False)

    # Ablation of the within-pair stack: drop one rule at a time.
    ablation = []
    rule_cols = ["w_cc1", "w_cc10", "w_skew", "w_inv", "w_warrant"]
    for drop in [None, *rule_cols]:
        hits = 0
        sizes = []
        for date, group in pairs.groupby("date"):
            keep = group
            for col in rule_cols:
                if col == drop:
                    continue
                keep = keep[keep[col] == 1]
            sizes.append(len(keep))
            hits += int(((keep["published"] == 1)).any())
        ablation.append(
            {
                "dropped": drop or "none",
                "published_survives": hits,
                "mean_survivors": float(np.mean(sizes)),
            }
        )

    change = days.iloc[1:]
    change_days = change[change["short_changed"] == 1]
    stay_days = change[change["short_changed"] == 0]
    persist_check = {
        "short_change_days": int(len(change_days)),
        "short_stay_days": int(len(stay_days)),
        "yday_pair_passes_within_on_change": int(change_days["yday_passes_within"].fillna(False).sum()),
        "yday_pair_passes_within_on_stay": int(stay_days["yday_passes_within"].fillna(False).sum()),
        "published_top_score": int(days["published_is_top"].sum()),
        "mean_published_rank": float(days["pub_rank"].mean()),
        "mean_published_score": float(days["pub_score"].mean()),
        "cross_long_hit": int(((days["long_cc1_strong"] == 1) & (days["long_cc10_weak"] == 1)).sum()),
    }

    payload = {
        "summary": summary,
        "ablation": ablation,
        "persist_check": persist_check,
    }
    (OUT / "rule_stack_summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(summary_frame.to_string(index=False))
    print("ABLATION")
    print(pd.DataFrame(ablation).to_string(index=False))
    print("PERSIST", persist_check)
    print("DAY")
    cols = [
        "date",
        "long",
        "short",
        "pub_score",
        "pub_rank",
        "n_top",
        "published_is_top",
        "n_within_all",
        "hit_within_all",
        "n_stack_no_persist",
        "hit_stack_no_persist",
        "n_warrant_side",
        "hit_warrant_side",
        "yday_passes_within",
        "short_changed",
    ]
    print(days[cols].to_string(index=False))
    print("CROSS LONG", persist_check["cross_long_hit"], "/ 19")
    print("published score distribution")
    print(days["pub_score"].value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
