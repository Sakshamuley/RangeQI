"""
Validation metrics, LOO out-of-sample evaluation, bootstrap confidence intervals,
residual diagnostics, MC/ML band coverage, and sensitivity helpers
(zero web or database imports).
"""
from __future__ import annotations

import logging
import math

import numpy as np
import scipy.stats

from app.core.ev_catalog import load_ev_specs
from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, simulate_energy_simple
from app.core.validation import calibration as _val_calib
from app.core.validation import data as _val_data

logger = logging.getLogger(__name__)

LOO_BOOTSTRAP_N    = 10_000
LOO_BOOTSTRAP_SEED = 42
MC_BAND_N          = 1_000
MC_BAND_SEED       = 42


def _residual_diagnostics(all_results: list[dict]) -> dict:
    """Compute residuals (predicted - measured Wh/km) and check systematic bias vs mass/battery."""
    ev_specs = load_ev_specs()
    residuals = [r["predicted_wh_per_km"] - r["measured_wh_per_km"] for r in all_results]
    masses = [ev_specs[r["ev_name"]]["kerb_weight_kg"] for r in all_results]
    batteries = [ev_specs[r["ev_name"]]["battery_capacity_kwh"] for r in all_results]

    rho_mass, p_mass = scipy.stats.spearmanr(residuals, masses)
    rho_bat,  p_bat  = scipy.stats.spearmanr(residuals, batteries)

    return {
        "residuals_wh_per_km": [round(r, 3) for r in residuals],
        "ev_names": [r["ev_name"] for r in all_results],
        "spearman_vs_mass": {
            "rho": round(float(rho_mass), 4), "p_value": round(float(p_mass), 6),
        },
        "spearman_vs_battery_kwh": {
            "rho": round(float(rho_bat), 4), "p_value": round(float(p_bat), 6),
        },
        "interpretation": (
            "No physics term added unless residual pattern is systematic and "
            "explained by a single missing term. See ASSUMPTIONS.md."
        ),
    }


def _per_case_result(case: dict, config: PhysicsConfig) -> dict:
    """Compute predicted vs measured for one case (usable-battery basis)."""
    pred = _val_data._predict_wh_per_km(case["ev_name"], config)
    meas = case["measured_wh_per_km"]
    pct_err = (pred - meas) / meas * 100.0
    usable_kwh = case.get("usable_battery_kwh", case["battery_kwh"])
    claimed_wh_per_km = usable_kwh * 1000.0 / case["claimed_km"]
    return {
        "ev_name": case["ev_name"],
        "set": case["set"],
        "source_url": case["source_url"],
        "data_verified": case["data_verified"],
        "battery_basis": case.get("battery_basis", "usable"),
        "measured_wh_per_km": round(meas, 2),
        "predicted_wh_per_km": round(pred, 2),
        "pct_error": round(pct_err, 2),
        "claimed_wh_per_km": round(claimed_wh_per_km, 2),
        "claimed_pct_error": round((claimed_wh_per_km - meas) / meas * 100.0, 2),
    }


def _metrics(results: list[dict]) -> dict:
    errors = [abs(r["pct_error"]) for r in results]
    abs_errors = [abs(r["predicted_wh_per_km"] - r["measured_wh_per_km"]) for r in results]
    return {
        "mae_wh_per_km": round(sum(abs_errors) / len(abs_errors), 3),
        "mape_pct": round(sum(errors) / len(errors), 3),
    }


def _spearman(results: list[dict]) -> dict:
    measured = [r["measured_wh_per_km"] for r in results]
    predicted = [r["predicted_wh_per_km"] for r in results]
    rho, pval = scipy.stats.spearmanr(predicted, measured)
    return {"rho": round(float(rho), 4), "p_value": round(float(pval), 6)}


def _sensitivity(config: PhysicsConfig) -> list[dict]:
    """Run 30/70 and 70/30 city/highway splits in addition to 50/50 baseline."""
    all_cases = _val_data._load_validation_cases()
    out = []
    for label, frac in [("30% city / 70% highway", 0.30),
                         ("50% city / 50% highway (baseline)", 0.50),
                         ("70% city / 30% highway", 0.70)]:
        preds = []
        for c in all_cases:
            pred = _val_data._predict_wh_per_km(c["ev_name"], config, city_fraction=frac)
            meas = c["measured_wh_per_km"]
            preds.append({"ev": c["ev_name"], "pred": pred, "meas": meas})
        errors = [abs(p["pred"] - p["meas"]) / p["meas"] * 100.0 for p in preds]
        out.append({
            "label": label,
            "city_fraction": frac,
            "mape_pct": round(sum(errors) / len(errors), 3),
            "mae_wh_per_km": round(
                sum(abs(p["pred"] - p["meas"]) for p in preds) / len(preds), 3
            ),
        })
    return out


