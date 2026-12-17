"""
Phase 6.1: Physics parameter sensitivity analysis.

Quantifies which physics and vehicle parameters move predicted Wh/km most:
  1. One-at-a-time (OAT) +-1 sigma / +-assumed spread across all 16 EVs under
     the Autocar benchmark scenario (50% 35 km/h city + 50% 80 km/h highway,
     flat, 28 C, 2 occupants, AC on).
  2. Multi-regime OAT comparison on Tata Nexon EV 45 kWh (urban, highway,
     hilly, hot, cold).
  3. Monte Carlo standardized regression / variance-share decomposition
     (n = 1,000 seeded draws from data_gen._sample_config).

Usage:
    cd backend
    python scripts/sensitivity_analysis.py
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.core.ev_catalog import load_ev_specs
from app.core.ml.data_gen import CALIB_ETA_STD, CALIB_P_AUX_STD, _sample_config
from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, simulate_energy_simple
from app.core.validation import SCENARIO, _predict_wh_per_km, load_calibrated_config

DEFAULT_OUT_MD = _REPO_ROOT / "docs" / "SENSITIVITY_ANALYSIS.md"


def _parameter_perturbations(base_cfg: PhysicsConfig) -> list[dict[str, Any]]:
    """Return parameter perturbation specs using documented PARAM_CATALOGUE spreads."""
    return [
        {
            "name": "crr",
            "label": "Rolling resistance (Crr)",
            "unit": "dimensionless",
            "nominal": base_cfg.crr,
            "delta": 0.002,
            "spread_note": "N(0.011, 0.002) +-1 std",
            "apply": lambda c, d: replace(c, crr=max(0.005, c.crr + d)),
        },
        {
            "name": "v_wind_mps",
            "label": "Headwind (v_wind_mps)",
            "unit": "m/s",
            "nominal": base_cfg.v_wind_mps,
            "delta": 2.0,
            "spread_note": "N(0.0, 2.0) +-1 std (+headwind / -tailwind)",
            "apply": lambda c, d: replace(c, v_wind_mps=c.v_wind_mps + d),
        },
        {
            "name": "p_aux_kw",
            "label": "Auxiliary power (p_aux_kw)",
            "unit": "kW",
            "nominal": base_cfg.p_aux_kw,
            "delta": round(CALIB_P_AUX_STD, 4),
            "spread_note": f"+-1 bootstrap std ({CALIB_P_AUX_STD:.4f} kW; clipped >= 0)",
            "apply": lambda c, d: replace(c, p_aux_kw=max(0.0, c.p_aux_kw + d)),
        },
        {
            "name": "eta_drive",
            "label": "Drivetrain efficiency (eta_drive)",
            "unit": "fraction",
            "nominal": base_cfg.eta_drive,
            "delta": 0.02,
            "spread_note": "N(0.92, 0.02) +-1 std",
            "apply": lambda c, d: replace(c, eta_drive=float(np.clip(c.eta_drive + d, 0.70, 0.99))),
        },
        {
            "name": "eta_regen",
            "label": "Regen efficiency (eta_regen)",
            "unit": "fraction",
            "nominal": base_cfg.eta_regen,
            "delta": round(CALIB_ETA_STD, 4),
            "spread_note": f"+-1 bootstrap std ({CALIB_ETA_STD:.4f}; clipped [0.05, 0.95])",
            "apply": lambda c, d: replace(c, eta_regen=float(np.clip(c.eta_regen + d, 0.05, 0.95))),
        },
        {
            "name": "stops_per_km_urban",
            "label": "Urban stop frequency (stops_per_km_urban)",
            "unit": "stops/km",
            "nominal": base_cfg.stops_per_km_urban,
            "delta": 0.5,
            "spread_note": "Assumed +-0.5 stops/km",
            "apply": lambda c, d: replace(c, stops_per_km_urban=max(0.0, c.stops_per_km_urban + d)),
        },
        {
            "name": "stops_per_km_mixed",
            "label": "Mixed-road stop frequency (stops_per_km_mixed)",
            "unit": "stops/km",
            "nominal": base_cfg.stops_per_km_mixed,
            "delta": 0.25,
            "spread_note": "Assumed +-0.25 stops/km (50-90 km/h leg)",
            "apply": lambda c, d: replace(c, stops_per_km_mixed=max(0.0, c.stops_per_km_mixed + d)),
        },
        {
            "name": "stops_per_km_highway",
            "label": "Highway stop frequency (stops_per_km_highway)",
            "unit": "stops/km",
            "nominal": base_cfg.stops_per_km_highway,
            "delta": 0.05,
            "spread_note": "Assumed +-0.05 stops/km",
            "apply": lambda c, d: replace(c, stops_per_km_highway=max(0.0, c.stops_per_km_highway + d)),
        },
        {
            "name": "inertia_factor",
            "label": "Rotational inertia factor (inertia_factor)",
            "unit": "dimensionless",
            "nominal": base_cfg.inertia_factor,
            "delta": 0.02,
            "spread_note": "N(1.05, 0.02) +-1 std",
            "apply": lambda c, d: replace(c, inertia_factor=max(1.0, c.inertia_factor + d)),
        },
        {
            "name": "hvac_base_kw",
            "label": "HVAC base fan draw (hvac_base_kw)",
            "unit": "kW",
            "nominal": base_cfg.hvac_base_kw,
            "delta": 0.05,
            "spread_note": "N(0.20, 0.05) +-1 std",
            "apply": lambda c, d: replace(c, hvac_base_kw=max(0.0, c.hvac_base_kw + d)),
        },
    ]


def compute_oat_benchmark(base_cfg: PhysicsConfig) -> list[dict[str, Any]]:
    """Run OAT perturbations averaged across all 16 EVs on the fixed Autocar scenario."""
    ev_specs = load_ev_specs()
    ev_names = list(ev_specs.keys())
    baselines = {name: _predict_wh_per_km(name, base_cfg) for name in ev_names}

    rows: list[dict[str, Any]] = []
    for p in _parameter_perturbations(base_cfg):
        cfg_lo = p["apply"](base_cfg, -p["delta"])
        cfg_hi = p["apply"](base_cfg, +p["delta"])

        swings = []
        abs_pct = []
        lo_deltas = []
        hi_deltas = []
        for name in ev_names:
            w0 = baselines[name]
            w_lo = _predict_wh_per_km(name, cfg_lo)
            w_hi = _predict_wh_per_km(name, cfg_hi)
            swings.append(abs(w_hi - w_lo))
            abs_pct.append(100.0 * max(abs(w_hi - w0), abs(w_lo - w0)) / max(w0, 1e-6))
            lo_deltas.append(w_lo - w0)
            hi_deltas.append(w_hi - w0)

        rows.append({
            "name": p["name"],
            "label": p["label"],
            "nominal": round(float(p["nominal"]), 4),
            "delta": p["delta"],
            "spread_note": p["spread_note"],
            "mean_low_delta_wh_km": round(float(np.mean(lo_deltas)), 2),
            "mean_high_delta_wh_km": round(float(np.mean(hi_deltas)), 2),
            "mean_total_swing_wh_km": round(float(np.mean(swings)), 2),
            "max_abs_pct": round(float(np.mean(abs_pct)), 2),
        })

    # Vehicle spec uncertainty (assumed Cd / area in ev_models_seed.csv)
    for spec_field, label, delta, note in [
        ("drag_coefficient", "Assumed drag coefficient (Cd)", 0.03, "Assumed +-0.03 uncertainty"),
        ("frontal_area_m2", "Assumed frontal area (A)", 0.20, "Assumed +-0.20 m2 uncertainty"),
    ]:
        swings = []
        abs_pct = []
        lo_deltas = []
        hi_deltas = []
        for name in ev_names:
            base_s = dict(ev_specs[name])
            w0 = baselines[name]
            ev_lo = EVSpecs(**{**base_s, spec_field: max(0.15, base_s[spec_field] - delta)})
            ev_hi = EVSpecs(**{**base_s, spec_field: base_s[spec_field] + delta})
            def _run_ev(ev_obj: EVSpecs) -> float:
                c = simulate_energy_simple(
                    ev_obj, SCENARIO["distance_per_leg_km"], 0.0, 0.0,
                    SCENARIO["city_speed_kmh"], SCENARIO["temperature_c"],
                    num_passengers=SCENARIO["num_passengers"], ac_on=SCENARIO["ac_on"],
                    config=base_cfg,
                )
                h = simulate_energy_simple(
                    ev_obj, SCENARIO["distance_per_leg_km"], 0.0, 0.0,
                    SCENARIO["highway_speed_kmh"], SCENARIO["temperature_c"],
                    num_passengers=SCENARIO["num_passengers"], ac_on=SCENARIO["ac_on"],
                    config=base_cfg,
                )
                return 0.5 * c.total_wh_per_km + 0.5 * h.total_wh_per_km
            w_lo = _run_ev(ev_lo)
            w_hi = _run_ev(ev_hi)
            swings.append(abs(w_hi - w_lo))
            abs_pct.append(100.0 * max(abs(w_hi - w0), abs(w_lo - w0)) / max(w0, 1e-6))
            lo_deltas.append(w_lo - w0)
            hi_deltas.append(w_hi - w0)
        rows.append({
            "name": spec_field,
            "label": label,
            "nominal": "EV-specific",
            "delta": delta,
            "spread_note": note,
            "mean_low_delta_wh_km": round(float(np.mean(lo_deltas)), 2),
            "mean_high_delta_wh_km": round(float(np.mean(hi_deltas)), 2),
            "mean_total_swing_wh_km": round(float(np.mean(swings)), 2),
            "max_abs_pct": round(float(np.mean(abs_pct)), 2),
        })

    rows.sort(key=lambda r: r["mean_total_swing_wh_km"], reverse=True)
    return rows


def compute_regime_sensitivity(base_cfg: PhysicsConfig, ev_name: str = "Tata Nexon EV 45 kWh") -> list[dict[str, Any]]:
    """Measure OAT swings on key regimes: urban, highway, hilly, hot, cold."""
    spec = load_ev_specs()[ev_name]
    ev = EVSpecs(**spec)
    regimes = [
        {"regime": "Urban (25 km/h, 28 C, flat)", "dist": 40.0, "gain": 0.0, "loss": 0.0, "spd": 25.0, "temp": 28.0},
        {"regime": "Highway (100 km/h, 28 C, flat)", "dist": 100.0, "gain": 0.0, "loss": 0.0, "spd": 100.0, "temp": 28.0},
        {"regime": "Hilly (55 km/h, +-15 m/km, 28 C)", "dist": 60.0, "gain": 900.0, "loss": 900.0, "spd": 55.0, "temp": 28.0},
        {"regime": "Hot AC (50 km/h, 42 C, flat)", "dist": 60.0, "gain": 0.0, "loss": 0.0, "spd": 50.0, "temp": 42.0},
        {"regime": "Cold Heat (50 km/h, 5 C, flat)", "dist": 60.0, "gain": 0.0, "loss": 0.0, "spd": 50.0, "temp": 5.0},
    ]
    focus_params = ["crr", "v_wind_mps", "p_aux_kw", "eta_drive", "eta_regen"]
    p_map = {p["name"]: p for p in _parameter_perturbations(base_cfg)}

    out: list[dict[str, Any]] = []
    for reg in regimes:
        base_wh = simulate_energy_simple(
            ev, reg["dist"], reg["gain"], reg["loss"], reg["spd"], reg["temp"],
            num_passengers=2, ac_on=True, config=base_cfg,
        ).total_wh_per_km
        swings: dict[str, float] = {}
        for pname in focus_params:
            p = p_map[pname]
            w_lo = simulate_energy_simple(
                ev, reg["dist"], reg["gain"], reg["loss"], reg["spd"], reg["temp"],
                num_passengers=2, ac_on=True, config=p["apply"](base_cfg, -p["delta"]),
            ).total_wh_per_km
            w_hi = simulate_energy_simple(
                ev, reg["dist"], reg["gain"], reg["loss"], reg["spd"], reg["temp"],
                num_passengers=2, ac_on=True, config=p["apply"](base_cfg, +p["delta"]),
            ).total_wh_per_km
            swings[pname] = round(abs(w_hi - w_lo), 2)
        out.append({
            "regime": reg["regime"],
            "baseline_wh_km": round(base_wh, 2),
            "swings": swings,
        })
    return out


def compute_mc_variance_decomposition(
    ev_name: str = "Tata Nexon EV 45 kWh",
    n_mc: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Run seeded Monte Carlo draws and compute standardized regression variance shares."""
    rng = np.random.default_rng(seed)
    X_rows = []
    y = []
    param_names = ["crr", "eta_drive", "eta_regen", "p_aux_kw", "v_wind_mps", "hvac_base_kw"]
    for _ in range(n_mc):
        cfg = _sample_config(rng)
        X_rows.append([getattr(cfg, k) for k in param_names])
        y.append(_predict_wh_per_km(ev_name, cfg))

    X = np.asarray(X_rows, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    Xz = (X - X.mean(axis=0)) / np.maximum(X.std(axis=0, ddof=1), 1e-12)
    yz = (y_arr - y_arr.mean()) / max(y_arr.std(ddof=1), 1e-12)

    beta, _, _, _ = np.linalg.lstsq(Xz, yz, rcond=None)
    r2 = float(1.0 - np.sum((yz - Xz @ beta) ** 2) / np.sum(yz ** 2))
    beta_sq = beta ** 2
    share_pct = 100.0 * beta_sq / max(float(beta_sq.sum()), 1e-12)

    ranked = sorted(
        [
            {
                "parameter": name,
                "std_beta": round(float(b), 4),
                "variance_share_pct": round(float(s), 2),
            }
            for name, b, s in zip(param_names, beta, share_pct)
        ],
        key=lambda r: r["variance_share_pct"],
        reverse=True,
    )
    return {
        "ev_name": ev_name,
        "n_mc": n_mc,
        "seed": seed,
        "mean_wh_km": round(float(np.mean(y_arr)), 2),
        "std_wh_km": round(float(np.std(y_arr, ddof=1)), 2),
        "linear_r2": round(r2, 4),
        "ranked": ranked,
    }


def render_markdown(
    base_cfg: PhysicsConfig,
    oat_rows: list[dict[str, Any]],
    regime_rows: list[dict[str, Any]],
    mc_summary: dict[str, Any],
) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# RangeIQ Physics Sensitivity Analysis",
        "",
        f"Generated by `backend/scripts/sensitivity_analysis.py` on `{now}` using `backend/data/calibrated_params.json` "
        f"(`p_aux_kw={base_cfg.p_aux_kw:.4f} kW`, `eta_regen={base_cfg.eta_regen:.4f}`, `crr={base_cfg.crr}`, `eta_drive={base_cfg.eta_drive}`).",
        "",
        "## 1. One-at-a-Time Sensitivity Across All 16 EVs (Autocar Fixed Scenario)",
        "",
        "Scenario: 50% city (35 km/h) + 50% highway (80 km/h), flat road, 28 °C, 2 occupants, AC on. "
        "Each parameter is perturbed by its documented spread around the calibrated baseline.",
        "",
        "| Rank | Parameter | Spread | Mean Low Δ (Wh/km) | Mean High Δ (Wh/km) | Total Swing (Wh/km) | Max Abs % Change |",
        "|---:|---|---|---:|---:|---:|---:|",
    ]
    for idx, r in enumerate(oat_rows, start=1):
        lines.append(
            f"| {idx} | {r['label']} | {r['spread_note']} | {r['mean_low_delta_wh_km']:+.2f} | "
            f"{r['mean_high_delta_wh_km']:+.2f} | **{r['mean_total_swing_wh_km']:.2f}** | {r['max_abs_pct']:.2f}% |"
        )

    lines.extend([
        "",
        f"## 2. Regime-Specific Sensitivity (`{mc_summary['ev_name']}`)",
        "",
        "Total Wh/km swing across `[-delta, +delta]` in contrasting operating regimes:",
        "",
        "| Regime | Baseline (Wh/km) | `crr` | `v_wind_mps` | `p_aux_kw` | `eta_drive` | `eta_regen` |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for reg in regime_rows:
        s = reg["swings"]
        lines.append(
            f"| {reg['regime']} | {reg['baseline_wh_km']:.2f} | {s['crr']:.2f} | {s['v_wind_mps']:.2f} | "
            f"{s['p_aux_kw']:.2f} | {s['eta_drive']:.2f} | {s['eta_regen']:.2f} |"
        )

    lines.extend([
        "",
        f"## 3. Monte Carlo Variance Decomposition (`{mc_summary['ev_name']}`, n={mc_summary['n_mc']}, seed={mc_summary['seed']})",
        "",
        f"- Mean = `{mc_summary['mean_wh_km']:.2f}` Wh/km, SD = `{mc_summary['std_wh_km']:.2f}` Wh/km, linear standardized-regression $R^2 = {mc_summary['linear_r2']:.4f}$",
        "",
        "| Rank | Parameter | Standardized β | Variance Share (%) |",
        "|---:|---|---:|---:|",
    ])
    for idx, r in enumerate(mc_summary["ranked"], start=1):
        lines.append(
            f"| {idx} | `{r['parameter']}` | {r['std_beta']:+.4f} | **{r['variance_share_pct']:.2f}%** |"
        )

    top_oat = oat_rows[:3]
    top_mc = mc_summary["ranked"][:3]
    lines.extend([
        "",
        "## 4. Key Takeaways",
        "",
        "1. **Top OAT drivers (Wh/km swing)**: "
        + ", ".join(f"`{r['name']}` ({r['mean_total_swing_wh_km']:.1f} Wh/km)" for r in top_oat) + ".",
        "2. **Top Monte Carlo variance drivers**: "
        + ", ".join(f"`{r['parameter']}` ({r['variance_share_pct']:.1f}%)" for r in top_mc) + ".",
        "3. **Regime dependence**: Headwind (`v_wind_mps`) dominates at highway speed (quadratic aero term `(v + v_wind)^2`), "
        "`crr` stays consistently large across all flat-road speeds, `eta_regen` mostly matters in hilly/urban stop-and-go regimes, "
        "and `p_aux_kw` has large leverage per draw solely because its bootstrap std (`0.3771 kW`) is wide under calibration uncertainty.",
        "",
    ])
    return "\n".join(lines)


def run_sensitivity_analysis(output_path: Path | None = None) -> dict[str, Any]:
    base_cfg = load_calibrated_config()
    oat_rows = compute_oat_benchmark(base_cfg)
    regime_rows = compute_regime_sensitivity(base_cfg)
    mc_summary = compute_mc_variance_decomposition()
    md = render_markdown(base_cfg, oat_rows, regime_rows, mc_summary)
    target = output_path or DEFAULT_OUT_MD
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(md, encoding="utf-8")
    return {
        "output_path": str(target),
        "oat_rows": oat_rows,
        "regime_rows": regime_rows,
        "mc_summary": mc_summary,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run physics sensitivity analysis and write Markdown report.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()
    res = run_sensitivity_analysis(args.output)
    print(f"Sensitivity report written to {res['output_path']}")
    print("Top OAT parameters (mean Wh/km swing across 16 EVs):")
    for r in res["oat_rows"][:5]:
        print(f"  - {r['name']:22s}: {r['mean_total_swing_wh_km']:5.2f} Wh/km ({r['max_abs_pct']:.2f}%)")
    print("Monte Carlo variance share (n=1000, seed=42):")
    for r in res["mc_summary"]["ranked"]:
        print(f"  - {r['parameter']:22s}: {r['variance_share_pct']:5.2f}% (beta={r['std_beta']:+.3f})")


if __name__ == "__main__":
    main()
