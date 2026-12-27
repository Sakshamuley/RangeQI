"""
Phase 1.1: Usable-battery fraction sensitivity analysis.

Recalibrates (p_aux_kw, eta_regen) and computes LOO MAE, MAPE, Spearman rho,
calibration RMSE, and all-case MAE/MAPE at assumed usable-battery fractions
0.90, 0.95, and 1.00 without modifying calibrated_params.json or validation_results.json.

Usage:
    cd backend
    python scripts/usable_fraction_sensitivity.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.core.physics_config import PhysicsConfig
from app.core.validation import (
    CALIBRATION_CASES,
    _calibrate,
    _load_validation_cases,
    _loo_validation,
    _metrics,
    _per_case_result,
    _rmse,
    _spearman,
)
from app.core.validation.calibration import BOUND_TOL_P_AUX, P_AUX_LO

FRACTIONS = (0.90, 0.95, 1.00)


def _scale_cases(base_cases: list[dict], fraction: float) -> list[dict]:
    """Return a copy of validation cases scaled to `fraction * nominal_battery_kwh`."""
    scaled: list[dict] = []
    for c in base_cases:
        usable_kwh = c["battery_kwh"] * fraction
        km_per_kwh = c["km_per_kwh"]
        if km_per_kwh is None or km_per_kwh <= 0:
            raise ValueError(f"{c['ev_name']}: missing valid km_per_kwh")
        meas_wh_per_km = (usable_kwh / c["battery_kwh"]) * (1000.0 / km_per_kwh)
        scaled.append({
            **c,
            "usable_battery_kwh": usable_kwh,
            "measured_wh_per_km": meas_wh_per_km,
        })
    return scaled


def main() -> None:
    base_cases = _load_validation_cases()
    results: list[dict] = []

    print(
        f"Usable-battery fraction sensitivity analysis "
        f"(n={len(base_cases)} validation cases, {len(CALIBRATION_CASES)} calibration cases)"
    )
    print(
        f"{'Frac':>5} | {'p_aux':>7} | {'bound':>5} | {'eta_reg':>7} | "
        f"{'CalRMSE':>7} | {'All MAE':>7} | {'All MAPE':>8} | {'LOO MAE':>7} | "
        f"{'LOO MAPE':>8} | {'LOO rho':>7}"
    )
    print("-" * 97)

    for frac in FRACTIONS:
        cases = _scale_cases(base_cases, frac)
        calib_cases = [c for c in cases if c["ev_name"] in CALIBRATION_CASES]
        p_aux, eta_regen, bound_hit = _calibrate(calib_cases)
        calib_rmse = _rmse(p_aux, eta_regen, calib_cases)

        cfg = PhysicsConfig(p_aux_kw=p_aux, eta_regen=eta_regen)
        all_res = [_per_case_result(c, cfg) for c in cases]
        all_m = _metrics(all_res)
        all_rho = _spearman(all_res)["rho"]

        loo = _loo_validation(cases)

        row = {
            "usable_fraction": frac,
            "n_cases": len(cases),
            "p_aux_kw": round(p_aux, 4),
            "p_aux_on_bound": bool(bound_hit or p_aux <= P_AUX_LO + BOUND_TOL_P_AUX),
            "eta_regen": round(eta_regen, 4),
            "calib_rmse_wh_per_km": round(calib_rmse, 4),
            "all_mae_wh_per_km": all_m["mae_wh_per_km"],
            "all_mape_pct": all_m["mape_pct"],
            "all_spearman_rho": all_rho,
            "loo_mae_wh_per_km": loo["mae_wh_per_km"],
            "loo_mape_pct": loo["mape_pct"],
            "loo_spearman_rho": loo["spearman_rho"],
        }
        results.append(row)

        print(
            f"{frac:5.2f} | {row['p_aux_kw']:7.4f} | {str(row['p_aux_on_bound']):>5} | "
            f"{row['eta_regen']:7.4f} | {row['calib_rmse_wh_per_km']:7.4f} | "
            f"{row['all_mae_wh_per_km']:7.3f} | {row['all_mape_pct']:7.3f}% | "
            f"{row['loo_mae_wh_per_km']:7.3f} | {row['loo_mape_pct']:7.3f}% | "
            f"{row['loo_spearman_rho']:7.4f}"
        )

    print("\nJSON summary:")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
