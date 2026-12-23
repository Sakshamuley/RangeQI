"""
Step 3 / Phase 6.2: Physically motivated calibration investigation.

Tests physically motivated single-factor hypotheses WITHOUT touching
calibrated_params.json on disk:
  1. baseline: current simulator (double-counted stop regen, for exact reference)
  2. fix_stop_regen: remove double-counting of stop-and-go regen credit
     (currently J_regen -= total_ke*eta_regen AND J_inertia = total_ke*(1-eta_regen)/eta_drive)
  3. rf_load_dep_eta / rf_load_dep_eta_mild: part-load motor/inverter efficiency roll-off
     on top of fix_stop_regen
  4. rf_speed_profile: speed fluctuation variance (1 + 3*CV^2) in aerodynamic drag
     on top of fix_stop_regen
  5. rf_crr_0125 / rf_crr_0135 / rf_crr_0150 / rf_crr_0165: rolling resistance range
     for Indian asphalt/SUV tyres on top of fix_stop_regen

Also prints per-EV residuals (sorted by kerb weight) and MC [p10, p90] band coverage
(with nominal parameter spreads from PARAM_CATALOGUE and bootstrap std from the
current calibrated_params.json for fair side-by-side comparison).

Usage:
    cd backend
    python scripts/calibration_investigation.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import scipy.optimize
import scipy.stats

_BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.core.ev_catalog import load_ev_specs
from app.core.physics_config import PhysicsConfig
from app.core.simulator import (
    EVSpecs,
    G,
    _stops_per_km,
    air_density_kg_m3,
    hvac_power_kw,
)
from app.core.validation import (
    BOUND_TOL_ETA,
    BOUND_TOL_P_AUX,
    CALIBRATED_PARAMS_JSON,
    CALIBRATION_CASES,
    ETA_HI,
    ETA_LO,
    GRID_ETA_N,
    GRID_P_AUX_N,
    P_AUX_HI,
    P_AUX_LO,
    SCENARIO,
    _load_validation_cases,
)


def _sim_leg(
    ev: EVSpecs,
    distance_km: float,
    avg_speed_kmh: float,
    temperature_c: float,
    num_passengers: int,
    ac_on: bool,
    cfg: PhysicsConfig,
    variant: str,
) -> float:
    v_kmh = avg_speed_kmh
    v_mps = max(v_kmh / 3.6, 0.5)
    total_mass_kg = ev.kerb_weight_kg + num_passengers * 75.0
    rho = air_density_kg_m3(temperature_c, 0.0)
    cda = ev.drag_coefficient * ev.frontal_area_m2
    p_hvac_kw = hvac_power_kw(temperature_c, cfg) if ac_on else 0.0
    p_aux_kw = cfg.p_aux_kw

    # Apply Crr override only when not already explicitly varied by MC (default 0.011)
    crr_delta = 0.0
    if variant == "rf_crr_0125":
        crr_delta = 0.0125 - 0.011
    elif variant == "rf_crr_0135":
        crr_delta = 0.0135 - 0.011
    elif variant == "rf_crr_0150":
        crr_delta = 0.0150 - 0.011
    elif variant == "rf_crr_0165":
        crr_delta = 0.0165 - 0.011
    crr = max(0.005, cfg.crr + crr_delta)

    aero_speed_mult = 1.0
    if variant == "rf_speed_profile":
        cv = 0.30 if v_kmh < 50.0 else 0.15
        aero_speed_mult = math.sqrt(1.0 + 3.0 * cv * cv)
    elif variant == "rf_speed_profile_strong":
        cv = 0.45 if v_kmh < 50.0 else 0.20
        aero_speed_mult = math.sqrt(1.0 + 3.0 * cv * cv)

    f_aero = 0.5 * rho * cda * ((v_mps * aero_speed_mult) + cfg.v_wind_mps) ** 2
    f_roll = crr * total_mass_kg * G
    f_total = f_aero + f_roll
    length_m = distance_km * 1000.0
    t_s = length_m / v_mps

    eta_drive = cfg.eta_drive
    if variant == "rf_load_dep_eta":
        p_wheel_w = f_total * v_mps
        load_frac = min(max(p_wheel_w / max(ev.motor_power_kw * 1000.0, 1000.0), 0.01), 1.0)
        eta_drive = max(0.55, min(cfg.eta_drive * (1.0 - 0.25 * math.exp(-load_frac / 0.06)), 0.96))
    elif variant == "rf_load_dep_eta_mild":
        p_wheel_w = f_total * v_mps
        load_frac = min(max(p_wheel_w / max(ev.motor_power_kw * 1000.0, 1000.0), 0.01), 1.0)
        eta_drive = max(0.70, min(cfg.eta_drive * (1.0 - 0.15 * math.exp(-load_frac / 0.08)), 0.96))

    j_aero = f_aero * length_m / eta_drive
    j_roll = f_roll * length_m / eta_drive
    j_aux = p_aux_kw * 1000.0 * t_s
    j_hvac = p_hvac_kw * 1000.0 * t_s

    spk = _stops_per_km(v_kmh, cfg)
    ke_per_stop_j = 0.5 * total_mass_kg * (v_mps ** 2) * cfg.inertia_factor
    total_ke_j = spk * distance_km * ke_per_stop_j

    if variant == "baseline":
        j_regen = -total_ke_j * cfg.eta_regen
        j_inertia = total_ke_j * (1.0 - cfg.eta_regen) / eta_drive
    else:
        # True energy conservation: battery supplies full KE/eta_drive, regen returns KE*eta_regen
        j_regen = -total_ke_j * cfg.eta_regen
        j_inertia = total_ke_j / eta_drive

    total_j = j_aero + j_roll + j_regen + j_inertia + j_aux + j_hvac
    return total_j / 3600.0 / distance_km


def _predict_case(ev_specs: dict[str, dict[str, float]], ev_name: str, cfg: PhysicsConfig, variant: str) -> float:
    ev = EVSpecs(**ev_specs[ev_name])
    c = _sim_leg(
        ev,
        SCENARIO["distance_per_leg_km"],
        SCENARIO["city_speed_kmh"],
        SCENARIO["temperature_c"],
        SCENARIO["num_passengers"],
        SCENARIO["ac_on"],
        cfg,
        variant,
    )
    h = _sim_leg(
        ev,
        SCENARIO["distance_per_leg_km"],
        SCENARIO["highway_speed_kmh"],
        SCENARIO["temperature_c"],
        SCENARIO["num_passengers"],
        SCENARIO["ac_on"],
        cfg,
        variant,
    )
    w_c = SCENARIO["city_fraction"]
    return w_c * c + (1.0 - w_c) * h


def _calibrate_variant(
    ev_specs: dict[str, dict[str, float]],
    cases: list[dict],
    variant: str,
    refine: bool = True,
) -> tuple[float, float, float]:
    def rmse(p: float, e: float) -> float:
        cfg = PhysicsConfig(p_aux_kw=p, eta_regen=e)
        return math.sqrt(
            sum((_predict_case(ev_specs, c["ev_name"], cfg, variant) - c["measured_wh_per_km"]) ** 2 for c in cases)
            / len(cases)
        )

    p_grid = np.linspace(P_AUX_LO, P_AUX_HI, GRID_P_AUX_N)
    e_grid = np.linspace(ETA_LO, ETA_HI, GRID_ETA_N)
    best_r, best_p, best_e = float("inf"), P_AUX_LO, ETA_LO
    for p in p_grid:
        for e in e_grid:
            r = rmse(float(p), float(e))
            if r < best_r:
                best_r, best_p, best_e = r, float(p), float(e)

    if not refine:
        return best_p, best_e, best_r

    res = scipy.optimize.minimize(
        lambda x: rmse(float(np.clip(x[0], P_AUX_LO, P_AUX_HI)), float(np.clip(x[1], ETA_LO, ETA_HI))),
        [best_p, best_e],
        method="Nelder-Mead",
        options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 3000, "adaptive": True},
    )
    p_fit = float(np.clip(res.x[0], P_AUX_LO, P_AUX_HI))
    e_fit = float(np.clip(res.x[1], ETA_LO, ETA_HI))
    r_fit = rmse(p_fit, e_fit)
    return (best_p, best_e, best_r) if r_fit > best_r else (p_fit, e_fit, r_fit)


def _mc_band_coverage(
    ev_specs: dict[str, dict[str, float]],
    cases: list[dict],
    p_fit: float,
    e_fit: float,
    sigma_p: float,
    sigma_e: float,
    variant: str,
    n_mc: int = 1000,
    seed: int = 42,
) -> tuple[int, int, float]:
    rng = np.random.default_rng(seed)
    hits = 0
    widths: list[float] = []
    for c in cases:
        samples = np.empty(n_mc, dtype=float)
        for k in range(n_mc):
            cfg = PhysicsConfig(
                crr=float(np.clip(rng.normal(0.011, 0.002), 0.005, 0.025)),
                eta_drive=float(np.clip(rng.normal(0.92, 0.02), 0.70, 0.99)),
                eta_regen=float(np.clip(rng.normal(e_fit, sigma_e), ETA_LO, ETA_HI)),
                inertia_factor=float(np.clip(rng.normal(1.05, 0.02), 1.0, 1.2)),
                v_wind_mps=float(rng.normal(0.0, 2.0)),
                p_aux_kw=float(np.clip(rng.normal(p_fit, sigma_p), P_AUX_LO, P_AUX_HI)),
                stops_per_km_urban=float(max(0.1, rng.normal(1.5, 0.5))),
                stops_per_km_mixed=float(max(0.05, rng.normal(0.5, 0.2))),
                stops_per_km_highway=float(max(0.0, rng.normal(0.05, 0.02))),
            )
            samples[k] = _predict_case(ev_specs, c["ev_name"], cfg, variant)
        lo, hi = np.percentile(samples, [10, 90])
        widths.append(float(hi - lo))
        if lo <= c["measured_wh_per_km"] <= hi:
            hits += 1
    return hits, len(cases), float(np.mean(widths))


def run_investigation() -> dict[str, Any]:
    ev_specs = load_ev_specs()
    cases = _load_validation_cases()
    calib = [c for c in cases if c["ev_name"] in CALIBRATION_CASES]
    meas16 = [c["measured_wh_per_km"] for c in cases]

    cal_data = json.loads(CALIBRATED_PARAMS_JSON.read_text(encoding="utf-8"))
    sigma_p = float(cal_data.get("bootstrap_p_aux_std", 0.3771))
    sigma_e = float(cal_data.get("bootstrap_eta_regen_std", 0.0869))

    variants = [
        "baseline",
        "fix_stop_regen",
        "rf_load_dep_eta",
        "rf_load_dep_eta_mild",
        "rf_speed_profile",
        "rf_speed_profile_strong",
        "rf_crr_0125",
        "rf_crr_0135",
        "rf_crr_0150",
        "rf_crr_0165",
    ]
    results: list[dict[str, Any]] = []

    for variant in variants:
        p_fit, e_fit, cal_rmse = _calibrate_variant(ev_specs, calib, variant, refine=True)
        cfg_fit = PhysicsConfig(p_aux_kw=p_fit, eta_regen=e_fit)
        prior_preds = [_predict_case(ev_specs, c["ev_name"], PhysicsConfig(), variant) for c in cases]
        preds16 = [_predict_case(ev_specs, c["ev_name"], cfg_fit, variant) for c in cases]

        mae16 = float(np.mean([abs(a - b) for a, b in zip(preds16, meas16)]))
        mape16 = float(np.mean([abs(a - b) / b * 100.0 for a, b in zip(preds16, meas16)]))
        rho16 = float(scipy.stats.spearmanr(meas16, preds16).statistic)

        loo_preds = []
        for i in range(len(cases)):
            train_i = [c for j, c in enumerate(cases) if j != i]
            pi, ei, _ = _calibrate_variant(ev_specs, train_i, variant, refine=False)
            loo_preds.append(
                _predict_case(ev_specs, cases[i]["ev_name"], PhysicsConfig(p_aux_kw=pi, eta_regen=ei), variant)
            )

        loo_mae = float(np.mean([abs(a - b) for a, b in zip(loo_preds, meas16)]))
        loo_mape = float(np.mean([abs(a - b) / b * 100.0 for a, b in zip(loo_preds, meas16)]))
        loo_rho = float(scipy.stats.spearmanr(meas16, loo_preds).statistic)

        cov_hits, cov_n, cov_width = _mc_band_coverage(
            ev_specs, cases, p_fit, e_fit, sigma_p, sigma_e, variant, n_mc=1000, seed=42
        )

        results.append({
            "variant": variant,
            "prior_bias_wh_km": round(float(np.mean([a - b for a, b in zip(prior_preds, meas16)])), 2),
            "p_aux_kw": round(p_fit, 4),
            "p_aux_on_lower_bound": bool(p_fit <= P_AUX_LO + BOUND_TOL_P_AUX),
            "eta_regen": round(e_fit, 4),
            "eta_regen_on_bound": bool(e_fit <= ETA_LO + BOUND_TOL_ETA or e_fit >= ETA_HI - BOUND_TOL_ETA),
            "calib_rmse_wh_km": round(cal_rmse, 3),
            "all16_mae": round(mae16, 3),
            "all16_mape": round(mape16, 3),
            "all16_rho": round(rho16, 4),
            "loo_mae": round(loo_mae, 3),
            "loo_mape": round(loo_mape, 3),
            "loo_rho": round(loo_rho, 4),
            "mc_cov_n_inside": cov_hits,
            "mc_cov_n": cov_n,
            "mc_cov_pct": round(cov_hits / cov_n * 100.0, 2),
            "mc_mean_width_wh_km": round(cov_width, 2),
        })

    # Per-EV residuals for fix_stop_regen
    p_rf, e_rf, _ = _calibrate_variant(ev_specs, calib, "fix_stop_regen", refine=True)
    cfg_rf = PhysicsConfig(p_aux_kw=p_rf, eta_regen=e_rf)
    residuals = []
    for c in cases:
        sp = ev_specs[c["ev_name"]]
        pred = _predict_case(ev_specs, c["ev_name"], cfg_rf, "fix_stop_regen")
        residuals.append({
            "ev_name": c["ev_name"],
            "set": c["set"],
            "kerb_weight_kg": sp["kerb_weight_kg"],
            "drag_coefficient": sp["drag_coefficient"],
            "frontal_area_m2": sp["frontal_area_m2"],
            "motor_power_kw": sp["motor_power_kw"],
            "measured_wh_km": round(c["measured_wh_per_km"], 2),
            "predicted_wh_km": round(pred, 2),
            "error_wh_km": round(pred - c["measured_wh_per_km"], 2),
        })
    residuals.sort(key=lambda r: r["kerb_weight_kg"])

    return {
        "sigma_source": f"calibrated_params.json (p_aux={sigma_p:.4f}, eta_regen={sigma_e:.4f})",
        "variants": results,
        "fix_stop_regen_residuals": residuals,
    }


def main() -> None:
    print(json.dumps(run_investigation(), indent=2))


if __name__ == "__main__":
    main()