def _gaadify_cross_check(config: PhysicsConfig) -> dict:
    """Calibration-set cross-check: Gaadify Tiago EV 24 kWh Bengaluru test (loaded from CSV)."""
    case = _val_data._load_gaadify_case()
    ev_name = case["ev_name"]
    specs = load_ev_specs()[ev_name]
    ev = EVSpecs(**specs)
    d = 50.0
    city = simulate_energy_simple(
        ev, d, 0.0, 0.0,
        avg_speed_kmh=35.0,
        temperature_c=28.0,
        num_passengers=2,
        ac_on=True,
        luggage_kg=20.0,
        config=config,
    )
    hw = simulate_energy_simple(
        ev, d, 0.0, 0.0,
        avg_speed_kmh=80.0,
        temperature_c=28.0,
        num_passengers=2,
        ac_on=True,
        luggage_kg=20.0,
        config=config,
    )
    pred_wh_per_km = 0.40 * city.total_wh_per_km + 0.60 * hw.total_wh_per_km
    measured_wh_per_km = case["measured_wh_per_km"]
    pct_err = (pred_wh_per_km - measured_wh_per_km) / measured_wh_per_km * 100.0
    return {
        "source": "Gaadify Bengaluru test",
        "source_url": case["source_url"],
        "ev_name": ev_name,
        "tested_km_approx": int(round(case["tested_km"])),
        "battery_basis": case["battery_basis"],
        "usable_battery_kwh": round(case["usable_battery_kwh"], 2),
        "measured_wh_per_km": round(measured_wh_per_km, 2),
        "predicted_wh_per_km": round(pred_wh_per_km, 2),
        "pct_error": round(pct_err, 2),
        "scenario": (
            "40% city 35 km/h + 60% highway 80 km/h; 28 degrees C estimated; "
            "2 occupants + 20 kg luggage (luggage modelled as extra mass)"
        ),
        "note": (
            "CALIBRATION-SET CROSS-CHECK, NOT INDEPENDENT. "
            "Tata Tiago EV 24 kWh is part of the calibration set. "
            "This check verifies scenario assumptions only. "
            "Temperature and average speeds are not published; marked estimated."
        ),
    }


def _loo_validation(all_cases: list[dict]) -> dict:
    """Leave-one-out validation over all 16 Autocar cases."""
    logger.info("LOO validation over %d cases …", len(all_cases))
    entries: list[dict] = []

    for i, held_out in enumerate(all_cases):
        train_cases = [c for j, c in enumerate(all_cases) if j != i]
        best_p, best_e, _, _ = _val_calib._grid_search(train_cases)
        config = PhysicsConfig(p_aux_kw=best_p, eta_regen=best_e)
        pred = _val_data._predict_wh_per_km(held_out["ev_name"], config)
        meas = held_out["measured_wh_per_km"]
        abs_err = abs(pred - meas)
        pct_err = abs_err / meas * 100.0
        entries.append({
            "ev_name": held_out["ev_name"],
            "set": held_out["set"],
            "measured_wh_per_km": round(meas, 3),
            "predicted_wh_per_km": round(pred, 3),
            "abs_error_wh_per_km": round(abs_err, 3),
            "pct_error": round(pct_err, 3),
            "loo_p_aux_kw": round(best_p, 4),
            "loo_eta_regen": round(best_e, 4),
        })
        if (i + 1) % 4 == 0:
            logger.info("  LOO %d / %d done", i + 1, len(all_cases))

    abs_errors = [e["abs_error_wh_per_km"] for e in entries]
    pct_errors = [e["pct_error"] for e in entries]
    mae = float(np.mean(abs_errors))
    mape = float(np.mean(pct_errors))
    meas_arr = np.array([e["measured_wh_per_km"] for e in entries])
    pred_arr = np.array([e["predicted_wh_per_km"] for e in entries])
    rho, pval = scipy.stats.spearmanr(pred_arr, meas_arr)

    logger.info("LOO result — MAE=%.3f Wh/km, MAPE=%.2f%%, Spearman rho=%.4f", mae, mape, rho)
    return {
        "n": len(entries),
        "mae_wh_per_km": round(mae, 4),
        "mape_pct": round(mape, 4),
        "spearman_rho": round(float(rho), 4),
        "spearman_p_value": round(float(pval), 6),
        "entries": entries,
        "note": (
            "Out-of-sample LOO: each case predicted by a model fitted on "
            "the other 15 Autocar cases. Grid search only (no local refine) per fold."
        ),
    }


