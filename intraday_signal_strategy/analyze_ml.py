# -*- coding: utf-8 -*-
"""Walk-forward model of the published pair, using the guessed factors.

Each metal is scored from features known before the 21:00 open. The long leg
is the highest score and the short leg is the lowest. The model is refit on
earlier sessions only, so a prediction never sees the day it is scored on.

    python analyze_ml.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
PRODUCTS = ("CU", "AL", "ZN", "PB", "NI", "SN")
CHANCE = 1.0 / 30.0
MIN_TRAIN = 6
RIDGE_ALPHA = 10.0
N_PERM = 400
SEED = 20261221

# Every factor that is present on all 19 signal days. Minute-bar factors are
# missing before December and are left out of the main model.
FULL = [
    "gap_1",
    "gap_3",
    "basis",
    "curve",
    "inv_chg_1",
    "inv_chg_5",
    "inv_vs_20",
    "cc_1",
    "cc_5",
    "cc_10",
    "cc_20",
    "rsi_14",
    "ma_20",
    "range_20",
    "day_ret",
    "vol_5",
    "vol_20",
    "iv",
    "iv_chg_1",
    "iv_minus_rv",
]
# Chosen after the within-pair counts on this same tape. Reported apart from
# the full model, because the feature list already saw these 19 days.
TILT = ["inv_chg_1", "cc_1", "cc_10", "day_ret"]


def load_panel() -> tuple[pd.DataFrame, list[pd.Timestamp]]:
    panel = pd.read_csv(OUT / "factor_panel.csv", parse_dates=["date", "asof"])
    dates = sorted(panel["date"].unique())
    return panel, dates


def labels_from_panel(panel: pd.DataFrame) -> dict:
    # The panel has no label column. Rebuild labels from the signal file.
    import sys

    sys.path.insert(0, str(ROOT.parent))
    import signal_rules

    found = signal_rules.parse_signals((ROOT / "signals.txt").read_text(encoding="utf-8"))
    labels = {}
    for item in found:
        labels[pd.Timestamp(item["trade_date"])] = (item["long"]["product"], item["short"]["product"])
    return labels


def zscore_day(panel: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    out = panel.copy()
    for feature in features:
        def _z(series: pd.Series) -> pd.Series:
            scale = series.std(ddof=0)
            if not np.isfinite(scale) or scale == 0:
                return pd.Series(0.0, index=series.index)
            return (series - series.mean()) / scale

        out[feature] = out.groupby("date")[feature].transform(_z).fillna(0.0)
    return out


def design(panel: pd.DataFrame, dates: list, features: list[str], labels: dict) -> tuple[np.ndarray, np.ndarray, list]:
    rows = []
    target = []
    meta = []
    for day in dates:
        part = panel.loc[panel["date"] == day].set_index("product").loc[list(PRODUCTS)]
        long_p, short_p = labels[pd.Timestamp(day)]
        for product in PRODUCTS:
            rows.append(part.loc[product, features].to_numpy(dtype=float))
            if product == long_p:
                target.append(1.0)
            elif product == short_p:
                target.append(-1.0)
            else:
                target.append(0.0)
            meta.append((pd.Timestamp(day), product))
    return np.vstack(rows), np.asarray(target), meta


def pick(scores: dict[str, float]) -> tuple[str, str]:
    ordered = sorted(PRODUCTS, key=lambda p: (-scores[p], p))
    long_p = ordered[0]
    short_p = ordered[-1]
    return long_p, short_p


def fit_predict(model_name: str, x_train, y_train, x_day) -> np.ndarray:
    if model_name == "ridge":
        model = Ridge(alpha=RIDGE_ALPHA, fit_intercept=True)
    else:
        model = RandomForestRegressor(
            n_estimators=300,
            max_depth=2,
            min_samples_leaf=4,
            random_state=SEED,
        )
    model.fit(x_train, y_train)
    return model.predict(x_day)


def walk_forward(panel, dates, features, labels, model_name: str) -> pd.DataFrame:
    zpanel = zscore_day(panel, features)
    x, y, meta = design(zpanel, dates, features, labels)
    rows = []
    for i, day in enumerate(dates):
        if i < MIN_TRAIN:
            continue
        train_mask = np.array([meta[k][0] < pd.Timestamp(day) for k in range(len(meta))])
        day_mask = np.array([meta[k][0] == pd.Timestamp(day) for k in range(len(meta))])
        pred = fit_predict(model_name, x[train_mask], y[train_mask], x[day_mask])
        scores = {product: float(pred[j]) for j, product in enumerate(PRODUCTS)}
        long_p, short_p = pick(scores)
        actual_long, actual_short = labels[pd.Timestamp(day)]
        rows.append(
            {
                "date": pd.Timestamp(day).date().isoformat(),
                "model": model_name,
                "features": "tilt" if features == TILT else "full",
                "pred_long": long_p,
                "pred_short": short_p,
                "long": actual_long,
                "short": actual_short,
                "exact": int(long_p == actual_long and short_p == actual_short),
                "unordered": int({long_p, short_p} == {actual_long, actual_short}),
                "long_hit": int(long_p == actual_long),
                "short_hit": int(short_p == actual_short),
            }
        )
    return pd.DataFrame(rows)


def fit_all_predict(panel, dates, features, labels, model_name: str, holdout: pd.Timestamp | None) -> pd.DataFrame:
    """In-sample if holdout is None. Leave-one-out if holdout is a date."""
    zpanel = zscore_day(panel, features)
    x, y, meta = design(zpanel, dates, features, labels)
    rows = []
    eval_dates = dates if holdout is None else [holdout]
    for day in eval_dates:
        if holdout is None:
            train_mask = np.ones(len(meta), dtype=bool)
        else:
            train_mask = np.array([meta[k][0] != pd.Timestamp(day) for k in range(len(meta))])
        day_mask = np.array([meta[k][0] == pd.Timestamp(day) for k in range(len(meta))])
        pred = fit_predict(model_name, x[train_mask], y[train_mask], x[day_mask])
        scores = {product: float(pred[j]) for j, product in enumerate(PRODUCTS)}
        long_p, short_p = pick(scores)
        actual_long, actual_short = labels[pd.Timestamp(day)]
        rows.append(
            {
                "date": pd.Timestamp(day).date().isoformat(),
                "pred_long": long_p,
                "pred_short": short_p,
                "long": actual_long,
                "short": actual_short,
                "exact": int(long_p == actual_long and short_p == actual_short),
                "long_hit": int(long_p == actual_long),
                "short_hit": int(short_p == actual_short),
                "unordered": int({long_p, short_p} == {actual_long, actual_short}),
            }
        )
    return pd.DataFrame(rows)


def summarize(frame: pd.DataFrame) -> dict:
    n = len(frame)
    exact = int(frame["exact"].sum())
    return {
        "n": n,
        "exact": exact,
        "exact_p": float(binomtest(exact, n, CHANCE, alternative="greater").pvalue) if n else None,
        "unordered": int(frame["unordered"].sum()),
        "long": int(frame["long_hit"].sum()),
        "short": int(frame["short_hit"].sum()),
    }


def permute_walk(panel, dates, features, labels, observed: int) -> dict:
    rng = np.random.default_rng(SEED)
    pairs = [labels[pd.Timestamp(day)] for day in dates]
    hits = []
    for _ in range(N_PERM):
        order = rng.permutation(len(pairs))
        shuffled = {pd.Timestamp(dates[i]): pairs[order[i]] for i in range(len(dates))}
        frame = walk_forward(panel, dates, features, shuffled, "ridge")
        hits.append(int(frame["exact"].sum()))
    hits = np.asarray(hits)
    return {
        "n_perm": N_PERM,
        "mean_exact": float(hits.mean()),
        "p_ge_observed": float(np.mean(hits >= observed)),
        "max_exact": int(hits.max()),
    }


def main() -> None:
    panel, dates = load_panel()
    labels = labels_from_panel(panel)
    results = {}
    detail = []

    for feature_name, features in (("full", FULL), ("tilt", TILT)):
        for model_name in ("ridge", "forest"):
            walked = walk_forward(panel, dates, features, labels, model_name)
            walked["features"] = feature_name
            detail.append(walked)
            key = f"walk_{model_name}_{feature_name}"
            results[key] = summarize(walked)
            print(key, results[key])

            ins = fit_all_predict(panel, dates, features, labels, model_name, None)
            results[f"insample_{model_name}_{feature_name}"] = summarize(ins)
            print(f"insample_{model_name}_{feature_name}", results[f"insample_{model_name}_{feature_name}"])

            loo_rows = []
            for day in dates:
                loo_rows.append(fit_all_predict(panel, dates, features, labels, model_name, pd.Timestamp(day)))
            loo = pd.concat(loo_rows, ignore_index=True)
            results[f"loo_{model_name}_{feature_name}"] = summarize(loo)
            print(f"loo_{model_name}_{feature_name}", results[f"loo_{model_name}_{feature_name}"])

    # Persist baseline on the same walk-forward dates.
    persist_rows = []
    for i, day in enumerate(dates):
        if i < MIN_TRAIN:
            continue
        prev = labels[pd.Timestamp(dates[i - 1])]
        actual = labels[pd.Timestamp(day)]
        persist_rows.append(
            {
                "exact": int(prev == actual),
                "unordered": int(set(prev) == set(actual)),
                "long_hit": int(prev[0] == actual[0]),
                "short_hit": int(prev[1] == actual[1]),
            }
        )
    results["walk_persist"] = summarize(pd.DataFrame(persist_rows))
    print("walk_persist", results["walk_persist"])

    observed = results["walk_ridge_full"]["exact"]
    print("permuting ridge full...")
    results["perm_ridge_full"] = permute_walk(panel, dates, FULL, labels, observed)
    print("perm_ridge_full", results["perm_ridge_full"])

    # Coefficients from a ridge fit on every day, for reading only.
    zpanel = zscore_day(panel, FULL)
    x, y, _ = design(zpanel, dates, FULL, labels)
    ridge = Ridge(alpha=RIDGE_ALPHA, fit_intercept=True)
    ridge.fit(x, y)
    coefs = {feature: float(coef) for feature, coef in zip(FULL, ridge.coef_)}
    results["ridge_full_coef_insample"] = coefs

    out = pd.concat(detail, ignore_index=True)
    out.to_csv(OUT / "ml_walkforward.csv", index=False)
    (OUT / "ml_summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(out.loc[out["model"].eq("ridge") & out["features"].eq("full")].to_string(index=False))
    print("wrote", OUT / "ml_summary.json")


if __name__ == "__main__":
    main()
