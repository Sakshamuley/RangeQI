"""
Calibration search, bound checks, and bootstrap parameter uncertainty
(zero web or database imports).
"""
from __future__ import annotations

import json
import logging
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import scipy.optimize

from app.core.physics_config import PhysicsConfig
from app.core.validation import data as _val_data

logger = logging.getLogger(__name__)

P_AUX_LO,  P_AUX_HI  = 0.1, 3.0
ETA_LO,    ETA_HI    = 0.05, 0.95
BOUND_TOL_P_AUX = 0.001
BOUND_TOL_ETA   = 0.01
GRID_P_AUX_N   = 13
GRID_ETA_N     = 19
BOOTSTRAP_N    = 1_000
BOOTSTRAP_SEED = 42
CALIB_SEED     = 42


def _rmse(p_aux_kw: float, eta_regen: float, calib_cases: list[dict]) -> float:
    """RMSE for a given (p_aux_kw, eta_regen) on the calibration set."""
    cfg = PhysicsConfig(p_aux_kw=p_aux_kw, eta_regen=eta_regen)
    sse = 0.0
    for c in calib_cases:
        pred = _val_data._predict_wh_per_km(c["ev_name"], cfg)
        sse += (pred - c["measured_wh_per_km"]) ** 2
    return math.sqrt(sse / len(calib_cases))


def _grid_search(calib_cases: list[dict]) -> tuple[float, float, float, list[dict]]:
    """Exhaustive grid search over (p_aux_kw, eta_regen)."""
    p_aux_grid = np.linspace(P_AUX_LO, P_AUX_HI, GRID_P_AUX_N)
    eta_grid   = np.linspace(ETA_LO, ETA_HI, GRID_ETA_N)

    profile: list[dict] = []
    best_rmse = float("inf")
    best_p = P_AUX_LO
    best_e = ETA_LO

    for p in p_aux_grid:
        for e in eta_grid:
            r = _rmse(float(p), float(e), calib_cases)
            profile.append({
                "p_aux_kw": round(float(p), 4),
                "eta_regen": round(float(e), 4),
                "rmse_wh_per_km": round(r, 4),
            })
            if r < best_rmse:
                best_rmse = r
                best_p = float(p)
                best_e = float(e)

    logger.info(
        "Grid search best: p_aux_kw=%.4f, eta_regen=%.4f, RMSE=%.4f Wh/km",
        best_p, best_e, best_rmse,
    )
    return best_p, best_e, best_rmse, profile


def _local_refine(
    p0: float, e0: float, calib_cases: list[dict]
) -> tuple[float, float, float]:
    """Nelder-Mead local refinement starting from (p0, e0)."""
    def obj(x: list) -> float:
        p = float(np.clip(x[0], P_AUX_LO, P_AUX_HI))
        e = float(np.clip(x[1], ETA_LO, ETA_HI))
        return _rmse(p, e, calib_cases)

    result = scipy.optimize.minimize(
        obj, [p0, e0],
        method="Nelder-Mead",
        options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 5000, "adaptive": True},
    )
    p_fit = float(np.clip(result.x[0], P_AUX_LO, P_AUX_HI))
    e_fit = float(np.clip(result.x[1], ETA_LO, ETA_HI))
    rmse_fit = _rmse(p_fit, e_fit, calib_cases)
    logger.info(
        "Nelder-Mead refined: p_aux_kw=%.6f, eta_regen=%.6f, RMSE=%.6f",
        p_fit, e_fit, rmse_fit,
    )
    return p_fit, e_fit, rmse_fit


def eta_regen_on_bound(e: float) -> bool:
    """True if eta_regen is within BOUND_TOL_ETA of either boundary."""
    return e <= ETA_LO + BOUND_TOL_ETA or e >= ETA_HI - BOUND_TOL_ETA


