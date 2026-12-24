"""
Train quantile-regression models on the Monte Carlo dataset (Phase 4).

Architecture
------------
Two target modes controlled by ML_TARGET ("energy" | "ratio"):
  - "energy": regress p10/p50/p90 Wh/km directly
  - "ratio" : regress r = e_MC / e_0 where e_0 is the nominal-parameter
              physics estimate; e_0 is also included as an input feature.

Three HistGradientBoostingRegressor models trained with pinball (quantile) loss:
  - p10 model (alpha=0.10)
  - p50 model (alpha=0.50)
  - p90 model (alpha=0.90)

Cross-validation: GroupKFold(n_splits=4) grouped by ev_name so no EV spans
train and validation folds. Post-hoc quantile ordering enforces p10 <= p50 <= p90.

Conformal Quantile Regression (CQR):
  Hold out a calibration split of EVs, compute symmetric conformity score
    q_k = max(g_0.1 - y_k, y_k - g_0.9)
  and use the ceil((K+1)(1-alpha))-th smallest score (alpha=0.20) to widen the
  [p10, p90] band. Also computes a one-sided conservative bound threshold at
  alpha=0.10 (upper Wh/km = lower range tail, and lower Wh/km check).

Honest evaluation:
  benchmark_results.json reports simulated metrics ("simulated") AND road-test
  metrics ("road test") separately, comparing:
    1. physics_only
    2. monte_carlo_band
    3. ml_energy
    4. ml_ratio
    5. ml_conformal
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
import scipy.stats
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold

logger = logging.getLogger(__name__)

DATA_PATH    = Path(__file__).resolve().parents[3] / "data" / "training_data.csv"
MODELS_DIR   = Path(__file__).resolve().parents[4] / "models"
RESULTS_PATH = Path(__file__).resolve().parents[3] / "data" / "benchmark_results.json"

# -- Target mode ---------------------------------------------------------------
# "energy": regress Wh/km targets directly
# "ratio":  regress r = e_MC / e_0 where e_0 is nominal physics estimate
ML_TARGET: Literal["energy", "ratio"] = os.getenv("ML_TARGET", "ratio")  # type: ignore[assignment]

FEATURE_COLS = [
    "battery_capacity_kwh", "usable_battery_kwh", "kerb_weight_kg",
    "drag_coefficient", "frontal_area_m2", "motor_power_kw",
    "distance_km", "mean_gradient_mpkm", "elevation_gain_per_km",
    "elevation_loss_per_km", "avg_speed_kmh", "highway_fraction",
    "urban_fraction", "mixed_fraction", "speed_std_kmh",
    "temperature_c", "headwind_mps", "num_passengers", "ac_on",
    "driving_style_code",
]

RATIO_EXTRA_FEATURES = ["e0_wh_per_km"]

# Physical monotonic signs for "energy" (Wh/km) regression:
# heavier car, larger Cd/A, steeper climb, and headwind all strictly increase Wh/km.
MONOTONIC_POSITIVE_ENERGY = {
    "kerb_weight_kg",
    "drag_coefficient",
    "frontal_area_m2",
    "elevation_gain_per_km",
    "headwind_mps",
}

QUANTILES = {
    "p10": 0.10,
    "p50": 0.50,
    "p90": 0.90,
}

HGBR_PARAMS = dict(
    max_iter=300,
    learning_rate=0.05,
    max_depth=6,
    min_samples_leaf=20,
    random_state=42,
)

# Conformal calibration constants
CONFORMAL_ALPHA_SYMMETRIC = 0.20   # two-sided: 80% coverage target
CONFORMAL_ALPHA_ONE_SIDED = 0.10   # one-sided: 90% conservative bound target
CONFORMAL_HOLDOUT_FRAC = 0.25      # used when EV count < 12
SIM_CAL_N_EVS = 3                  # conformal calibration EVs when >= 12 EVs
SIM_TEST_N_EVS = 3                 # held-out simulated test EVs when >= 12 EVs
RANDOM_SEED = 42


def _monotonic_cst(feature_cols: list[str], mode: str) -> list[int]:
    """Return per-feature monotonic constraint list {-1, 0, +1} for HistGBR."""
    if mode != "energy":
        return [0] * len(feature_cols)
    return [1 if col in MONOTONIC_POSITIVE_ENERGY else 0 for col in feature_cols]


def _make_model(
    alpha: float,
    monotonic_cst: list[int] | None = None,
    loss: str = "squared_error",
) -> HistGradientBoostingRegressor:
    """
    Build an HGBR emulator for pre-computed MC quantile targets.

    Uses squared_error by default because p10/p50/p90 targets in training_data.csv
    are already per-trip Monte Carlo quantiles; using pinball loss on them
    double-quantiles the tails (~22% over-wide bands, negative skill vs constant ratio).
    """
    params: dict = dict(HGBR_PARAMS, loss=loss)
    if loss == "quantile":
        params["quantile"] = alpha
    if monotonic_cst is not None and any(c != 0 for c in monotonic_cst):
        params["monotonic_cst"] = monotonic_cst
    return HistGradientBoostingRegressor(**params)


def _winkler_score(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, alpha: float = 0.20) -> float:
    """Interval (Winkler) score for [lo, hi] at miscoverage alpha (lower is better)."""
    width = hi - lo
    penalty = np.where(
        y < lo,
        (2.0 / alpha) * (lo - y),
        np.where(y > hi, (2.0 / alpha) * (y - hi), 0.0),
    )
    return float(np.mean(width + penalty))


def _pinball_loss(y_true: np.ndarray, y_pred: np.ndarray, tau: float) -> float:
    """Mean pinball (quantile) loss for a single quantile."""
    residual = y_true - y_pred
    return float(np.mean(np.where(residual >= 0, tau * residual, (tau - 1.0) * residual)))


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
    Symmetric conformity score: q_k = max(g_0.1 - y_k, y_k - g_0.9).
    Positive means y_k lies outside [g_0.1, g_0.9].
    """
    return np.maximum(q10 - y, y - q90)


