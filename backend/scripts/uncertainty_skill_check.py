"""
Step 4: Measure quantile ML uncertainty skill against constant-band baselines.

Compares on held-out simulated EVs AND the 16 Autocar India road tests:
  1. Constant ratio band:  e0 * (1 + q10/q90 residual offset from train EVs)
  2. Constant Wh/km band:  e0 + q10/q90 residual offset from train EVs
  3. Current double-quantiled model (pinball tau=0.10/0.90 fitted on p10/p90_ratio)
  4. Fix A: L2 (squared_error) regression on p10_ratio / p50_ratio / p90_ratio
  5. Fix B: Pinball quantile regression (tau=0.10/0.50/0.90) directly on mc_sample_ratio

Usage:
    cd backend
    python scripts/uncertainty_skill_check.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

_BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.core.ml.train import (
    FEATURE_COLS,
    RATIO_EXTRA_FEATURES,
    _enforce_sorted_quantiles,
    _pinball_loss,
)


def _winkler_score(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, alpha: float = 0.20) -> float:
    width = hi - lo
    penalty = np.where(
        y < lo,
        (2.0 / alpha) * (lo - y),
        np.where(y > hi, (2.0 / alpha) * (y - hi), 0.0),
    )
    return float(np.mean(width + penalty))


def _evaluate(
    name: str,
    y_true: np.ndarray,
    lo: np.ndarray,
    hi: np.ndarray,
    w_true: np.ndarray | None = None,
    baseline_winkler: float | None = None,
) -> dict:
    pb = 0.5 * (_pinball_loss(y_true, lo, 0.10) + _pinball_loss(y_true, hi, 0.90))
    wk = _winkler_score(y_true, lo, hi, alpha=0.20)
    cov = float(np.mean((y_true >= lo) & (y_true <= hi)))
    mw = float(np.mean(hi - lo))
    skill_pct = (
        round((1.0 - wk / baseline_winkler) * 100.0, 2)
        if baseline_winkler and baseline_winkler > 0
        else 0.0
    )
    out = {
        "method": name,
        "coverage": round(cov, 4),
        "mean_width_wh_km": round(mw, 2),
        "pinball_avg": round(pb, 4),
        "winkler_20": round(wk, 3),
        "winkler_skill_vs_const_ratio_pct": skill_pct,
    }
    if w_true is not None:
        pred_w = hi - lo
        ss_tot = float(np.sum((w_true - np.mean(w_true)) ** 2))
        r2_w = 1.0 - float(np.sum((pred_w - w_true) ** 2)) / ss_tot if ss_tot > 0 else 0.0
        corr_w = float(np.corrcoef(pred_w, w_true)[0, 1]) if np.std(pred_w) > 1e-9 else 0.0
        out["width_r2_vs_true_mc"] = round(r2_w, 4)
        out["width_corr_vs_true_mc"] = round(corr_w, 4)
    return out


def main() -> None:
    df = pd.read_csv(_BACKEND_DIR / "data" / "training_data.csv")
    bench = json.loads((_BACKEND_DIR / "data" / "benchmark_results.json").read_text(encoding="utf-8"))
    held_out = bench["band_coverage_simulated"]["held_out_evs"]
    cal_evs = bench["conformal"]["calibration_evs"]

    train_df = df[~df["ev_name"].isin(held_out + cal_evs)].copy()
    test_df = df[df["ev_name"].isin(held_out)].copy()
    fcols = FEATURE_COLS + RATIO_EXTRA_FEATURES

    X_tr = train_df[fcols].values
    X_te = test_df[fcols].values
    e0_te = test_df["e0_wh_per_km"].values
    y_te = test_df["mc_sample_wh_per_km"].values
    w_true = (test_df["p90_wh_per_km"] - test_df["p10_wh_per_km"]).values
    ratio_width_all = df["p90_ratio"] - df["p10_ratio"]

    print("=== True MC ratio width correlation with trip features (n=4800) ===")
    for col in [
        "mean_gradient_mpkm",
        "elevation_gain_per_km",
        "avg_speed_kmh",
        "urban_fraction",
        "highway_fraction",
        "speed_std_kmh",
        "temperature_c",
        "headwind_mps",
        "ac_on",
        "e0_wh_per_km",
    ]:
        corr = float(df[col].corr(ratio_width_all))
        print(f"  {col:<24}: {corr:+.3f}")

    # Constant ratio baseline (trained on train EVs' mc_sample_ratio - 1.0)
    dr_lo, dr_hi = np.percentile(train_df["mc_sample_ratio"].values - 1.0, [10, 90])
    cr_lo, cr_hi = (1.0 + dr_lo) * e0_te, (1.0 + dr_hi) * e0_te
    base_wk = _winkler_score(y_te, cr_lo, cr_hi, alpha=0.20)

    # Constant Wh/km baseline
    dw_lo, dw_hi = np.percentile(train_df["mc_sample_wh_per_km"].values - train_df["e0_wh_per_km"].values, [10, 90])
    cw_lo, cw_hi = e0_te + dw_lo, e0_te + dw_hi

    def fit_pred(loss: str, target_prefix: str | None, y_col: str | None = None) -> tuple[np.ndarray, np.ndarray]:
        base_kw = dict(max_iter=300, learning_rate=0.05, max_depth=6, min_samples_leaf=20, random_state=42)
        if loss == "quantile":
            m10 = HistGradientBoostingRegressor(loss="quantile", quantile=0.10, **base_kw)
            m50 = HistGradientBoostingRegressor(loss="quantile", quantile=0.50, **base_kw)
            m90 = HistGradientBoostingRegressor(loss="quantile", quantile=0.90, **base_kw)
        else:
            m10 = HistGradientBoostingRegressor(loss=loss, **base_kw)
            m50 = HistGradientBoostingRegressor(loss=loss, **base_kw)
            m90 = HistGradientBoostingRegressor(loss=loss, **base_kw)

        y10 = train_df[y_col or f"{target_prefix}_p10"].values if not target_prefix else train_df[f"p10_{target_prefix}"].values
        y50 = train_df[y_col or f"{target_prefix}_p50"].values if not target_prefix else train_df[f"p50_{target_prefix}"].values
        y90 = train_df[y_col or f"{target_prefix}_p90"].values if not target_prefix else train_df[f"p90_{target_prefix}"].values
        if y_col is not None:
            y10 = y50 = y90 = train_df[y_col].values

        p10, p50, p90 = _enforce_sorted_quantiles(
            m10.fit(X_tr, y10).predict(X_te),
            m50.fit(X_tr, y50).predict(X_te),
            m90.fit(X_tr, y90).predict(X_te),
        )
        return p10 * e0_te, p90 * e0_te

    bug_lo, bug_hi = fit_pred("quantile", "ratio")
    l2_lo, l2_hi = fit_pred("squared_error", "ratio")
    mc_lo, mc_hi = fit_pred("quantile", None, y_col="mc_sample_ratio")

    results = [
        _evaluate("Const Wh/km (e0+q10/q90)", y_te, cw_lo, cw_hi, w_true, base_wk),
        _evaluate("Const ratio (e0*(1+q10/q90))", y_te, cr_lo, cr_hi, w_true, base_wk),
        _evaluate("Current double-quantiled ratio", y_te, bug_lo, bug_hi, w_true, base_wk),
        _evaluate("Fix A: L2 on p10/p50/p90_ratio", y_te, l2_lo, l2_hi, w_true, base_wk),
        _evaluate("Fix B: Quantile on mc_sample_ratio", y_te, mc_lo, mc_hi, w_true, base_wk),
    ]

    print("\n=== Skill vs Constant Ratio Baseline (held-out simulated EVs, n=900) ===")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