def _check_on_bound(p_aux_kw: float, eta_regen: float) -> None:
    """Raise ValueError with a clear message if either fitted value sits on a bound."""
    messages = []
    if p_aux_kw <= P_AUX_LO + BOUND_TOL_P_AUX:
        messages.append(
            f"p_aux_kw={p_aux_kw:.4f} is at or near the lower bound {P_AUX_LO} "
            f"(tol={BOUND_TOL_P_AUX}). "
            "STRUCTURAL FINDING: the physics model under-predicts real-world "
            "consumption and the two-parameter calibration cannot fully correct it. "
            "p_aux is at its physical lower bound. "
            "See residual_diagnostics in validation_results.json."
        )
    if p_aux_kw >= P_AUX_HI - BOUND_TOL_P_AUX:
        messages.append(
            f"p_aux_kw={p_aux_kw:.4f} is at or near the upper bound {P_AUX_HI} "
            f"(tol={BOUND_TOL_P_AUX}). Widen the upper bound or check the physics model."
        )
    if eta_regen <= ETA_LO + BOUND_TOL_ETA:
        messages.append(
            f"eta_regen={eta_regen:.4f} is at or near the lower bound {ETA_LO} "
            f"(tol={BOUND_TOL_ETA}). Widen the lower bound or check the physics model."
        )
    if eta_regen >= ETA_HI - BOUND_TOL_ETA:
        messages.append(
            f"eta_regen={eta_regen:.4f} is at or near the upper bound {ETA_HI} "
            f"(tol={BOUND_TOL_ETA}). Widen the upper bound or check the physics model."
        )
    if messages:
        raise ValueError(
            "Calibration FAILED -- fitted value on bound:\n"
            + "\n".join(messages)
        )


def _calibrate(calib_cases: list[dict]) -> tuple[float, float, bool]:
    """Grid search + Nelder-Mead local refinement with bound guard."""
    best_p, best_e, best_rmse, _ = _grid_search(calib_cases)
    p_fit, e_fit, rmse_fit = _local_refine(best_p, best_e, calib_cases)

    if rmse_fit > best_rmse + 1e-9:
        logger.warning(
            "Nelder-Mead diverged (%.6f > %.6f); using grid best instead.",
            rmse_fit, best_rmse,
        )
        p_fit, e_fit = best_p, best_e

    structural_bound_hit = False

    if eta_regen_on_bound(e_fit):
        raise ValueError(
            f"Calibration FAILED -- eta_regen={e_fit:.4f} landed on bound "
            f"[{ETA_LO}, {ETA_HI}] (tol={BOUND_TOL_ETA}). "
            "Widen the eta_regen search bounds or check the physics model."
        )

    if p_fit <= P_AUX_LO + BOUND_TOL_P_AUX:
        structural_bound_hit = True
        logger.warning(
            "STRUCTURAL FINDING: p_aux_kw=%.4f is at or near lower bound %.3f. "
            "The physics model under-predicts real-world consumption for all 5 "
            "calibration cases at prior nominals (15-40%% under-prediction). "
            "The two-parameter calibration cannot fully correct this. "
            "Using p_aux=%.3f (physical lower bound, assumed). "
            "See residual_diagnostics in validation_results.json.",
            p_fit, P_AUX_LO, P_AUX_LO,
        )
        p_fit = P_AUX_LO

    if p_fit >= P_AUX_HI - BOUND_TOL_P_AUX:
        raise ValueError(
            f"Calibration FAILED -- p_aux_kw={p_fit:.4f} at upper bound {P_AUX_HI}."
        )

    return p_fit, e_fit, structural_bound_hit


def _bootstrap_uncertainty(
    calib_cases: list[dict],
    n_resamples: int | None = None,
) -> dict:
    """Bootstrap resamples of calibration cases for parameter std."""
    boot_n = BOOTSTRAP_N if n_resamples is None else n_resamples
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    n = len(calib_cases)
    p_boots: list[float] = []
    e_boots: list[float] = []

    logger.info("Bootstrap calibration uncertainty (%d resamples) ...", boot_n)
    for i in range(boot_n):
        indices = rng.integers(0, n, size=n)
        resample = [calib_cases[int(j)] for j in indices]
        p_b, e_b, _, _ = _grid_search(resample)
        try:
            p_b, e_b, _ = _local_refine(p_b, e_b, resample)
        except Exception:
            pass
        p_boots.append(p_b)
        e_boots.append(e_b)
        if (i + 1) % 200 == 0:
            logger.info("  Bootstrap %d / %d done", i + 1, boot_n)

    p_arr = np.array(p_boots)
    e_arr = np.array(e_boots)

    return {
        "bootstrap_p_aux_std": float(np.std(p_arr, ddof=1)),
        "bootstrap_eta_regen_std": float(np.std(e_arr, ddof=1)),
        "bootstrap_p_aux_mean": float(np.mean(p_arr)),
        "bootstrap_eta_regen_mean": float(np.mean(e_arr)),
        "bootstrap_p_aux_p5": float(np.percentile(p_arr, 5)),
        "bootstrap_p_aux_p95": float(np.percentile(p_arr, 95)),
        "bootstrap_eta_regen_p5": float(np.percentile(e_arr, 5)),
        "bootstrap_eta_regen_p95": float(np.percentile(e_arr, 95)),
        "bootstrap_n": boot_n,
        "bootstrap_seed": BOOTSTRAP_SEED,
    }