def _bootstrap_ci_metrics(
    all_cases: list[dict],
    full_config: PhysicsConfig,
    n: int = LOO_BOOTSTRAP_N,
    seed: int = LOO_BOOTSTRAP_SEED,
) -> dict:
    """Bootstrap 95% CIs (10,000 resamples, seeded) for MAE, MAPE, Spearman, and paired diff."""
    rng = np.random.default_rng(seed)
    n_cases = len(all_cases)

    preds = np.array([_val_data._predict_wh_per_km(c["ev_name"], full_config) for c in all_cases])
    meas  = np.array([c["measured_wh_per_km"] for c in all_cases])
    claimed = np.array([c.get("usable_battery_kwh", c["battery_kwh"]) * 1000.0 / c["claimed_km"] for c in all_cases])

    boot_mae: list[float] = []
    boot_mape: list[float] = []
    boot_rho: list[float] = []
    boot_paired_diff: list[float] = []

    logger.info("Bootstrap CI computation (%d resamples) …", n)
    for i in range(n):
        idx = rng.integers(0, n_cases, size=n_cases)
        p_b = preds[idx]
        m_b = meas[idx]
        c_b = claimed[idx]
        ae  = np.abs(p_b - m_b)
        boot_mae.append(float(np.mean(ae)))
        boot_mape.append(float(np.mean(ae / m_b * 100.0)))
        rho_b, _ = scipy.stats.spearmanr(p_b, m_b)
        boot_rho.append(float(rho_b))
        claimed_ae = np.abs(c_b - m_b)
        boot_paired_diff.append(float(np.mean(ae) - float(np.mean(claimed_ae))))

        if (i + 1) % 2000 == 0:
            logger.info("  Bootstrap CI %d / %d done", i + 1, n)

    def _ci(arr: list) -> dict:
        a = np.array(arr)
        return {
            "mean": round(float(np.mean(a)), 5),
            "ci_lower_95": round(float(np.percentile(a, 2.5)), 5),
            "ci_upper_95": round(float(np.percentile(a, 97.5)), 5),
        }

    return {
        "n": n,
        "seed": seed,
        "note": (
            "Bootstrap CIs use the full calibrated config — this is IN-SAMPLE uncertainty. "
            "Out-of-sample uncertainty is reported in loo_validation."
        ),
        "mae_wh_per_km": _ci(boot_mae),
        "mape_pct": _ci(boot_mape),
        "spearman_rho": _ci(boot_rho),
        "paired_diff_vs_claimed_mae": _ci(boot_paired_diff),
    }