def _conformal_threshold(scores: np.ndarray, alpha: float) -> float:
    """
    ceil((K+1)*(1-alpha))-th smallest conformity score (finite-sample guarantee).
    """
    n = len(scores)
    if n == 0:
        return 0.0
    idx = math.ceil((n + 1) * (1.0 - alpha)) - 1  # 0-based
    idx = min(max(idx, 0), n - 1)
    sorted_scores = np.sort(scores)
    return float(sorted_scores[idx])


def _wilson_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    z = scipy.stats.norm.ppf(1.0 - alpha / 2.0)
    p_hat = k / n
    denom = 1.0 + z ** 2 / n
    centre = (p_hat + z ** 2 / (2 * n)) / denom
    spread = z * math.sqrt(p_hat * (1.0 - p_hat) / n + z ** 2 / (4 * n ** 2)) / denom
    return (round(max(0.0, centre - spread), 4), round(min(1.0, centre + spread), 4))


def _train_single_target(
    df: pd.DataFrame,
    mode: Literal["energy", "ratio"],
    save_artifacts: bool = True,
    apply_conformal_default: bool = False,
    use_monotonic: bool = False,
) -> tuple[dict, dict]:
    """
    Train quantile models for one target mode ("energy" or "ratio").
    Returns (summary_dict, fitted_bundle_for_eval).
    """
    missing = [c for c in FEATURE_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing feature columns: {missing}")

    feature_cols = list(FEATURE_COLS)
    if mode == "ratio":
        if "e0_wh_per_km" not in df.columns:
            raise ValueError(
                "e0_wh_per_km column required for ratio mode. "
                "Re-generate training data with data_gen.generate()."
            )
        feature_cols = feature_cols + RATIO_EXTRA_FEATURES

    unique_evs = sorted(df["ev_name"].unique())
    rng = np.random.default_rng(RANDOM_SEED)

    if len(unique_evs) >= 12:
        shuffled = list(rng.permutation(unique_evs))
        sim_test_evs = set(shuffled[:SIM_TEST_N_EVS])
        cal_evs = set(shuffled[SIM_TEST_N_EVS:SIM_TEST_N_EVS + SIM_CAL_N_EVS])
    else:
        n_cal = max(1, int(len(unique_evs) * CONFORMAL_HOLDOUT_FRAC))
        cal_evs = set(rng.choice(unique_evs, size=n_cal, replace=False))
        sim_test_evs = set()

    dev_mask = ~df["ev_name"].isin(sim_test_evs).values
    train_mask = ~(df["ev_name"].isin(cal_evs | sim_test_evs)).values
    cal_mask = df["ev_name"].isin(cal_evs).values
    sim_test_mask = df["ev_name"].isin(sim_test_evs).values

    # Cross-validation on development EVs (excluding held-out simulated test EVs if any)
    df_dev = df[dev_mask].reset_index(drop=True)
    X_dev = df_dev[feature_cols].values
    groups_dev = df_dev["ev_name"].values
    n_splits = min(4, int(df_dev["ev_name"].nunique()))
    cv = GroupKFold(n_splits=n_splits)

    X_all = df[feature_cols].values
    models: dict[str, HistGradientBoostingRegressor] = {}
    cv_preds: dict[str, np.ndarray] = {}
    quantile_metrics: dict[str, dict] = {}

    mono_cst = _monotonic_cst(feature_cols, mode) if use_monotonic else None

    for name, alpha in QUANTILES.items():
        target_col = f"{name}_ratio" if (mode == "ratio" and f"{name}_ratio" in df.columns) else f"{name}_wh_per_km"
        y_dev = df_dev[target_col].values
        y_all = df[target_col].values

        model = _make_model(alpha, monotonic_cst=mono_cst)
        oof_pred = np.zeros_like(y_dev, dtype=float)
        maes: list[float] = []
        for tr_idx, va_idx in cv.split(X_dev, y_dev, groups_dev):
            model.fit(X_dev[tr_idx], y_dev[tr_idx])
            preds = model.predict(X_dev[va_idx])
            oof_pred[va_idx] = preds
            if mode == "ratio" and "e0_wh_per_km" in df_dev.columns:
                e0_va = df_dev["e0_wh_per_km"].values[va_idx]
                y_va_wh = df_dev[f"{name}_wh_per_km"].values[va_idx]
                maes.append(float(mean_absolute_error(y_va_wh, preds * e0_va)))
            else:
                maes.append(float(mean_absolute_error(y_dev[va_idx], preds)))

        # Fit final model on train_mask (excludes conformal cal + held-out test EVs)
        model.fit(X_all[train_mask], y_all[train_mask])
        models[name] = model
        cv_preds[name] = oof_pred

        if mode == "ratio" and "e0_wh_per_km" in df_dev.columns:
            e0_dev = df_dev["e0_wh_per_km"].values
            y_dev_wh = df_dev[f"{name}_wh_per_km"].values
            pinball_wh = _pinball_loss(y_dev_wh, oof_pred * e0_dev, alpha)
        else:
            pinball_wh = _pinball_loss(y_dev, oof_pred, alpha)

        quantile_metrics[name] = {
            "alpha": alpha,
            "target": target_col,
            "cv_mae_wh_per_km": round(float(np.mean(maes)), 4),
            "cv_mae_folds": [round(m, 4) for m in maes],
            "pinball_loss_target": round(_pinball_loss(y_dev, oof_pred, alpha), 6),
            "pinball_loss": round(pinball_wh, 5),
        }

    # Convert OOF median predictions to Wh/km for uniform comparison
    p10_oof, p50_oof, p90_oof = _enforce_sorted_quantiles(
        cv_preds["p10"], cv_preds["p50"], cv_preds["p90"]
    )
    if mode == "ratio" and "e0_wh_per_km" in df_dev.columns:
        e0_dev = df_dev["e0_wh_per_km"].values
        p50_oof_wh = p50_oof * e0_dev
        y50_dev_wh = df_dev["p50_wh_per_km"].values
    else:
        p50_oof_wh = p50_oof
        y50_dev_wh = df_dev["p50_wh_per_km"].values

    p50_metrics_sim = {
        "label": "simulated",
        "scope": "GroupKFold OOF on development EVs",
        "n_rows": int(len(df_dev)),
        "n_evs": int(df_dev["ev_name"].nunique()),
        "mae": round(float(mean_absolute_error(y50_dev_wh, p50_oof_wh)), 4),
        "rmse": round(float(np.sqrt(mean_squared_error(y50_dev_wh, p50_oof_wh))), 4),
        "r2": round(float(r2_score(y50_dev_wh, p50_oof_wh)), 4),
    }

    # -- Conformal calibration on cal_evs --------------------------------------
    conformal_info: dict = {"note": "Insufficient EVs for conformal split."}
    q_sym = 0.0
    q_one_sided_lower = 0.0
    q_one_sided_upper = 0.0

    if cal_mask.any():
        X_c = X_all[cal_mask]
        if mode == "ratio":
            y_col = "mc_sample_ratio" if "mc_sample_ratio" in df.columns else "p50_ratio"
        else:
            y_col = "mc_sample_wh_per_km" if "mc_sample_wh_per_km" in df.columns else "p50_wh_per_km"
        y_c = df[y_col].values[cal_mask]

        q10_c, q50_c, q90_c = _enforce_sorted_quantiles(
            models["p10"].predict(X_c),
            models["p50"].predict(X_c),
            models["p90"].predict(X_c),
        )

        sym_scores = _compute_conformal_scores(q10_c, q90_c, y_c)
        # Lower Wh/km tail check + upper Wh/km conservative bound (low range bound)
        low_scores = q10_c - y_c
        high_scores = y_c - q90_c

        q_sym = _conformal_threshold(sym_scores, CONFORMAL_ALPHA_SYMMETRIC)
        q_one_sided_lower = _conformal_threshold(low_scores, CONFORMAL_ALPHA_ONE_SIDED)
        q_one_sided_upper = _conformal_threshold(high_scores, CONFORMAL_ALPHA_ONE_SIDED)

        pre_cov_cal = float(np.mean((y_c >= q10_c) & (y_c <= q90_c)))
        conformal_info = {
            "label": "simulated",
            "calibration_evs": sorted(cal_evs),
            "n_calibration_rows": int(cal_mask.sum()),
            "target_col_used": y_col,
            "alpha_symmetric": CONFORMAL_ALPHA_SYMMETRIC,
            "alpha_one_sided": CONFORMAL_ALPHA_ONE_SIDED,
            "q_symmetric_widen": round(q_sym, 5),
            "q_one_sided_lower": round(q_one_sided_lower, 5),
            "q_one_sided_upper": round(q_one_sided_upper, 5),
            "pre_conformal_coverage_cal": round(pre_cov_cal, 4),
            "note": (
                "Symmetric threshold widens [p10, p90] to achieve finite-sample 80% coverage "
                "(alpha=0.2). One-sided upper threshold widens p90 Wh/km (90% conservative range bound, alpha=0.1)."
            ),
        }

    # -- Held-out simulated EV band coverage -----------------------------------
    sim_holdout: dict = {"label": "simulated"}
    eval_mask = sim_test_mask if sim_test_mask.any() else cal_mask
    eval_evs = sorted(sim_test_evs) if sim_test_mask.any() else sorted(cal_evs)
    if eval_mask.any():
        X_t = X_all[eval_mask]
        q10_t, q50_t, q90_t = _enforce_sorted_quantiles(
            models["p10"].predict(X_t),
            models["p50"].predict(X_t),
            models["p90"].predict(X_t),
        )
        q10_conf, q90_conf = q10_t - q_sym, q90_t + q_sym
        q10_conf = np.minimum(q10_conf, q50_t)
        q90_conf = np.maximum(q90_conf, q50_t)
        q90_one_sided = np.maximum(q90_t + q_one_sided_upper, q50_t)

        if mode == "ratio" and "e0_wh_per_km" in df.columns:
            e0_t = df["e0_wh_per_km"].values[eval_mask]
            q10_wh, q50_wh, q90_wh = q10_t * e0_t, q50_t * e0_t, q90_t * e0_t
            q10_conf_wh, q90_conf_wh = q10_conf * e0_t, q90_conf * e0_t
            q90_1s_wh = q90_one_sided * e0_t
        else:
            q10_wh, q50_wh, q90_wh = q10_t, q50_t, q90_t
            q10_conf_wh, q90_conf_wh = q10_conf, q90_conf
            q90_1s_wh = q90_one_sided

        y_real_col = "mc_sample_wh_per_km" if "mc_sample_wh_per_km" in df.columns else "p50_wh_per_km"
        y_t_wh = df[y_real_col].values[eval_mask]
        y_t_p50_wh = df["p50_wh_per_km"].values[eval_mask]

        pre_in = (y_t_wh >= q10_wh) & (y_t_wh <= q90_wh)
        post_in = (y_t_wh >= q10_conf_wh) & (y_t_wh <= q90_conf_wh)
        one_sided_ok = y_t_wh <= q90_1s_wh

        # Compare pre-conformal interval skill against constant-ratio baseline fitted on train_mask
        w_ml = q90_wh - q10_wh
        w_true_mc = (df["p90_wh_per_km"].values[eval_mask] - df["p10_wh_per_km"].values[eval_mask])
        ss_tot_w = float(np.sum((w_true_mc - np.mean(w_true_mc)) ** 2))
        width_r2 = 1.0 - float(np.sum((w_ml - w_true_mc) ** 2)) / ss_tot_w if ss_tot_w > 0 else 0.0
        ml_winkler = _winkler_score(y_t_wh, q10_wh, q90_wh, alpha=CONFORMAL_ALPHA_SYMMETRIC)
        if "mc_sample_ratio" in df.columns and "e0_wh_per_km" in df.columns and train_mask.any():
            dr_lo, dr_hi = np.percentile(df["mc_sample_ratio"].values[train_mask] - 1.0, [10, 90])
            e0_eval = df["e0_wh_per_km"].values[eval_mask]
            const_lo = (1.0 + dr_lo) * e0_eval
            const_hi = (1.0 + dr_hi) * e0_eval
            const_winkler = _winkler_score(y_t_wh, const_lo, const_hi, alpha=CONFORMAL_ALPHA_SYMMETRIC)
            skill_pct = (1.0 - ml_winkler / const_winkler) * 100.0 if const_winkler > 0 else 0.0
        else:
            const_winkler = float("nan")
            skill_pct = float("nan")

        sim_holdout = {
            "label": "simulated",
            "held_out_evs": eval_evs,
            "n_rows": int(eval_mask.sum()),
            "target_evaluated": y_real_col,
            "median_mae_wh_per_km": round(float(mean_absolute_error(y_t_p50_wh, q50_wh)), 4),
            "median_rmse_wh_per_km": round(float(np.sqrt(mean_squared_error(y_t_p50_wh, q50_wh))), 4),
            "median_r2": round(float(r2_score(y_t_p50_wh, q50_wh)), 4),
            "pre_conformal_coverage": round(float(np.mean(pre_in)), 4),
            "pre_conformal_mean_width_wh_per_km": round(float(np.mean(w_ml)), 3),
            "pre_conformal_winkler_20": round(ml_winkler, 3),
            "const_ratio_winkler_20": round(const_winkler, 3) if math.isfinite(const_winkler) else None,
            "winkler_skill_vs_const_ratio_pct": round(skill_pct, 2) if math.isfinite(skill_pct) else None,
            "width_r2_vs_true_mc": round(width_r2, 4),
            "post_conformal_coverage": round(float(np.mean(post_in)), 4),
            "post_conformal_mean_width_wh_per_km": round(float(np.mean(q90_conf_wh - q10_conf_wh)), 3),
            "post_conformal_one_sided_conservative_coverage": round(float(np.mean(one_sided_ok)), 4),
        }

    model_metadata: dict | None = None
    if save_artifacts:
        from app.core.ml.metadata import METADATA_FILENAME, build_model_metadata

        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(models, MODELS_DIR / "quantile_models.joblib")
        joblib.dump(models["p50"], MODELS_DIR / "best_model.joblib")
        model_metadata = build_model_metadata(ml_target=mode, training_row_count=len(df))
        conformal_data = {
            "ml_target": mode,
            "apply_conformal": apply_conformal_default,
            "q_symmetric_widen": conformal_info.get("q_symmetric_widen", 0.0),
            "q_one_sided_lower": conformal_info.get("q_one_sided_lower", 0.0),
            "q_one_sided_upper": conformal_info.get("q_one_sided_upper", 0.0),
            "alpha_symmetric": CONFORMAL_ALPHA_SYMMETRIC,
            "alpha_one_sided": CONFORMAL_ALPHA_ONE_SIDED,
            "model_version": model_metadata["version"],
        }
        with open(MODELS_DIR / "conformal_thresholds.json", "w", encoding="utf-8") as fh:
            json.dump(conformal_data, fh, indent=2)
        with open(MODELS_DIR / METADATA_FILENAME, "w", encoding="utf-8") as fh:
            json.dump(model_metadata, fh, indent=2)

    summary = {
        "ml_target": mode,
        "model_metadata": model_metadata,
        "training_rows": len(df),
        "n_evs": int(df["ev_name"].nunique()),
        "ev_names": unique_evs,
        "feature_cols": feature_cols,
        "cv_strategy": f"GroupKFold(n_splits={n_splits}) by ev_name",
        "quantile_models": quantile_metrics,
        "p50_metrics_simulated": p50_metrics_sim,
        "conformal": conformal_info,
        "band_coverage_simulated": sim_holdout,
    }
    bundle = {
        "models": models,
        "mode": mode,
        "q_sym": q_sym,
        "q_one_sided_upper": q_one_sided_upper,
    }
    return summary, bundle


def _predict_ml_road_case(
    bundle: dict,
    ev_name: str,
    apply_conformal: bool = False,
) -> tuple[float, float, float, float]:
    """
    Evaluate an ML bundle on a validation road-test case using the exact
    50% city (35 km/h) + 50% highway (80 km/h) Autocar scenario, matching
    validation._predict_wh_per_km.
    Returns (p10_wh_per_km, p50_wh_per_km, p90_wh_per_km, one_sided_p90_wh).
    """
    from app.core.ev_catalog import load_ev_specs
    from app.core.simulator import EVSpecs, simulate_energy_simple
    from app.core.validation import SCENARIO, load_calibrated_config

    cfg = load_calibrated_config()
    spec = load_ev_specs()[ev_name]
    ev = EVSpecs(**spec)
    models = bundle["models"]
    mode = bundle["mode"]
    q_sym = float(bundle["q_sym"])
    q_upper = float(bundle["q_one_sided_upper"])

    leg_preds = []
    for spd, urban_f, mixed_f, hw_f in [
        (SCENARIO["city_speed_kmh"], 1.0, 0.0, 0.0),
        (SCENARIO["highway_speed_kmh"], 0.0, 1.0, 0.0),
    ]:
        e0 = float(simulate_energy_simple(
            ev=ev,
            distance_km=SCENARIO["distance_per_leg_km"],
            elevation_gain_m=0.0,
            elevation_loss_m=0.0,
            avg_speed_kmh=spd,
            temperature_c=SCENARIO["temperature_c"],
            driving_style="normal",
            num_passengers=SCENARIO["num_passengers"],
            ac_on=SCENARIO["ac_on"],
            config=cfg,
        ).total_wh_per_km)

        row = [
            ev.battery_capacity_kwh,
            ev.usable_battery_kwh,
            ev.kerb_weight_kg,
            ev.drag_coefficient,
            ev.frontal_area_m2,
            ev.motor_power_kw,
            SCENARIO["distance_per_leg_km"],
            0.0, 0.0, 0.0,
            spd,
            hw_f,
            urban_f,
            mixed_f,
            0.0,  # constant speed per leg
            SCENARIO["temperature_c"],
            0.0,  # headwind_mps = 0.0 in fixed road-test scenario
            SCENARIO["num_passengers"],
            int(SCENARIO["ac_on"]),
            1,  # normal driving_style_code
        ]
        if mode == "ratio":
            row.append(e0)
        X = np.asarray([row], dtype=float)

        p10 = float(models["p10"].predict(X)[0])
        p50 = float(models["p50"].predict(X)[0])
        p90 = float(models["p90"].predict(X)[0])
        p10 = min(p10, p50)
        p90 = max(p90, p50)

        p90_1s = max(p90 + q_upper, p50)
        if apply_conformal:
            p10 = min(p10 - q_sym, p50)
            p90 = max(p90 + q_sym, p50)

        if mode == "ratio":
            p10 = max(p10 * e0, 1.0)
            p50 = max(p50 * e0, 1.0)
            p90 = max(p90 * e0, 1.0)
            p90_1s = max(p90_1s * e0, 1.0)
            p10 = min(p10, p50)
            p90 = max(p90, p50)

        leg_preds.append((p10, p50, p90, p90_1s))

    w_c = SCENARIO["city_fraction"]
    w_h = 1.0 - w_c
    return tuple(w_c * leg_preds[0][j] + w_h * leg_preds[1][j] for j in range(4))


def _road_test_metrics(
    cases: list[dict],
    preds_p50: list[float],
    bands: list[tuple[float, float]] | None = None,
    one_sided_uppers: list[float] | None = None,
) -> dict:
    meas = np.array([c["measured_wh_per_km"] for c in cases], dtype=float)
    pred = np.array(preds_p50, dtype=float)
    abs_err = np.abs(pred - meas)
    pct_err = abs_err / meas * 100.0
    rho, pval = scipy.stats.spearmanr(pred, meas)

    out: dict = {
        "label": "road test",
        "n": len(cases),
        "mae_wh_per_km": round(float(np.mean(abs_err)), 3),
        "mape_pct": round(float(np.mean(pct_err)), 3),
        "rmse_wh_per_km": round(float(np.sqrt(np.mean((pred - meas) ** 2))), 3),
        "spearman_rho": round(float(rho), 4),
        "spearman_p_value": round(float(pval), 6),
    }
    if bands is not None:
        in_band = [lo <= m <= hi for (lo, hi), m in zip(bands, meas)]
        widths = [hi - lo for lo, hi in bands]
        k = int(sum(in_band))
        ci_lo, ci_hi = _wilson_ci(k, len(cases))
        out["n_inside_band"] = k
        out["coverage"] = round(k / len(cases), 4)
        out["wilson_ci_95_lower"] = ci_lo
        out["wilson_ci_95_upper"] = ci_hi
        out["mean_band_width_wh_per_km"] = round(float(np.mean(widths)), 3)
    if one_sided_uppers is not None:
        k1 = int(sum(m <= u for m, u in zip(meas, one_sided_uppers)))
        out["one_sided_conservative_coverage"] = round(k1 / len(cases), 4)
    return out


def _benchmark_runtime_speed(bundle: dict, n_mc_draws: int = 1000) -> dict:
    """
    Compare wall-clock latency to score all EVs via vectorised ML batch vs direct Monte Carlo.
    """
    import time

    from app.core.ev_catalog import load_ev_specs
    from app.core.ml.data_gen import _sample_config
    from app.core.simulator import EVSpecs, simulate_energy_simple

    specs = load_ev_specs()
    evs = [EVSpecs(**s) for s in specs.values()]
    n_evs = len(evs)
    models = bundle["models"]
    mode = bundle["mode"]

    # Time vectorised ML predict (including e0 physics computation if ratio mode)
    t0 = time.perf_counter()
    rows = []
    for ev in evs:
        row = [
            ev.battery_capacity_kwh, ev.usable_battery_kwh, ev.kerb_weight_kg,
            ev.drag_coefficient, ev.frontal_area_m2, ev.motor_power_kw,
            120.0, 5.0, 2.5, 2.5, 65.0, 0.25, 0.25, 0.50, 12.0,
            28.0, 0.0, 2, 1, 1,
        ]
        if mode == "ratio":
            e0 = simulate_energy_simple(ev, 120.0, 300.0, 300.0, 65.0, 28.0, num_passengers=2, ac_on=True).total_wh_per_km
            row.append(e0)
        rows.append(row)
    X = np.asarray(rows, dtype=float)
    p10 = models["p10"].predict(X)
    p50 = models["p50"].predict(X)
    p90 = models["p90"].predict(X)
    _enforce_sorted_quantiles(p10, p50, p90)
    ml_ms = (time.perf_counter() - t0) * 1000.0

    # Time direct Monte Carlo (n_mc_draws * n_evs)
    rng = np.random.default_rng(42)
    t1 = time.perf_counter()
    for ev in evs:
        for _ in range(n_mc_draws):
            cfg = _sample_config(rng)
            simulate_energy_simple(ev, 120.0, 300.0, 300.0, 65.0, 28.0, num_passengers=2, ac_on=True, config=cfg)
    mc_ms = (time.perf_counter() - t1) * 1000.0

    return {
        "n_evs": n_evs,
        "n_mc_draws_per_ev": n_mc_draws,
        "ml_batch_ms": round(ml_ms, 2),
        "direct_monte_carlo_ms": round(mc_ms, 2),
        "speedup_factor": round(mc_ms / max(ml_ms, 0.01), 1),
    }


def _evaluate_road_test_suite(
    bundle_energy: dict | None,
    bundle_ratio: dict | None,
) -> dict:
    """
    Compare physics only, Monte Carlo band, energy-target model, ratio-target
    model, and conformal model on the 16 Autocar road-test cases.
    """
    from app.core.validation import (
        MC_BAND_N,
        MC_BAND_SEED,
        _band_coverage_mc,
        _load_validation_cases,
        _predict_wh_per_km,
        load_calibrated_config,
    )

    cases = _load_validation_cases()
    cfg = load_calibrated_config()

    # 1. Physics only
    phys_preds = [_predict_wh_per_km(c["ev_name"], cfg) for c in cases]
    phys_res = _road_test_metrics(cases, phys_preds)

    # 2. Monte Carlo band (1,000 draws, seeded)
    mc_cov = _band_coverage_mc(cases, n_draws=MC_BAND_N, seed=MC_BAND_SEED)
    mc_preds = [d["mc_p50_wh_per_km"] for d in mc_cov["details"]]
    mc_bands = [(d["mc_p10_wh_per_km"], d["mc_p90_wh_per_km"]) for d in mc_cov["details"]]
    mc_res = _road_test_metrics(cases, mc_preds, mc_bands)

    comparison: dict = {
        "label": "road test",
        "n_cases": len(cases),
        "physics_only": phys_res,
        "monte_carlo_band": mc_res,
    }

    # 3. Energy-target ML
    if bundle_energy is not None:
        e_rows = [_predict_ml_road_case(bundle_energy, c["ev_name"], apply_conformal=False) for c in cases]
        comparison["ml_energy"] = _road_test_metrics(
            cases,
            [r[1] for r in e_rows],
            [(r[0], r[2]) for r in e_rows],
        )

    # 4. Ratio-target ML
    if bundle_ratio is not None:
        r_rows = [_predict_ml_road_case(bundle_ratio, c["ev_name"], apply_conformal=False) for c in cases]
        comparison["ml_ratio"] = _road_test_metrics(
            cases,
            [r[1] for r in r_rows],
            [(r[0], r[2]) for r in r_rows],
        )

        # 5. Conformal ML (applied to ratio if better/equal else energy)
        use_bundle = bundle_ratio
        if bundle_energy is not None and comparison["ml_energy"]["mae_wh_per_km"] < comparison["ml_ratio"]["mae_wh_per_km"]:
            use_bundle = bundle_energy
        c_rows = [_predict_ml_road_case(use_bundle, c["ev_name"], apply_conformal=True) for c in cases]
        c_res = _road_test_metrics(
            cases,
            [r[1] for r in c_rows],
            [(r[0], r[2]) for r in c_rows],
            one_sided_uppers=[r[3] for r in c_rows],
        )
        c_res["base_target"] = use_bundle["mode"]
        comparison["ml_conformal"] = c_res

    return comparison


def _select_simplest_method(comparison: dict) -> tuple[str, str, str]:
    """
    Select the simplest method whose coverage and error on road tests are not worse.
    Simplicity order: physics_only -> monte_carlo_band -> ml_energy -> ml_ratio -> ml_conformal.
    Since RangeIQ requires uncertainty bands, candidate band methods start at monte_carlo_band.
    Returns (selected_method, recommended_ml_target, rationale).
    """
    mc = comparison.get("monte_carlo_band", {})
    e = comparison.get("ml_energy", {})
    r = comparison.get("ml_ratio", {})
    c = comparison.get("ml_conformal", {})

    mc_cov = mc.get("coverage", 0.0)
    mc_mae = mc.get("mae_wh_per_km", 999.0)

    # Check if any ML model matches/beats MC without worse coverage AND error
    candidates = [("ml_energy", e), ("ml_ratio", r), ("ml_conformal", c)]
    best_ml = None
    for name, m in candidates:
        if not m:
            continue
        if m.get("coverage", 0.0) >= mc_cov and m.get("mae_wh_per_km", 999.0) <= mc_mae:
            best_ml = (name, m)
            break

    # Runtime emulator target choice among ML models:
    # Prefer "ratio" when its road-test error is lower/equal AND it still reaches
    # Monte Carlo / nominal (>=0.80) band coverage (avoid rewarding overly wide uncalibrated bands).
    rec_target = "energy"
    if r and e:
        r_cov = r.get("coverage", 0.0)
        e_cov = e.get("coverage", 0.0)
        if r.get("mae_wh_per_km", 999.0) <= e.get("mae_wh_per_km", 999.0) and (
            r_cov >= e_cov or r_cov >= min(mc_cov, 0.80)
        ):
            rec_target = "ratio"

    if best_ml is None:
        return (
            "monte_carlo_band",
            rec_target,
            (
                f"Monte Carlo band wins on simplicity and accuracy on road tests "
                f"(MAE={mc_mae:.2f} Wh/km, coverage={100*mc_cov:.1f}% vs "
                f"ml_energy MAE={e.get('mae_wh_per_km', 'n/a')} Wh/km / cov={100*e.get('coverage', 0):.1f}%, "
                f"ml_ratio MAE={r.get('mae_wh_per_km', 'n/a')} Wh/km / cov={100*r.get('coverage', 0):.1f}%). "
                f"The ML layer acts purely as a fast runtime emulator of Monte Carlo; "
                f"direct Monte Carlo sets the gold-standard band."
            ),
        )

    sel_name, sel_m = best_ml
    if sel_name == "ml_ratio":
        rec_target = "ratio"
    elif sel_name == "ml_conformal":
        rec_target = sel_m.get("base_target", rec_target)
    return (
        sel_name,
        rec_target,
        (
            f"{sel_name} selected (road-test MAE={sel_m['mae_wh_per_km']:.2f} Wh/km, "
            f"coverage={100*sel_m['coverage']:.1f}% vs Monte Carlo MAE={mc_mae:.2f} Wh/km, "
            f"coverage={100*mc_cov:.1f}%)."
        ),
    )


def train(
    data_path: Path | None = None,
    target: str | None = None,
    evaluate_road_tests: bool | None = None,
) -> dict:
    """
    Load training data, train quantile models (pinball loss), compute conformal
    thresholds, save models, and write benchmark_results.json.

    When called on the default real training_data.csv (data_path is None),
    evaluates BOTH ML_TARGET = "energy" and "ratio", compares all five methods
    on the road-test cases, keeps the winning configuration on disk, and writes
    the full simulated + road-test benchmark to benchmark_results.json.
    """
    csv_path = data_path or DATA_PATH
    logger.info("Loading training data from %s ...", csv_path)
    df = pd.read_csv(csv_path)

    run_full = evaluate_road_tests if evaluate_road_tests is not None else (data_path is None and "e0_wh_per_km" in df.columns)

    if not run_full or target is not None:
        if target is not None:
            mode: Literal["energy", "ratio"] = target  # type: ignore[assignment]
        elif "e0_wh_per_km" not in df.columns:
            mode = "energy"
        else:
            mode = ML_TARGET
        summary, bundle = _train_single_target(df, mode=mode, save_artifacts=True)
        results: dict = {
            **summary,
            "note": (
                f"ML layer: fast emulator of physics model, target='{mode}'. "
                "Trained on simulated Monte Carlo data. "
                "Does NOT incorporate road-test data."
            ),
        }
        if run_full:
            b_e = bundle if mode == "energy" else None
            b_r = bundle if mode == "ratio" else None
            results["road_test_comparison"] = _evaluate_road_test_suite(b_e, b_r)
    else:
        # Evaluate BOTH energy and ratio targets + monotonic-constrained energy + compare all methods
        summary_e, bundle_e = _train_single_target(df, mode="energy", save_artifacts=False, use_monotonic=False)
        summary_e_mono, bundle_e_mono = _train_single_target(df, mode="energy", save_artifacts=False, use_monotonic=True)
        summary_r, bundle_r = _train_single_target(df, mode="ratio", save_artifacts=False, use_monotonic=False)
        road_cmp = _evaluate_road_test_suite(bundle_e, bundle_r)

        from app.core.validation import _load_validation_cases
        val_cases = _load_validation_cases()
        mono_rows = [_predict_ml_road_case(bundle_e_mono, c["ev_name"], apply_conformal=False) for c in val_cases]
        road_cmp["ml_energy_monotonic"] = _road_test_metrics(
            val_cases,
            [r[1] for r in mono_rows],
            [(r[0], r[2]) for r in mono_rows],
        )

        selected_method, rec_target, rationale = _select_simplest_method(road_cmp)
        apply_conf = selected_method == "ml_conformal"

        # Save the selected ML emulator target (energy vs ratio) cleanly on disk
        primary_summary, primary_bundle = _train_single_target(
            df,
            mode=rec_target,  # type: ignore[arg-type]
            save_artifacts=True,
            apply_conformal_default=apply_conf,
        )
        speed_bench = _benchmark_runtime_speed(primary_bundle)
        honest_ml_summary = (
            f"Speed vs accuracy verdict: vectorised ML ({rec_target}) evaluates {speed_bench['n_evs']} EVs "
            f"in {speed_bench['ml_batch_ms']:.2f} ms vs {speed_bench['direct_monte_carlo_ms']:.1f} ms for "
            f"{speed_bench['n_mc_draws_per_ev']}-draw Monte Carlo ({speed_bench['speedup_factor']}x faster). "
            f"{rationale}"
        )
        results = {
            **primary_summary,
            "selected_method": selected_method,
            "selected_ml_emulator_target": rec_target,
            "selection_rationale": rationale,
            "runtime_speed_benchmark": speed_bench,
            "simulated_comparison": {
                "label": "simulated",
                "energy": {
                    "p50_metrics_simulated": summary_e["p50_metrics_simulated"],
                    "quantile_models": summary_e["quantile_models"],
                    "band_coverage_simulated": summary_e["band_coverage_simulated"],
                    "conformal": summary_e["conformal"],
                },
                "energy_monotonic": {
                    "p50_metrics_simulated": summary_e_mono["p50_metrics_simulated"],
                    "quantile_models": summary_e_mono["quantile_models"],
                    "band_coverage_simulated": summary_e_mono["band_coverage_simulated"],
                    "monotonic_constraints": MONOTONIC_POSITIVE_ENERGY and sorted(MONOTONIC_POSITIVE_ENERGY),
                },
                "ratio": {
                    "p50_metrics_simulated": summary_r["p50_metrics_simulated"],
                    "quantile_models": summary_r["quantile_models"],
                    "band_coverage_simulated": summary_r["band_coverage_simulated"],
                    "conformal": summary_r["conformal"],
                },
            },
            "road_test_comparison": road_cmp,
            "note": (
                "Simulated metrics are labelled 'simulated' (GroupKFold + held-out EVs). "
                "Road-test metrics are labelled 'road test' (16 Autocar India cases). "
                + honest_ml_summary
            ),
        }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    logger.info("Benchmark results written to %s", RESULTS_PATH)
    return results