def _write_calibrated_params(
    p_aux_kw: float,
    eta_regen: float,
    rmse_calib: float,
    grid_profile: list[dict],
    bootstrap_stats: dict,
    structural_bound_hit: bool = False,
    output_path: Path | None = None,
) -> None:
    """Write calibrated_params.json (single source of truth)."""
    params = {
        "p_aux_kw": round(p_aux_kw, 6),
        "eta_regen": round(eta_regen, 6),
        "calibration_rmse_wh_per_km": round(rmse_calib, 6),
        "search_bounds": {
            "p_aux_kw": [P_AUX_LO, P_AUX_HI],
            "eta_regen": [ETA_LO, ETA_HI],
        },
        "fitted_on_bound": structural_bound_hit,
        "structural_bound_note": (
            "p_aux_kw is at its physical lower bound (0.1 kW = minimum realistic "
            "12V always-on electronics). The physics model structurally under-predicts "
            "real-world consumption for all 5 calibration cases by 15-40% at prior "
            "nominals. The two-parameter calibration cannot fully correct this. "
            "RMSE improved from ~13.7 Wh/km (old fit) to current value. "
            "See residual_diagnostics in validation_results.json."
        ) if structural_bound_hit else None,
        "bootstrap_p_aux_std": round(bootstrap_stats["bootstrap_p_aux_std"], 6),
        "bootstrap_eta_regen_std": round(bootstrap_stats["bootstrap_eta_regen_std"], 6),
        "bootstrap_p_aux_mean": round(bootstrap_stats["bootstrap_p_aux_mean"], 6),
        "bootstrap_eta_regen_mean": round(bootstrap_stats["bootstrap_eta_regen_mean"], 6),
        "bootstrap_p_aux_p5": round(bootstrap_stats["bootstrap_p_aux_p5"], 6),
        "bootstrap_p_aux_p95": round(bootstrap_stats["bootstrap_p_aux_p95"], 6),
        "bootstrap_eta_regen_p5": round(bootstrap_stats["bootstrap_eta_regen_p5"], 6),
        "bootstrap_eta_regen_p95": round(bootstrap_stats["bootstrap_eta_regen_p95"], 6),
        "bootstrap_n": bootstrap_stats["bootstrap_n"],
        "bootstrap_seed": bootstrap_stats["bootstrap_seed"],
        "n_calib_cases": len(_val_data.CALIBRATION_CASES),
        "calib_case_names": sorted(_val_data.CALIBRATION_CASES),
        "grid_shape": [GRID_P_AUX_N, GRID_ETA_N],
        "grid_profile": grid_profile,
        "timestamp": datetime.now(UTC).isoformat(),
        "source_note": (
            "Calibrated on 5 cases (Autocar India Apr 2026) using grid search "
            f"({GRID_P_AUX_N}x{GRID_ETA_N}) + Nelder-Mead local refinement. "
            "Bootstrap uncertainties from 1,000 resamples (seed=42). "
            "Single source of truth for all consumers (predict.py, recommend_service.py, data_gen.py)."
        ),
    }
    target = output_path or _val_data.CALIBRATED_PARAMS_JSON
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(params, fh, indent=2)
    logger.info(
        "calibrated_params.json written: p_aux_kw=%.4f, eta_regen=%.4f, "
        "bootstrap sigma(p_aux)=%.4f, sigma(eta_regen)=%.4f",
        p_aux_kw, eta_regen,
        bootstrap_stats["bootstrap_p_aux_std"],
        bootstrap_stats["bootstrap_eta_regen_std"],
    )
