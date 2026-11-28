"""
Train quantile-regression models on the Monte Carlo dataset.

Architecture (Phase 4 update)
-------------------------------
Two target modes:
  ML_TARGET = "energy"  — regress p10/p50/p90 Wh/km directly (original)
  ML_TARGET = "ratio"   — regress r = e_MC / e_0 where e_0 is the nominal-
                          parameter physics estimate.  e_0 is also a feature.

Three separate HistGradientBoostingRegressor models with pinball (quantile) loss:
  - p10 model (alpha=0.10) — conservative estimate
  - p50 model (alpha=0.50) — expected estimate
  - p90 model (alpha=0.90) — optimistic estimate

Cross-validation
----------------
GroupKFold(n_splits=4) grouped by ev_name so that no EV appears in both
train and validation folds.  This tests generalisation to unseen EVs
(the intended production use case).

Conformal Quantile Regression (Phase 4)
----------------------------------------
After training, a hold-out EV split (by ev_name) is used to compute
conformity scores:
  q_k = max(g_0.1 - r_k, r_k - g_0.9)   (symmetric, two-sided, alpha=0.2)
  one-sided (conservative, alpha=0.1) : q_k_low = g_0.1 - r_k

The (K+1)(1-alpha)-th smallest score (ceil) is used to widen the band.

Features (no claimed_range_km)
-------------------------------
EV physics: battery_capacity_kwh, usable_battery_kwh, kerb_weight_kg,
            drag_coefficient, frontal_area_m2, motor_power_kw
Trip:        distance_km, mean_gradient_mpkm, elevation_gain_per_km,
              elevation_loss_per_km, avg_speed_kmh, highway_fraction,
              temperature_c, num_passengers, ac_on, driving_style_code
Ratio mode extra feature: e_0_wh_per_km (nominal physics estimate)

Note: the ML layer is a fast emulator of the physics model trained on
simulated data.  It does NOT incorporate road-test data.  Accuracy
against reality is reported in validation_results.json (Phase 4).
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

logger = logging.getLogger(__name__)

DATA_PATH    = Path(__file__).resolve().parent.parent.parent / "data" / "training_data.csv"
MODELS_DIR   = Path(__file__).resolve().parent.parent.parent.parent / "models"
RESULTS_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "benchmark_results.json"

# -- Target mode ---------------------------------------------------------------
# "energy": regress Wh/km targets directly (original behaviour)
# "ratio":  regress r = e_MC / e_0 where e_0 is nominal physics estimate
ML_TARGET: Literal["energy", "ratio"] = os.getenv("ML_TARGET", "energy")  # type: ignore[assignment]

FEATURE_COLS = [
    "battery_capacity_kwh", "usable_battery_kwh", "kerb_weight_kg",
    "drag_coefficient", "frontal_area_m2", "motor_power_kw",
    "distance_km", "mean_gradient_mpkm", "elevation_gain_per_km",
    "elevation_loss_per_km", "avg_speed_kmh", "highway_fraction",
    "temperature_c", "num_passengers", "ac_on", "driving_style_code",
]

# Extra feature for ratio mode
RATIO_EXTRA_FEATURES = ["e0_wh_per_km"]

QUANTILES = {
    "p10": 0.10,
    "p50": 0.50,
    "p90": 0.90,
}

# Shared hyperparameters — fast but sufficient for the emulator task
# loss="quantile" uses pinball loss (quantile regression) in sklearn >=1.1
HGBR_PARAMS = dict(
    loss="quantile",
    max_iter=300,
    learning_rate=0.05,
    max_depth=6,
    min_samples_leaf=20,
    random_state=42,
)

# Conformal calibration constants
CONFORMAL_ALPHA_SYMMETRIC = 0.20   # two-sided: 80% coverage target
CONFORMAL_ALPHA_ONE_SIDED  = 0.10  # one-sided: conservative lower bound
# Fraction of unique EVs held out for conformal calibration
CONFORMAL_HOLDOUT_FRAC = 0.25


def _make_model(alpha: float) -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(quantile=alpha, **HGBR_PARAMS)


def _pinball_loss(y_true: np.ndarray, y_pred: np.ndarray, tau: float) -> float:
    """Mean pinball (quantile) loss for a single quantile."""
    residual = y_true - y_pred
    return float(np.mean(np.where(residual >= 0, tau * residual, (tau - 1) * residual)))


def _enforce_sorted_quantiles(
    p10: np.ndarray, p50: np.ndarray, p90: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Enforce p10 <= p50 <= p90 element-wise (post-hoc isotonic fix)."""
    p10 = np.minimum(p10, p50)
    p90 = np.maximum(p90, p50)
    return p10, p50, p90


