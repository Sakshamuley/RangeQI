"""
Monte Carlo training data generator for the RangeIQ ML emulator.

Each row represents one (EV, trip) scenario.  For each scenario, the physics
model is evaluated N_MC_SAMPLES times with randomly drawn uncertain parameters
(Crr, eta_drive, eta_regen, p_aux, HVAC scale, headwind, usable battery
fraction).  The p10/p50/p90 of the resulting Wh/km values become the targets
for the quantile-regression ML layer.

IMPORTANT: The p10–p90 band reflects assumed parameter uncertainty ONLY.
It does NOT represent measurement error or road-test validation.  Accuracy
against reality is quantified separately in validation_results.json.

The ML layer is a fast emulator and uncertainty estimator of the physics
model.  It is trained on simulated data.

References:
  [FAR16] Fiori, Ahn & Rakha 2016, Appl. Energy 168
  [DF21]  Dollinger & Fischerauer 2021, Energies 14(18) 5804
  [G92]   Gillespie, "Fundamentals of Vehicle Dynamics"
  [YM15]  Yuksel & Michalek 2015 (temperature effect on EV range)
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from app.physics_config import PhysicsConfig
from app.seed import load_ev_specs  # single source of truth: ev_models_seed.csv
from app.simulator import EVSpecs, SegmentData, simulate_energy, simulate_energy_simple

logger = logging.getLogger(__name__)

OUTPUT_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "training_data.csv"

# ── Generation constants ──────────────────────────────────────────────────────
N_TRIPS_PER_EV = 300     # trip scenarios per EV
N_MC_SAMPLES   = 40      # physics evaluations per trip (for p10/p50/p90)
RANDOM_SEED    = 42

# ── Terrain classes (assumed; documented in ASSUMPTIONS.md) ──────────────────
# mean absolute gradient m/km: U(lo, hi)
TERRAIN_CLASSES = {
    "flat":    (0.0,  6.0),
    "rolling": (6.0, 18.0),
    "hilly":   (18.0, 45.0),
}
TERRAIN_PROBS = [0.45, 0.35, 0.20]   # assumed Indian route distribution

# ── Road class speed ranges km/h (assumed) ────────────────────────────────────
ROAD_CLASS_SPEED = {
    "urban":   (15,  50),
    "mixed":   (45,  85),
    "highway": (75, 120),
}
ROAD_CLASS_PROBS = [0.30, 0.40, 0.30]   # assumed

# ── Season temperature ranges °C (India) ─────────────────────────────────────
SEASON_TEMP_RANGE = {
    "winter":  ( 8, 22),
    "spring":  (20, 38),
    "monsoon": (22, 32),
    "autumn":  (18, 30),
}
SEASON_PROBS = [0.20, 0.30, 0.30, 0.20]

# ── Calibrated parameter centres and bootstrap uncertainties -----------------
# Loaded from data/calibrated_params.json (single source of truth).
# Falls back to conservative defaults if the file is absent (pre-calibration).
_CALIB_DEFAULTS = {
    "p_aux_kw": 1.0, "eta_regen": 0.30,
    "bootstrap_p_aux_std": 0.15, "bootstrap_eta_regen_std": 0.05,
}

def _load_calib_for_datagen() -> dict:
    """Load calibrated params from JSON; use defaults if file missing."""
    try:
        from app.validation import load_calibrated_params  # noqa: PLC0415
        return load_calibrated_params()
    except (FileNotFoundError, ImportError):
        logger.warning(
            "calibrated_params.json not found; data_gen using conservative defaults. "
            "Run validation before generating training data."
        )
        return _CALIB_DEFAULTS

_CALIB = _load_calib_for_datagen()

CALIB_P_AUX_KW  = _CALIB["p_aux_kw"]
CALIB_ETA_REGEN = _CALIB["eta_regen"]
# Bootstrap-derived sampling spreads (not hard-coded)
CALIB_P_AUX_STD  = _CALIB.get("bootstrap_p_aux_std", _CALIB_DEFAULTS["bootstrap_p_aux_std"])
CALIB_ETA_STD    = _CALIB.get("bootstrap_eta_regen_std", _CALIB_DEFAULTS["bootstrap_eta_regen_std"])

# Usable battery fraction: U(0.90, 0.97) — assumed
USABLE_FRAC_LO = 0.90
USABLE_FRAC_HI = 0.97


def _sample_config(rng: np.random.Generator) -> PhysicsConfig:
    """
    Sample a PhysicsConfig from the uncertain-parameter distributions.
    Centres are the calibrated values from data/calibrated_params.json.
    Spreads for p_aux_kw and eta_regen are the bootstrap-derived standard
    deviations (not hard-coded); other parameters use literature values.
    The resulting spread is the sole source of the p10-p90 band.
    """
    crr       = float(np.clip(rng.normal(0.011, 0.002),          0.005, 0.025))
    eta_drive = float(np.clip(rng.normal(0.92,  0.02),           0.80,  0.99))
    eta_regen = float(np.clip(rng.normal(CALIB_ETA_REGEN, CALIB_ETA_STD), 0.05, 0.95))
    p_aux_kw  = float(np.clip(rng.normal(CALIB_P_AUX_KW,  CALIB_P_AUX_STD), 0.05, 3.0))
    v_wind    = float(rng.normal(0.0, 2.0))
    hvac_s    = float(np.clip(rng.uniform(0.70, 1.30), 0.50, 1.80))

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


def _sample_trip(rng: np.random.Generator) -> dict:
    """
    Sample one realistic multi-segment trip matching OSRM-derived route features:
      - Variable road-class speeds across 3-6 legs (urban <50, mixed 50-90, highway >=90 km/h)
      - Distance-weighted urban_fraction, mixed_fraction, highway_fraction, speed_std_kmh
      - Bidirectional terrain gradients (both net climb and net descent trips)
      - Known weather headwind component (m/s) along route bearing
    """
    distance_km = float(np.exp(rng.uniform(np.log(5), np.log(500))))
    terrain = str(rng.choice(list(TERRAIN_CLASSES), p=TERRAIN_PROBS))
    grad_lo, grad_hi = TERRAIN_CLASSES[terrain]

    # Route archetype determines leg-by-leg road-class speed mixture (Phase 6.3 + 6.5)
    archetype = str(rng.choice(
        ["urban_commute", "suburban_arterial", "intercity_highway", "mixed_corridor"],
        p=[0.25, 0.25, 0.30, 0.20],
    ))
    n_legs = int(rng.integers(3, 7))
    raw_weights = rng.dirichlet(np.ones(n_legs))
    leg_dists_km = [float(distance_km * w) for w in raw_weights]

    archetype_probs = {
        "urban_commute":     [0.75, 0.25, 0.00],
        "suburban_arterial": [0.35, 0.50, 0.15],
        "intercity_highway": [0.15, 0.35, 0.50],
        "mixed_corridor":    [0.30, 0.40, 0.30],
    }[archetype]

    leg_speeds: list[float] = []
    segments: list[SegmentData] = []
    total_gain_m = 0.0
    total_loss_m = 0.0
    total_time_h = 0.0

    urban_km = 0.0
    mixed_km = 0.0
    highway_km = 0.0

    for d_leg_km in leg_dists_km:
        rc = str(rng.choice(["urban", "mixed", "highway"], p=archetype_probs))
        spd_lo, spd_hi = {
            "urban":   (18.0, 48.0),
            "mixed":   (50.0, 88.0),
            "highway": (90.0, 118.0),
        }[rc]
        spd = float(rng.uniform(spd_lo, spd_hi))
        leg_speeds.append(spd)
        total_time_h += d_leg_km / max(spd, 5.0)
        if spd < 50.0:
            urban_km += d_leg_km
        elif spd < 90.0:
            mixed_km += d_leg_km
        else:
            highway_km += d_leg_km

        # Split each leg into an uphill and downhill micro-segment for realistic grades
        g_mpkm = float(rng.uniform(grad_lo, grad_hi))
        climb_frac = float(rng.uniform(0.30, 0.70))
        d_up_m = max(d_leg_km * 1000.0 * climb_frac, 10.0)
        d_dn_m = max(d_leg_km * 1000.0 * (1.0 - climb_frac), 10.0)
        gain_leg = g_mpkm * d_leg_km * 0.5 * float(rng.uniform(0.6, 1.4))
        loss_leg = g_mpkm * d_leg_km * 0.5 * float(rng.uniform(0.6, 1.4))
        total_gain_m += gain_leg
        total_loss_m += loss_leg
        segments.append(SegmentData(gradient=gain_leg / d_up_m, length_m=d_up_m, speed_kmh=spd))
        segments.append(SegmentData(gradient=-loss_leg / d_dn_m, length_m=d_dn_m, speed_kmh=spd))

    avg_speed_kmh = distance_km / max(total_time_h, 1e-6)
    mean_v = sum(s * d for s, d in zip(leg_speeds, leg_dists_km)) / max(distance_km, 1e-6)
    var_v = sum(d * ((s - mean_v) ** 2) for s, d in zip(leg_speeds, leg_dists_km)) / max(distance_km, 1e-6)
    speed_std_kmh = float(np.sqrt(max(var_v, 0.0)))

    urban_fraction = urban_km / max(distance_km, 1e-6)
    mixed_fraction = mixed_km / max(distance_km, 1e-6)
    highway_fraction = highway_km / max(distance_km, 1e-6)
    mean_abs_gradient_mpkm = ((total_gain_m + total_loss_m) / 2.0) / max(distance_km, 1e-6)

    # Ambient weather: temperature + known headwind component along route (m/s)
    season = str(rng.choice(list(SEASON_TEMP_RANGE), p=SEASON_PROBS))
    t_lo, t_hi = SEASON_TEMP_RANGE[season]
    temperature_c = float(np.clip(rng.uniform(t_lo, t_hi) + rng.normal(0, 2), -5, 48))
    headwind_mps = float(np.clip(rng.normal(0.0, 3.0), -12.0, 12.0))

    # Passengers 1–5
    num_passengers = int(rng.integers(1, 6))

    # AC: forced on >30 °C, forced off <10 °C, else random
    if temperature_c > 30.0:
        ac_on = 1
    elif temperature_c < 10.0:
        ac_on = 0
    else:
        ac_on = int(rng.random() > 0.35)

    # Driving style
    driving_style = str(rng.choice(
        ["aggressive", "normal", "calm"], p=[0.20, 0.55, 0.25]
    ))

    return {
        "distance_km":            round(distance_km, 3),
        "terrain":                terrain,
        "mean_gradient_mpkm":     round(mean_abs_gradient_mpkm, 3),
        "elevation_gain_per_km":  round(total_gain_m / max(distance_km, 1e-6), 4),
        "elevation_loss_per_km":  round(total_loss_m / max(distance_km, 1e-6), 4),
        "elevation_gain_m":       round(total_gain_m, 2),
        "elevation_loss_m":       round(total_loss_m, 2),
        "avg_speed_kmh":          round(avg_speed_kmh, 2),
        "urban_fraction":         round(urban_fraction, 4),
        "mixed_fraction":         round(mixed_fraction, 4),
        "highway_fraction":       round(highway_fraction, 4),
        "speed_std_kmh":          round(speed_std_kmh, 2),
        "road_class":             archetype,
        "temperature_c":          round(temperature_c, 2),
        "headwind_mps":           round(headwind_mps, 2),
        "season":                 season,
        "num_passengers":         num_passengers,
        "ac_on":                  ac_on,
        "driving_style":          driving_style,
        "driving_style_code":     {"calm": 0, "normal": 1, "aggressive": 2}[driving_style],
        "segments":               segments,
    }


def generate(
    n_trips: int = N_TRIPS_PER_EV,
    n_mc: int = N_MC_SAMPLES,
    seed: int = RANDOM_SEED,
    output_path: Path | None = None,
) -> pd.DataFrame:
    """
    Generate the Monte Carlo training dataset.

    For each (EV, trip) pair runs n_mc physics simulations with sampled
    uncertain parameters.  Records p10/p50/p90 Wh/km as targets.
    """
    rng = np.random.default_rng(seed)
    rows: list[dict] = []

    ev_specs = load_ev_specs()
    ev_names = list(ev_specs.keys())
    logger.info(
        "Generating %d EVs × %d trips × %d MC samples = %d physics calls …",
        len(ev_names), n_trips, n_mc, len(ev_names) * n_trips * n_mc,
    )

    for ev_name, spec in ev_specs.items():
        nominal_cfg = PhysicsConfig(
            p_aux_kw=CALIB_P_AUX_KW,
            eta_regen=CALIB_ETA_REGEN,
        )
        nominal_ev = EVSpecs(
            battery_capacity_kwh=spec["battery_capacity_kwh"],
            usable_battery_kwh=spec["usable_battery_kwh"],
            kerb_weight_kg=spec["kerb_weight_kg"],
            drag_coefficient=spec["drag_coefficient"],
            frontal_area_m2=spec["frontal_area_m2"],
            motor_power_kw=spec["motor_power_kw"],
        )
        for _ in range(n_trips):
            trip = _sample_trip(rng)

            # Nominal physics estimate e_0 (for Phase 4/6 ratio target r = e_MC / e_0)
            nom_cfg_with_wind = PhysicsConfig(
                p_aux_kw=CALIB_P_AUX_KW,
                eta_regen=CALIB_ETA_REGEN,
                v_wind_mps=trip["headwind_mps"],
            )
            e0_res = simulate_energy(
                ev=nominal_ev,
                segments=trip["segments"],
                avg_speed_kmh=trip["avg_speed_kmh"],
                temperature_c=trip["temperature_c"],
                driving_style=trip["driving_style"],      # type: ignore[arg-type]
                num_passengers=trip["num_passengers"],
                ac_on=bool(trip["ac_on"]),
                config=nom_cfg_with_wind,
            )
            e0 = max(float(e0_res.total_wh_per_km), 1.0)

            # --- Monte Carlo over uncertain physics parameters ---
            wh_samples: list[float] = []
            for _ in range(n_mc):
                cfg = _sample_config(rng)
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
                usable_frac = float(rng.uniform(USABLE_FRAC_LO, USABLE_FRAC_HI))
                ev = EVSpecs(
                    battery_capacity_kwh=spec["battery_capacity_kwh"],
                    usable_battery_kwh=spec["battery_capacity_kwh"] * usable_frac,
                    kerb_weight_kg=spec["kerb_weight_kg"],
                    drag_coefficient=spec["drag_coefficient"],
                    frontal_area_m2=spec["frontal_area_m2"],
                    motor_power_kw=spec["motor_power_kw"],
                )
                res = simulate_energy(
                    ev=ev,
                    segments=trip["segments"],
                    avg_speed_kmh=trip["avg_speed_kmh"],
                    temperature_c=trip["temperature_c"],
                    driving_style=trip["driving_style"],      # type: ignore[arg-type]
                    num_passengers=trip["num_passengers"],
                    ac_on=bool(trip["ac_on"]),
                    config=cfg,
                )
                wh_samples.append(res.total_wh_per_km)

            arr = np.array(wh_samples)
            p10, p50, p90 = np.percentile(arr, [10, 50, 90])
            mc_sample = float(arr[0])

            rows.append({
                # EV physics features (no claimed_range_km)
                "ev_name":               ev_name,
                "battery_capacity_kwh":  spec["battery_capacity_kwh"],
                "usable_battery_kwh":    spec["usable_battery_kwh"],
                "kerb_weight_kg":        spec["kerb_weight_kg"],
                "drag_coefficient":      spec["drag_coefficient"],
                "frontal_area_m2":       spec["frontal_area_m2"],
                "motor_power_kw":        spec["motor_power_kw"],
                # Trip features
                "distance_km":           trip["distance_km"],
                "mean_gradient_mpkm":    trip["mean_gradient_mpkm"],
                "elevation_gain_per_km": trip["elevation_gain_per_km"],
                "elevation_loss_per_km": trip["elevation_loss_per_km"],
                "avg_speed_kmh":         trip["avg_speed_kmh"],
                "highway_fraction":      trip["highway_fraction"],
                "urban_fraction":        trip["urban_fraction"],
                "mixed_fraction":        trip["mixed_fraction"],
                "speed_std_kmh":         trip["speed_std_kmh"],
                "temperature_c":         trip["temperature_c"],
                "headwind_mps":          trip["headwind_mps"],
                "num_passengers":        trip["num_passengers"],
                "ac_on":                 trip["ac_on"],
                "driving_style_code":    trip["driving_style_code"],
                # Nominal physics estimate (feature & denominator for ratio mode)
                "e0_wh_per_km":          round(e0, 4),
                # Energy targets
                "p10_wh_per_km":         round(float(p10), 4),
                "p50_wh_per_km":         round(float(p50), 4),
                "p90_wh_per_km":         round(float(p90), 4),
                "mc_sample_wh_per_km":   round(mc_sample, 4),
                # Ratio targets r = e_MC / e_0
                "p10_ratio":             round(float(p10) / e0, 6),
                "p50_ratio":             round(float(p50) / e0, 6),
                "p90_ratio":             round(float(p90) / e0, 6),
                "mc_sample_ratio":       round(mc_sample / e0, 6),
            })

    df = pd.DataFrame(rows)
    out = output_path or OUTPUT_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    logger.info("Wrote %d rows to %s", len(df), out)
    return df


# Alias used by main.py startup helper
save_training_csv = generate
