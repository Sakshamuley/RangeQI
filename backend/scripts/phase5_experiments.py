"""
Phase 5: Reproducible Model Experiments (no production files modified).

5.1 Trip-dependent MC noise experiment:
    Compares homoscedastic (constant) MC parameter uncertainty against a
    trip-dependent variance model where parameter noise scales smoothly with
    route gradient, temperature departure from 22 C, and speed.
    Reports Winkler score (alpha=0.20), Winkler skill % vs constant-ratio
    baseline, paired bootstrap 95% CI on skill %, coverage, mean width, and
    width R^2 vs true MC band.

5.2 Leave-one-EV-out residual correction experiment (kept OFF by default):
    Evaluates physics-only vs:
      - one multiplicative scalar correction (k * pred)
      - Ridge regression on 2 features (kerb_weight_kg, battery_capacity_kwh)
      - Ridge regression on 3 features (kerb_weight_kg, Cd*A, motor_power_kw)
    on identical LOO folds across all validation EVs.

Usage:
    cd backend
    python scripts/phase5_experiments.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.stats
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

_BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.core.ev_catalog import load_ev_specs
from app.core.ml.data_gen import (
    CALIB_ETA_REGEN,
    CALIB_ETA_STD,
    CALIB_P_AUX_KW,
    CALIB_P_AUX_STD,
    _sample_trip,
)
from app.core.ml.train import (
    FEATURE_COLS,
    RATIO_EXTRA_FEATURES,
    _enforce_sorted_quantiles,
)
from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, simulate_energy
from app.core.validation import (
    _grid_search,
    _load_validation_cases,
    _predict_wh_per_km,
)

BOOTSTRAP_N = 2_000
BOOTSTRAP_SEED = 42


def _winkler_per_row(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, alpha: float = 0.20) -> np.ndarray:
    width = hi - lo
    penalty = np.where(
        y < lo,
        (2.0 / alpha) * (lo - y),
        np.where(y > hi, (2.0 / alpha) * (y - hi), 0.0),
    )
    return width + penalty


def _bootstrap_winkler_skill_ci(
    wk_model: np.ndarray,
    wk_base: np.ndarray,
    n_boot: int = BOOTSTRAP_N,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, float]:
    rng = np.random.default_rng(seed)
    n = len(wk_model)
    point = (1.0 - float(np.mean(wk_model)) / float(np.mean(wk_base))) * 100.0
    skills = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.integers(0, n, size=n)
        skills[b] = (1.0 - float(np.mean(wk_model[idx])) / float(np.mean(wk_base[idx]))) * 100.0
    return {
        "skill_pct": round(point, 2),
        "ci95_lower_pct": round(float(np.percentile(skills, 2.5)), 2),
        "ci95_upper_pct": round(float(np.percentile(skills, 97.5)), 2),
    }


def _condition_noise_scale(trip: dict) -> float:
    """
    Smooth, bounded heteroscedastic multiplier (>= 0.6, <= 2.2) driven by:
      - gradient intensity (steep grades amplify Crr / regen / mass uncertainty)
      - thermal departure from 22 C (extreme cold/heat amplify HVAC/battery variance)
      - speed (high speed amplifies aero / headwind uncertainty)
    """
    grad_term = 0.55 * min(float(trip["mean_gradient_mpkm"]) / 20.0, 1.5)
    temp_term = 0.45 * min(abs(float(trip["temperature_c"]) - 22.0) / 18.0, 1.5)
    speed_term = 0.35 * min(max(float(trip["avg_speed_kmh"]) - 40.0, 0.0) / 60.0, 1.2)
    return float(np.clip(0.60 + grad_term + temp_term + speed_term, 0.60, 2.20))


def _sample_scaled_config(rng: np.random.Generator, scale: float) -> PhysicsConfig:
    crr = float(np.clip(rng.normal(0.011, 0.002 * scale), 0.005, 0.028))
    eta_drive = float(np.clip(rng.normal(0.92, 0.02 * scale), 0.78, 0.99))
    eta_regen = float(np.clip(rng.normal(CALIB_ETA_REGEN, CALIB_ETA_STD * scale), 0.05, 0.95))
    p_aux_kw = float(np.clip(rng.normal(CALIB_P_AUX_KW, CALIB_P_AUX_STD * scale), 0.05, 3.0))
    v_wind = float(rng.normal(0.0, 2.0 * scale))
    hvac_half = 0.30 * scale
    hvac_s = float(np.clip(rng.uniform(1.0 - hvac_half, 1.0 + hvac_half), 0.40, 2.00))
    return PhysicsConfig(
        crr=crr,
        eta_drive=eta_drive,
        eta_regen=eta_regen,
        p_aux_kw=p_aux_kw,
        v_wind_mps=v_wind,
        hvac_base_kw=round(0.20 * hvac_s, 4),
        hvac_heat_coef_kw_per_c=round(0.10 * hvac_s, 4),
        hvac_cool_coef_kw_per_c=round(0.07 * hvac_s, 4),
    )


def _generate_trip_scaled_df(n_trips: int = 150, n_mc: int = 30, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ev_specs = load_ev_specs()
    rows: list[dict] = []
    for ev_name, spec in ev_specs.items():
        ev = EVSpecs(**spec)
        for _ in range(n_trips):
            trip = _sample_trip(rng)
            scale = _condition_noise_scale(trip)
            nom_cfg = PhysicsConfig(
                p_aux_kw=CALIB_P_AUX_KW,
                eta_regen=CALIB_ETA_REGEN,
                v_wind_mps=trip["headwind_mps"],
            )
            e0_res = simulate_energy(
                ev=ev,
                segments=trip["segments"],
                avg_speed_kmh=trip["avg_speed_kmh"],
                temperature_c=trip["temperature_c"],
                driving_style=trip["driving_style"],
                num_passengers=trip["num_passengers"],
                ac_on=bool(trip["ac_on"]),
                config=nom_cfg,
            )
            e0 = max(float(e0_res.total_wh_per_km), 1.0)
            wh_samples = []
            for _ in range(n_mc):
                cfg = _sample_scaled_config(rng, scale)
                cfg = PhysicsConfig(
                    crr=cfg.crr,
                    eta_drive=cfg.eta_drive,
                    eta_regen=cfg.eta_regen,
                    p_aux_kw=cfg.p_aux_kw,
                    v_wind_mps=trip["headwind_mps"] + cfg.v_wind_mps,
                    hvac_base_kw=cfg.hvac_base_kw,
                    hvac_heat_coef_kw_per_c=cfg.hvac_heat_coef_kw_per_c,
                    hvac_cool_coef_kw_per_c=cfg.hvac_cool_coef_kw_per_c,
                )
                r = simulate_energy(
                    ev=ev,
                    segments=trip["segments"],
                    avg_speed_kmh=trip["avg_speed_kmh"],
                    temperature_c=trip["temperature_c"],
                    driving_style=trip["driving_style"],
                    num_passengers=trip["num_passengers"],
                    ac_on=bool(trip["ac_on"]),
                    config=cfg,
                )
                wh_samples.append(float(r.total_wh_per_km))

            arr = np.array(wh_samples)
            p10, p50, p90 = np.percentile(arr, [10, 50, 90])
            mc_sample = float(arr[0])
            rows.append({
                "ev_name": ev_name,
                **spec,
                "distance_km": trip["distance_km"],
                "mean_gradient_mpkm": trip["mean_gradient_mpkm"],
                "elevation_gain_per_km": trip["elevation_gain_per_km"],
                "elevation_loss_per_km": trip["elevation_loss_per_km"],
                "avg_speed_kmh": trip["avg_speed_kmh"],
                "highway_fraction": trip["highway_fraction"],
                "urban_fraction": trip["urban_fraction"],
                "mixed_fraction": trip["mixed_fraction"],
                "speed_std_kmh": trip["speed_std_kmh"],
                "temperature_c": trip["temperature_c"],
                "headwind_mps": trip["headwind_mps"],
                "num_passengers": trip["num_passengers"],
                "ac_on": trip["ac_on"],
                "driving_style_code": trip["driving_style_code"],
                "e0_wh_per_km": e0,
                "p10_wh_per_km": float(p10),
                "p50_wh_per_km": float(p50),
                "p90_wh_per_km": float(p90),
                "p10_ratio": float(p10) / e0,
                "p50_ratio": float(p50) / e0,
                "p90_ratio": float(p90) / e0,
                "mc_sample_wh_per_km": mc_sample,
                "mc_sample_ratio": mc_sample / e0,
                "noise_scale": round(scale, 3),
            })
    return pd.DataFrame(rows)


def _eval_uncertainty_skill(label: str, df: pd.DataFrame, held_out: list[str], cal_evs: list[str]) -> dict:
    train_df = df[~df["ev_name"].isin(held_out + cal_evs)].copy()
    test_df = df[df["ev_name"].isin(held_out)].copy()
    fcols = FEATURE_COLS + RATIO_EXTRA_FEATURES

    X_tr = train_df[fcols].values
    X_te = test_df[fcols].values
    e0_te = test_df["e0_wh_per_km"].values
    y_te = test_df["mc_sample_wh_per_km"].values
    w_true = (test_df["p90_wh_per_km"] - test_df["p10_wh_per_km"]).values

    # Constant-ratio baseline fitted on train EVs
    dr_lo, dr_hi = np.percentile(train_df["mc_sample_ratio"].values - 1.0, [10, 90])
    cr_lo, cr_hi = (1.0 + dr_lo) * e0_te, (1.0 + dr_hi) * e0_te
    wk_base = _winkler_per_row(y_te, cr_lo, cr_hi, alpha=0.20)

    # Constant-Wh/km baseline
    dw_lo, dw_hi = np.percentile(
        train_df["mc_sample_wh_per_km"].values - train_df["e0_wh_per_km"].values, [10, 90]
    )
    cw_lo, cw_hi = e0_te + dw_lo, e0_te + dw_hi
    wk_cw = _winkler_per_row(y_te, cw_lo, cw_hi, alpha=0.20)

    # ML ratio emulator (squared_error on p10/p50/p90_ratio)
    kw = dict(max_iter=300, learning_rate=0.05, max_depth=6, min_samples_leaf=20, random_state=42)
    m10 = HistGradientBoostingRegressor(loss="squared_error", **kw).fit(X_tr, train_df["p10_ratio"].values)
    m50 = HistGradientBoostingRegressor(loss="squared_error", **kw).fit(X_tr, train_df["p50_ratio"].values)
    m90 = HistGradientBoostingRegressor(loss="squared_error", **kw).fit(X_tr, train_df["p90_ratio"].values)
    p10, _, p90 = _enforce_sorted_quantiles(m10.predict(X_te), m50.predict(X_te), m90.predict(X_te))
    ml_lo, ml_hi = p10 * e0_te, p90 * e0_te
    wk_ml = _winkler_per_row(y_te, ml_lo, ml_hi, alpha=0.20)

    pred_w = ml_hi - ml_lo
    ss_tot = float(np.sum((w_true - np.mean(w_true)) ** 2))
    width_r2 = 1.0 - float(np.sum((pred_w - w_true) ** 2)) / ss_tot if ss_tot > 0 else 0.0

    ratio_width = df["p90_ratio"] - df["p10_ratio"]
    return {
        "label": label,
        "n_train": int(len(train_df)),
        "n_test": int(len(test_df)),
        "width_corrs": {
            "mean_gradient_mpkm": round(float(df["mean_gradient_mpkm"].corr(ratio_width)), 3),
            "temperature_abs_diff_22": round(
                float((df["temperature_c"] - 22.0).abs().corr(ratio_width)), 3
            ),
            "avg_speed_kmh": round(float(df["avg_speed_kmh"].corr(ratio_width)), 3),
        },
        "const_ratio_coverage": round(float(np.mean((y_te >= cr_lo) & (y_te <= cr_hi))), 4),
        "const_ratio_mean_width": round(float(np.mean(cr_hi - cr_lo)), 2),
        "const_ratio_winkler": round(float(np.mean(wk_base)), 3),
        "const_wh_winkler": round(float(np.mean(wk_cw)), 3),
        "const_wh_skill": _bootstrap_winkler_skill_ci(wk_cw, wk_base),
        "ml_ratio_coverage": round(float(np.mean((y_te >= ml_lo) & (y_te <= ml_hi))), 4),
        "ml_ratio_mean_width": round(float(np.mean(pred_w)), 2),
        "ml_ratio_winkler": round(float(np.mean(wk_ml)), 3),
        "ml_ratio_width_r2": round(width_r2, 4),
        "ml_ratio_skill_vs_const_ratio": _bootstrap_winkler_skill_ci(wk_ml, wk_base),
        "ml_ratio_skill_vs_const_wh": _bootstrap_winkler_skill_ci(wk_ml, wk_cw),
    }


def _eval_loo_residuals() -> dict:
    cases = _load_validation_cases()
    specs = load_ev_specs()
    n = len(cases)

    X2_all = np.array([
        [specs[c["ev_name"]]["kerb_weight_kg"], specs[c["ev_name"]]["battery_capacity_kwh"]]
        for c in cases
    ])
    X3_all = np.array([
        [
            specs[c["ev_name"]]["kerb_weight_kg"],
            specs[c["ev_name"]]["drag_coefficient"] * specs[c["ev_name"]]["frontal_area_m2"],
            specs[c["ev_name"]]["motor_power_kw"],
        ]
        for c in cases
    ])
    meas_all = np.array([c["measured_wh_per_km"] for c in cases])

    preds: dict[str, list[float]] = {
        "physics_only": [],
        "mult_correction": [],
        "ridge_2feat": [],
        "ridge_3feat": [],
    }

    for i, held_out in enumerate(cases):
        train_idx = [j for j in range(n) if j != i]
        train_cases = [cases[j] for j in train_idx]

        # Grid-search calibration identical to production LOO
        best_p, best_e, _, _ = _grid_search(train_cases)
        cfg = PhysicsConfig(p_aux_kw=best_p, eta_regen=best_e)

        p_tr = np.array([_predict_wh_per_km(c["ev_name"], cfg) for c in train_cases])
        y_tr = meas_all[train_idx]
        p_te = float(_predict_wh_per_km(held_out["ev_name"], cfg))
        preds["physics_only"].append(p_te)

        # 1) Single multiplicative scalar correction k (OLS through origin)
        k = float(np.dot(p_tr, y_tr) / max(float(np.dot(p_tr, p_tr)), 1e-9))
        preds["mult_correction"].append(k * p_te)

        # 2) Ridge residual on 2 features (kerb_weight_kg, battery_capacity_kwh)
        res_tr = y_tr - p_tr
        sc2 = StandardScaler().fit(X2_all[train_idx])
        r2 = Ridge(alpha=5.0).fit(sc2.transform(X2_all[train_idx]), res_tr)
        preds["ridge_2feat"].append(p_te + float(r2.predict(sc2.transform(X2_all[[i]]))[0]))

        # 3) Ridge residual on 3 features (kerb_weight_kg, Cd*A, motor_power_kw)
        sc3 = StandardScaler().fit(X3_all[train_idx])
        r3 = Ridge(alpha=5.0).fit(sc3.transform(X3_all[train_idx]), res_tr)
        preds["ridge_3feat"].append(p_te + float(r3.predict(sc3.transform(X3_all[[i]]))[0]))

    base_ae = np.abs(np.array(preds["physics_only"]) - meas_all)
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    out = {}
    for name, p_list in preds.items():
        p_arr = np.array(p_list)
        ae = np.abs(p_arr - meas_all)
        pe = ae / meas_all * 100.0
        rho, _ = scipy.stats.spearmanr(p_arr, meas_all)
        diff = ae - base_ae
        boot_diff = [float(np.mean(diff[rng.integers(0, n, size=n)])) for _ in range(BOOTSTRAP_N)]
        out[name] = {
            "n": n,
            "mae_wh_per_km": round(float(np.mean(ae)), 3),
            "mape_pct": round(float(np.mean(pe)), 3),
            "rmse_wh_per_km": round(float(np.sqrt(np.mean((p_arr - meas_all) ** 2))), 3),
            "spearman_rho": round(float(rho), 4),
            "delta_mae_vs_physics": round(float(np.mean(diff)), 3),
            "delta_mae_ci95": [
                round(float(np.percentile(boot_diff, 2.5)), 3),
                round(float(np.percentile(boot_diff, 97.5)), 3),
            ],
        }
    return out


def main() -> None:
    bench = json.loads((_BACKEND_DIR / "data" / "benchmark_results.json").read_text(encoding="utf-8"))
    # Use the same split EVs recorded in benchmark_results.json
    ratio_bench = bench["simulated_comparison"]["ratio"]
    held_out = ratio_bench["band_coverage_simulated"]["held_out_evs"]
    cal_evs = ratio_bench["conformal"]["calibration_evs"]

    print("=== 5.1A: Constant MC noise (existing training_data.csv) ===")
    df_const = pd.read_csv(_BACKEND_DIR / "data" / "training_data.csv")
    res_const = _eval_uncertainty_skill("constant_mc_noise", df_const, held_out, cal_evs)
    print(json.dumps(res_const, indent=2))

    print("\n=== 5.1B: Trip-dependent MC noise (17 EVs x 300 trips x 40 MC draws) ===")
    df_scaled = _generate_trip_scaled_df(n_trips=300, n_mc=40, seed=42)
    res_scaled = _eval_uncertainty_skill("trip_dependent_mc_noise", df_scaled, held_out, cal_evs)
    print(json.dumps(res_scaled, indent=2))

    print("\n=== 5.2: Leave-one-EV-out residual correction experiment (identical folds) ===")
    res_loo = _eval_loo_residuals()
    print(json.dumps(res_loo, indent=2))


if __name__ == "__main__":
    main()