def _compute_conformal_scores(
    q10: np.ndarray, q90: np.ndarray, y: np.ndarray
) -> np.ndarray:
    """
    Conformity score (symmetric): max(q10 - y, y - q90).
    Positive means y is outside the [q10, q90] interval.
    """
    return np.maximum(q10 - y, y - q90)


def _conformal_threshold(scores: np.ndarray, alpha: float) -> float:
    """
    ceil((K+1)(1-alpha))-th smallest conformity score.
    Returns the threshold to widen the band by.
    """
    n = len(scores)
    idx = math.ceil((n + 1) * (1.0 - alpha)) - 1  # 0-based
    idx = min(idx, n - 1)
    sorted_scores = np.sort(scores)
    return float(sorted_scores[idx])


def train(data_path: Path | None = None, target: str | None = None) -> dict:
    """
    Load training data, train three quantile models (pinball loss),
    evaluate with GroupKFold CV, compute conformal thresholds,
    save models, and write benchmark_results.json.

    Returns a dict with CV metrics.
    """
    csv = data_path or DATA_PATH
    logger.info("Loading training data from %s …", csv)
    df = pd.read_csv(csv)

    mode = target or ML_TARGET
    logger.info("ML_TARGET mode: %s", mode)

    missing = [c for c in FEATURE_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing feature columns: {missing}")

    # Build feature matrix
    feature_cols = list(FEATURE_COLS)
    if mode == "ratio":
        if "e0_wh_per_km" not in df.columns:
            raise ValueError(
                "e0_wh_per_km column required for ratio mode. "
                "Re-generate training data with the ratio target."
            )
        feature_cols = feature_cols + RATIO_EXTRA_FEATURES

    X = df[feature_cols].values
    groups = df["ev_name"].values
    cv = GroupKFold(n_splits=4)

    results: dict = {
        "ml_target": mode,
        "training_rows": len(df),
        "n_evs": int(df["ev_name"].nunique()),
        "ev_names": sorted(df["ev_name"].unique().tolist()),
        "feature_cols": feature_cols,
        "cv_strategy": "GroupKFold(n_splits=4) by ev_name",
        "note": (
            f"ML layer: fast emulator of physics model, target='{mode}'. "
            "Trained on simulated Monte Carlo data. "
            "Does NOT incorporate road-test data. "
            "Accuracy against road tests: see validation_results.json."
        ),
        "quantile_models": {},
        "conformal": {},
    }

    models: dict[str, HistGradientBoostingRegressor] = {}
    cv_preds: dict[str, np.ndarray] = {}

    # -- Conformal holdout split (by EV) ---------------------------------------
    unique_evs = sorted(df["ev_name"].unique())
    rng = np.random.default_rng(42)
    n_holdout = max(1, int(len(unique_evs) * CONFORMAL_HOLDOUT_FRAC))
    holdout_evs = set(rng.choice(unique_evs, size=n_holdout, replace=False))
    train_mask = ~df["ev_name"].isin(holdout_evs).values
    holdout_mask = df["ev_name"].isin(holdout_evs).values
    logger.info(
        "Conformal holdout: %d EVs held out (%s)",
        len(holdout_evs), sorted(holdout_evs),
    )

    for name, alpha in QUANTILES.items():
        if mode == "energy":
            target_col = f"{name}_wh_per_km"
        else:
            # ratio target: r = e_MC_q / e_0; targets stored in p10/p50/p90_ratio columns
            target_col = f"{name}_ratio" if f"{name}_ratio" in df.columns else f"{name}_wh_per_km"

        y = df[target_col].values
        logger.info("Training %s model (alpha=%.2f, target=%s) …", name, alpha, target_col)

        model = _make_model(alpha)

        # GroupKFold cross-validation — collect OOF predictions
        oof_pred = np.zeros_like(y, dtype=float)
        maes: list[float] = []
        for train_idx, val_idx in cv.split(X, y, groups):
            model.fit(X[train_idx], y[train_idx])
            preds = model.predict(X[val_idx])
            oof_pred[val_idx] = preds
            maes.append(float(mean_absolute_error(y[val_idx], preds)))

        cv_mae = float(np.mean(maes))
        pinball = _pinball_loss(y, oof_pred, alpha)
        logger.info("  %s CV MAE = %.3f Wh/km, pinball = %.4f", name, cv_mae, pinball)

        # Final model trained on TRAIN split (excluding conformal holdout)
        model.fit(X[train_mask], y[train_mask])
        models[name] = model
        cv_preds[name] = oof_pred

        results["quantile_models"][name] = {
            "alpha": alpha,
            "target": target_col,
            "cv_mae_wh_per_km": round(cv_mae, 4),
            "cv_mae_folds": [round(m, 4) for m in maes],
            "pinball_loss": round(pinball, 5),
        }

    # -- Full-fit p50 metrics (R², RMSE) on OOF predictions -------------------
    if mode == "energy":
        y50 = df["p50_wh_per_km"].values
    else:
        y50_col = "p50_ratio" if "p50_ratio" in df.columns else "p50_wh_per_km"
        y50 = df[y50_col].values

    p50_oof = cv_preds["p50"]
    p10_oof = cv_preds["p10"]
    p90_oof = cv_preds["p90"]
    p10_oof, p50_oof, p90_oof = _enforce_sorted_quantiles(p10_oof, p50_oof, p90_oof)

    results["p50_metrics_simulated"] = {
        "label": "simulated",
        "mae": round(float(mean_absolute_error(y50, p50_oof)), 4),
        "rmse": round(float(np.sqrt(mean_squared_error(y50, p50_oof))), 4),
        "r2": round(float(r2_score(y50, p50_oof)), 4),
    }

    # -- Conformal scores on holdout set ---------------------------------------
    if holdout_mask.any():
        X_h = X[holdout_mask]
        if mode == "energy":
            y_h50 = df["p50_wh_per_km"].values[holdout_mask]
        else:
            y_h50 = df["p50_ratio" if "p50_ratio" in df.columns else "p50_wh_per_km"].values[holdout_mask]

        q10_h = models["p10"].predict(X_h)
        q90_h = models["p90"].predict(X_h)
        q10_h, _, q90_h = _enforce_sorted_quantiles(q10_h, models["p50"].predict(X_h), q90_h)

        sym_scores = _compute_conformal_scores(q10_h, q90_h, y_h50)
        low_scores  = q10_h - y_h50   # one-sided: how far p10 is above actual

        q_sym  = _conformal_threshold(sym_scores, CONFORMAL_ALPHA_SYMMETRIC)
        q_low  = _conformal_threshold(low_scores, CONFORMAL_ALPHA_ONE_SIDED)

        # Band coverage on holdout (pre-conformal)
        in_band_h = ((y_h50 >= q10_h) & (y_h50 <= q90_h)).sum()
        coverage_h = float(in_band_h) / len(y_h50)

        results["conformal"] = {
            "holdout_evs": sorted(holdout_evs),
            "n_holdout": int(holdout_mask.sum()),
            "alpha_symmetric": CONFORMAL_ALPHA_SYMMETRIC,
            "alpha_one_sided": CONFORMAL_ALPHA_ONE_SIDED,
            "q_symmetric_widen": round(q_sym, 4),
            "q_one_sided_lower": round(q_low, 4),
            "pre_conformal_coverage_holdout": round(coverage_h, 4),
            "note": (
                "q_symmetric_widen: add/subtract from p10/p90 to achieve ~80% coverage. "
                "q_one_sided_lower: subtract from p10 for conservative lower bound (90% coverage). "
                "These are computed on the conformal holdout EVs."
            ),
        }
        logger.info(
            "Conformal: q_sym=%.4f, q_low=%.4f, pre-conformal coverage=%.1f%%",
            q_sym, q_low, 100 * coverage_h,
        )
    else:
        results["conformal"] = {"note": "No holdout EVs — insufficient EVs for conformal split."}

    # -- Save models -----------------------------------------------------------
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(models, MODELS_DIR / "quantile_models.joblib")
    # Backward compat
    joblib.dump(models["p50"], MODELS_DIR / "best_model.joblib")
    # Save conformal thresholds alongside models
    conformal_data = {
        "ml_target": mode,
        "q_symmetric_widen": results["conformal"].get("q_symmetric_widen"),
        "q_one_sided_lower": results["conformal"].get("q_one_sided_lower"),
        "alpha_symmetric": CONFORMAL_ALPHA_SYMMETRIC,
        "alpha_one_sided": CONFORMAL_ALPHA_ONE_SIDED,
    }
    with open(MODELS_DIR / "conformal_thresholds.json", "w", encoding="utf-8") as fh:
        json.dump(conformal_data, fh, indent=2)
    logger.info("Models and conformal thresholds saved to %s", MODELS_DIR)

    # Write benchmark results
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    logger.info("Benchmark results written to %s", RESULTS_PATH)

    return results
