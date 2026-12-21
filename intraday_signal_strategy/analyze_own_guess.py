# -*- coding: utf-8 -*-
"""Test one short-first guess against the 19 published pairs.

Guess:
1. Short copper when the previous session's copper warrant change is above
   10 percent. On this tape every smaller positive copper change is at most
   5.2 percent, and every short-copper day is at least 43 percent.
2. Otherwise keep yesterday's short, unless that short was copper.
3. If there is no short to keep, short the non-copper metal with the largest
   warrant increase.
4. Long copper when copper is not the short and copper had the largest
   warrant decline of the six.
5. Otherwise long yesterday's long if it is not today's short; if that long
   is unavailable, long the remaining metal with the largest warrant decline.

The 10 percent cutoff sits inside a gap on this same tape. The test reports
that, and it also scores the short leg and the long leg separately.

    python analyze_own_guess.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import signal_rules  # noqa: E402

OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
CUTOFF = 0.10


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


def pick_short(rates: dict[str, float], prev_short: str | None) -> str:
    if rates["CU"] > CUTOFF:
        return "CU"
    if prev_short is not None and prev_short != "CU":
        return prev_short
    candidates = [p for p in PRODUCTS if p != "CU"]
    return max(candidates, key=lambda p: (rates[p], p))


def pick_long(rates: dict[str, float], short: str, prev_long: str | None) -> str:
    if short != "CU" and rates["CU"] < 0 and rates["CU"] == min(rates.values()):
        return "CU"
    if prev_long is not None and prev_long != short:
        return prev_long
    candidates = [p for p in PRODUCTS if p != short]
    return min(candidates, key=lambda p: (rates[p], p))


def main() -> None:
    signals = load_signals()
    warrant = pd.read_csv(OUT / "warrant_by_metal_days.csv")
    rows = []
    free_short = None
    free_long = None
    for i, sig in enumerate(signals):
        day = warrant[warrant["date"] == sig["date"]].set_index("product")
        rates = {p: float(day.loc[p, "rate"]) for p in PRODUCTS}
        prev = signals[i - 1] if i else None

        # Teacher forcing: yesterday's published legs are known.
        tf_short = pick_short(rates, None if prev is None else prev["short"])
        tf_long = pick_long(rates, tf_short, None if prev is None else prev["long"])
        if tf_long == tf_short:
            tf_long = min((p for p in PRODUCTS if p != tf_short), key=lambda p: (rates[p], p))

        # Free run: yesterday's predicted legs are fed forward.
        fr_short = pick_short(rates, free_short)
        fr_long = pick_long(rates, fr_short, free_long)
        if fr_long == fr_short:
            fr_long = min((p for p in PRODUCTS if p != fr_short), key=lambda p: (rates[p], p))
        free_short, free_long = fr_short, fr_long

        # Partner only: short is the published short, long rule still applied.
        partner = pick_long(rates, sig["short"], None if prev is None else prev["long"])
        if partner == sig["short"]:
            partner = min((p for p in PRODUCTS if p != sig["short"]), key=lambda p: (rates[p], p))

        rows.append(
            {
                "date": sig["date"],
                "long": sig["long"],
                "short": sig["short"],
                "cu_warrant": rates["CU"],
                "tf_long": tf_long,
                "tf_short": tf_short,
                "tf_short_hit": int(tf_short == sig["short"]),
                "tf_long_hit": int(tf_long == sig["long"]),
                "tf_pair_hit": int(tf_long == sig["long"] and tf_short == sig["short"]),
                "fr_long": fr_long,
                "fr_short": fr_short,
                "fr_pair_hit": int(fr_long == sig["long"] and fr_short == sig["short"]),
                "partner_long": partner,
                "partner_hit": int(partner == sig["long"]),
                "copper_short_rule": int(rates["CU"] > CUTOFF),
            }
        )

    days = pd.DataFrame(rows)
    days.to_csv(OUT / "own_guess_days.csv", index=False)

    # Cutoff sensitivity: any cutoff inside the observed gap should match.
    sens = []
    for cutoff in (0.06, 0.10, 0.20, 0.40, 0.50):
        pred = days["cu_warrant"] > cutoff
        actual = days["short"] == "CU"
        sens.append(
            {
                "cutoff": cutoff,
                "match_copper_short": int((pred == actual).sum()),
                "pred_days": int(pred.sum()),
            }
        )

    summary = {
        "teacher_short": int(days["tf_short_hit"].sum()),
        "teacher_long": int(days["tf_long_hit"].sum()),
        "teacher_pair": int(days["tf_pair_hit"].sum()),
        "free_pair": int(days["fr_pair_hit"].sum()),
        "partner_given_true_short": int(days["partner_hit"].sum()),
        "copper_short_days": int((days["short"] == "CU").sum()),
        "copper_short_rule_days": int(days["copper_short_rule"].sum()),
        "sensitivity": sens,
        "baselines": {"pair": "1/30", "short": "1/6", "long": "1/6"},
    }
    (OUT / "own_guess_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(days.to_string(index=False))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