def _wilson_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Wilson score 95% CI for a proportion k/n."""
    if n == 0:
        return (0.0, 1.0)
    z = float(scipy.stats.norm.ppf(1.0 - alpha / 2.0))
    p_hat = k / n
    denom = 1.0 + z ** 2 / n
    centre = (p_hat + z ** 2 / (2 * n)) / denom
    spread = z * math.sqrt(p_hat * (1.0 - p_hat) / n + z ** 2 / (4 * n ** 2)) / denom
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def _compute_mc_coverage_from_centres(
    cases: list[dict],
    centres_by_ev: dict[str, tuple[float, float]] | None = None,
    n_draws: int | None = None,
    seed: int | None = None,
    note: str | None = None,
) -> dict:
    """Evaluate Monte Carlo [p10, p90] band coverage with Wilson 95% CIs."""
    from app.core.ml.data_gen import (
        CALIB_ETA_STD,
        CALIB_P_AUX_STD,
    )
    from app.core.ml.data_gen import _sample_config as _sample_cfg

    draws = MC_BAND_N if n_draws is None else n_draws
    mc_seed = MC_BAND_SEED if seed is None else seed
    rng = np.random.default_rng(mc_seed)
    details: list[dict] = []
    inside = 0

    for c in cases:
        ev_name = c["ev_name"]
        wh_samples: list[float] = []
        fold_centre = centres_by_ev.get(ev_name) if centres_by_ev else None

        for _ in range(draws):
            cfg = _sample_cfg(rng)
            if fold_centre is not None:
                p_ctr, e_ctr = fold_centre
                p_draw = float(np.clip(rng.normal(p_ctr, CALIB_P_AUX_STD), 0.05, 3.0))
                e_draw = float(np.clip(rng.normal(e_ctr, CALIB_ETA_STD), 0.05, 0.95))
                cfg = PhysicsConfig(
                    crr=cfg.crr,
                    eta_drive=cfg.eta_drive,
                    eta_regen=e_draw,
                    p_aux_kw=p_draw,
                    v_wind_mps=cfg.v_wind_mps,
                    hvac_base_kw=cfg.hvac_base_kw,
                    hvac_heat_coef_kw_per_c=cfg.hvac_heat_coef_kw_per_c,
                    hvac_cool_coef_kw_per_c=cfg.hvac_cool_coef_kw_per_c,
                )
            wh_samples.append(_val_data._predict_wh_per_km(ev_name, cfg))

        arr = np.array(wh_samples)
        p10 = float(np.percentile(arr, 10))
        p50 = float(np.percentile(arr, 50))
        p90 = float(np.percentile(arr, 90))
        meas = c["measured_wh_per_km"]
        in_band = p10 <= meas <= p90
        if in_band:
            inside += 1
        details.append({
            "ev_name": ev_name,
            "measured_wh_per_km": round(meas, 3),
            "mc_p10_wh_per_km": round(p10, 3),
            "mc_p50_wh_per_km": round(p50, 3),
            "mc_p90_wh_per_km": round(p90, 3),
            "band_width_wh_per_km": round(p90 - p10, 3),
            "in_band": in_band,
        })

    n = len(cases)
    lo, hi = _wilson_ci(inside, n)
    mean_width = float(np.mean([d["band_width_wh_per_km"] for d in details])) if details else 0.0
    logger.info(
        "MC band coverage: %d / %d = %.1f%% (Wilson 95%% CI [%.1f%%, %.1f%%])",
        inside, n, 100 * inside / max(n, 1), 100 * lo, 100 * hi,
    )
    return {
        "n": n,
        "n_inside_band": inside,
        "coverage": round(inside / max(n, 1), 4),
        "wilson_ci_95_lower": round(lo, 4),
        "wilson_ci_95_upper": round(hi, 4),
        "mean_band_width_wh_per_km": round(mean_width, 3),
        "n_draws": draws,
        "seed": mc_seed,
        "note": note or (
            "Band reflects assumed parameter uncertainty (bootstrap-derived sigmas). "
            "Coverage on road tests is the real check."
        ),
        "details": details,
    }


def _band_coverage_mc(
    cases: list[dict],
    n_draws: int | None = None,
    seed: int | None = None,
) -> dict:
    """Compute [p10, p90] Monte Carlo band coverage for cases."""
    return _compute_mc_coverage_from_centres(cases, centres_by_ev=None, n_draws=n_draws, seed=seed)


def _band_coverage_mc_loo(
    cases: list[dict],
    loo_entries: list[dict],
    n_draws: int | None = None,
    seed: int | None = None,
) -> dict:
    """Out-of-sample LOO Monte Carlo band coverage."""
    centres = {
        e["ev_name"]: (float(e["loo_p_aux_kw"]), float(e["loo_eta_regen"]))
        for e in loo_entries
    }
    return _compute_mc_coverage_from_centres(
        cases,
        centres_by_ev=centres,
        n_draws=n_draws,
        seed=seed,
        note=(
            "Out-of-sample LOO MC coverage (fold centres refitted on other 15 cases). "
            "Band reflects assumed parameter uncertainty; coverage on road tests is the real check."
        ),
    )


def _band_coverage_ml(cases: list[dict]) -> dict:
    """Evaluate QuantilePredictor [p10, p90] coverage on validation cases."""
    from app.core.ml.predict import QuantilePredictor

    predictor: QuantilePredictor | None = None
    try:
        predictor = QuantilePredictor()
        ml_available = predictor.is_ready
    except Exception:
        predictor = None
        ml_available = False

    details: list[dict] = []
    inside = 0

    ev_specs = load_ev_specs()
    for c in cases:
        specs = ev_specs.get(c["ev_name"])
        if specs is None or not ml_available or predictor is None:
            details.append({
                "ev_name": c["ev_name"],
                "measured_wh_per_km": round(c["measured_wh_per_km"], 3),
                "ml_p10_wh_per_km": None,
                "ml_p50_wh_per_km": None,
                "ml_p90_wh_per_km": None,
                "band_width_wh_per_km": None,
                "in_band": None,
                "note": "ML model unavailable or EV not in EV_SPECS",
            })
            continue

        ev = EVSpecs(**specs)
        try:
            leg_d = float(_val_data.SCENARIO["distance_per_leg_km"])
            temp_c = float(_val_data.SCENARIO["temperature_c"])
            pax = int(_val_data.SCENARIO["num_passengers"])
            ac = bool(_val_data.SCENARIO["ac_on"])
            city_pred = predictor.predict(
                ev=ev,
                distance_km=leg_d,
                mean_gradient_mpkm=0.0,
                elevation_gain_per_km=0.0,
                elevation_loss_per_km=0.0,
                avg_speed_kmh=float(_val_data.SCENARIO["city_speed_kmh"]),
                highway_fraction=0.0,
                urban_fraction=1.0,
                mixed_fraction=0.0,
                speed_std_kmh=0.0,
                headwind_mps=0.0,
                temperature_c=temp_c,
                num_passengers=pax,
                ac_on=ac,
                driving_style="normal",
            )
            hw_pred = predictor.predict(
                ev=ev,
                distance_km=leg_d,
                mean_gradient_mpkm=0.0,
                elevation_gain_per_km=0.0,
                elevation_loss_per_km=0.0,
                avg_speed_kmh=float(_val_data.SCENARIO["highway_speed_kmh"]),
                highway_fraction=0.0,
                urban_fraction=0.0,
                mixed_fraction=1.0,
                speed_std_kmh=0.0,
                headwind_mps=0.0,
                temperature_c=temp_c,
                num_passengers=pax,
                ac_on=ac,
                driving_style="normal",
            )
            w_c = float(_val_data.SCENARIO["city_fraction"])
            w_h = 1.0 - w_c
            p10 = w_c * city_pred.p10_wh_per_km + w_h * hw_pred.p10_wh_per_km
            p50 = w_c * city_pred.p50_wh_per_km + w_h * hw_pred.p50_wh_per_km
            p90 = w_c * city_pred.p90_wh_per_km + w_h * hw_pred.p90_wh_per_km
        except Exception as exc:
            details.append({
                "ev_name": c["ev_name"],
                "measured_wh_per_km": round(c["measured_wh_per_km"], 3),
                "ml_p10_wh_per_km": None,
                "ml_p50_wh_per_km": None,
                "ml_p90_wh_per_km": None,
                "band_width_wh_per_km": None,
                "in_band": None,
                "note": f"ML predict failed: {exc}",
            })
            continue

        meas = c["measured_wh_per_km"]
        in_band = p10 <= meas <= p90
        if in_band:
            inside += 1
        details.append({
            "ev_name": c["ev_name"],
            "measured_wh_per_km": round(meas, 3),
            "ml_p10_wh_per_km": round(p10, 3),
            "ml_p50_wh_per_km": round(p50, 3),
            "ml_p90_wh_per_km": round(p90, 3),
            "band_width_wh_per_km": round(p90 - p10, 3),
            "in_band": in_band,
        })

    valid_details = [d for d in details if d.get("in_band") is not None]
    n = len(valid_details)
    lo, hi = _wilson_ci(inside, n) if n > 0 else (0.0, 1.0)
    widths = [d["band_width_wh_per_km"] for d in valid_details if d.get("band_width_wh_per_km") is not None]
    mean_width = float(np.mean(widths)) if widths else None

    logger.info(
        "ML band coverage: %d / %d = %.1f%% (Wilson 95%% CI [%.1f%%, %.1f%%])",
        inside, n, 100 * inside / max(n, 1), 100 * lo, 100 * hi,
    )
    return {
        "n": n,
        "n_inside_band": inside,
        "coverage": round(inside / max(n, 1), 4) if n > 0 else None,
        "wilson_ci_95_lower": round(lo, 4) if n > 0 else None,
        "wilson_ci_95_upper": round(hi, 4) if n > 0 else None,
        "mean_band_width_wh_per_km": round(mean_width, 3) if mean_width is not None else None,
        "ml_available": ml_available,
        "note": (
            "Band reflects assumed parameter uncertainty (from ML model training). "
            "Coverage on road tests is the real check."
        ),
        "details": details,
    }
