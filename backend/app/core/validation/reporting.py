"""
Validation pipeline orchestrator and JSON reporting (zero web or database imports).
"""
from __future__ import annotations

import json
import logging

from app.core.physics_config import PhysicsConfig
from app.core.validation import calibration as _val_calib
from app.core.validation import data as _val_data
from app.core.validation import metrics as _val_metrics

logger = logging.getLogger(__name__)


def run_validation() -> dict:
    """
    Full calibration + validation pipeline:
      1. Grid-search + Nelder-Mead calibration on 5 cases -> calibrated_params.json
      2. 1,000-resample bootstrap uncertainty
      3. In-sample metrics, claimed baseline, Spearman rho, sensitivity, Gaadify check, residuals
      4. Leave-one-out out-of-sample evaluation across all 16 cases
      5. 10,000-resample bootstrap CIs + MC/ML band coverage -> validation_results.json
    """
    cases = _val_data._load_validation_cases()
    calib_cases = [c for c in cases if c["ev_name"] in _val_data.CALIBRATION_CASES]
    test_cases  = [c for c in cases if c["ev_name"] not in _val_data.CALIBRATION_CASES]

    logger.info("Calibrating on %d cases ...", len(calib_cases))
    p_aux_kw, eta_regen, structural_bound_hit = _val_calib._calibrate(calib_cases)
    logger.info("Calibrated: p_aux_kw=%.4f kW, eta_regen=%.4f", p_aux_kw, eta_regen)

    _, _, _, grid_profile = _val_calib._grid_search(calib_cases)
    rmse_calib_check = _val_calib._rmse(p_aux_kw, eta_regen, calib_cases)

    bootstrap_stats = _val_calib._bootstrap_uncertainty(calib_cases)
    _val_calib._write_calibrated_params(
        p_aux_kw, eta_regen, rmse_calib_check, grid_profile, bootstrap_stats, structural_bound_hit
    )

    config = PhysicsConfig(p_aux_kw=p_aux_kw, eta_regen=eta_regen)

    calib_results = [_val_metrics._per_case_result(c, config) for c in calib_cases]
    test_results  = [_val_metrics._per_case_result(c, config) for c in test_cases]
    all_results   = calib_results + test_results

    calib_metrics = _val_metrics._metrics(calib_results)
    test_metrics  = _val_metrics._metrics(test_results)

    claimed_errors_abs  = [abs(r["claimed_wh_per_km"] - r["measured_wh_per_km"]) for r in all_results]
    claimed_errors_pct  = [abs(r["claimed_pct_error"]) for r in all_results]
    claimed_baseline = {
        "mae_wh_per_km": round(sum(claimed_errors_abs) / len(claimed_errors_abs), 3),
        "mape_pct": round(sum(claimed_errors_pct) / len(claimed_errors_pct), 3),
    }

    spearman = _val_metrics._spearman(all_results)
    sensitivity = _val_metrics._sensitivity(config)
    cross_check = _val_metrics._gaadify_cross_check(config)
    diagnostics = _val_metrics._residual_diagnostics(all_results)

    logger.info("Running LOO validation ...")
    loo = _val_metrics._loo_validation(cases)

    logger.info("Running bootstrap CI computation ...")
    bootstrap_ci = _val_metrics._bootstrap_ci_metrics(
        cases, config, n=_val_metrics.LOO_BOOTSTRAP_N, seed=_val_metrics.LOO_BOOTSTRAP_SEED
    )

    missing_sources = _val_data.check_missing_independent_sources()

    logger.info("Running MC band coverage ...")
    mc_band_all    = _val_metrics._band_coverage_mc(cases)
    mc_band_calib  = _val_metrics._band_coverage_mc(calib_cases)
    mc_band_test   = _val_metrics._band_coverage_mc(test_cases)
    mc_band_loo    = _val_metrics._band_coverage_mc_loo(cases, loo["entries"])

    logger.info("Running ML band coverage ...")
    ml_band_all    = _val_metrics._band_coverage_ml(cases)
    ml_band_calib  = _val_metrics._band_coverage_ml(calib_cases)
    ml_band_test   = _val_metrics._band_coverage_ml(test_cases)

    output = {
        "scenario": _val_data.SCENARIO,
        "calibration_params": {
            "p_aux_kw": round(p_aux_kw, 4),
            "eta_regen": round(eta_regen, 4),
            "calibration_rmse_wh_per_km": round(rmse_calib_check, 4),
            "bootstrap_p_aux_std": round(bootstrap_stats["bootstrap_p_aux_std"], 4),
            "bootstrap_eta_regen_std": round(bootstrap_stats["bootstrap_eta_regen_std"], 4),
            "note": (
                "Calibrated on 5 cases via grid search + Nelder-Mead refinement. "
                "Crr, eta_drive, HVAC parameters held fixed at prior nominals. "
                "Single source of truth: calibrated_params.json."
            ),
        },
        "calibration_set": {
            "n": len(calib_results),
            "cases": sorted(_val_data.CALIBRATION_CASES),
            **calib_metrics,
        },
        "test_set": {
            "n": len(test_results),
            **test_metrics,
        },
        "all_cases_combined": {
            "n": len(all_results),
            **_val_metrics._metrics(all_results),
        },
        "claimed_baseline": claimed_baseline,
        "spearman_rank_correlation": spearman,
        "sensitivity": sensitivity,
        "cross_check_gaadify": {
            **cross_check,
            "calibration_set_cross_check": True,
            "independent": False,
            "note": (
                "CALIBRATION-SET CROSS-CHECK, NOT INDEPENDENT. "
                "Tata Tiago EV 24 kWh is part of the calibration set. "
                "This check verifies scenario assumptions only."
            ),
        },
        "residual_diagnostics": diagnostics,
        "loo_validation": loo,
        "bootstrap_ci": bootstrap_ci,
        "missing_independent_sources": {
            "n_missing": len(missing_sources),
            "ev_names": missing_sources,
            "note": (
                "EVs with empty 'independent_source_url' in validation_cases.csv. "
                "Run backend/scripts/check_sources.py to see this list."
            ),
        },
        "band_coverage": {
            "note": (
                "Band reflects assumed parameter uncertainty; "
                "coverage on road tests is the real check."
            ),
            "mc_all_cases": mc_band_all,
            "mc_calib_cases": mc_band_calib,
            "mc_test_cases": mc_band_test,
            "mc_loo_cases": mc_band_loo,
            "ml_all_cases": ml_band_all,
            "ml_calib_cases": ml_band_calib,
            "ml_test_cases": ml_band_test,
        },
        "results": all_results,
        "notes": [
            "Validation target is Wh/km on the usable-battery basis "
            "(= (usable_battery_kwh / battery_capacity_kwh) * 1000 / km_per_kWh for Autocar rows, "
            "matching simulator.range_km). Claimed baseline uses the same usable-battery basis.",
            "Test conditions for Autocar tests: Mumbai city+highway weekday loop, "
            "2 occupants, AC auto 22 degrees C, regen set per road type, fully charged. "
            "Average speed, ambient temperature and elevation are NOT published and "
            "are marked estimated in validation_cases.csv.",
            "Gaadify cross-check is a CALIBRATION-SET CROSS-CHECK, NOT INDEPENDENT. "
            "Tata Tiago EV 24 kWh is in the calibration set.",
            "LOO validation: each case predicted by a model fitted on the other "
            f"{len(cases) - 1} cases (grid search only per fold). "
            "This is the primary out-of-sample metric.",
        ],
    }

    _val_data.VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(_val_data.VALIDATION_JSON, "w", encoding="utf-8") as fh:
        json.dump(output, fh, indent=2)
    logger.info(
        "Validation complete -- calib MAPE=%.1f%%, test MAPE=%.1f%%, "
        "LOO MAPE=%.1f%%, claimed baseline MAPE=%.1f%%, Spearman rho=%.3f",
        calib_metrics["mape_pct"], test_metrics["mape_pct"],
        loo["mape_pct"], claimed_baseline["mape_pct"], spearman["rho"],
    )
    return output


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_validation()
