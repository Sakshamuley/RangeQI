# RangeIQ — Model & Physics Changelog

This log tracks every change or experiment affecting the physics model, calibration, features, or ML layer alongside before/after metrics (Autocar India road tests, `n = 16`, fixed scenario: 50% city 35 km/h + 50% highway 80 km/h, flat, 28 °C, 2 occupants, AC on).

---

## Pre-Phase 6 Baseline (from `docs/BASELINE.md`)

- **Calibrated parameters (`backend/data/calibrated_params.json`)**: `p_aux_kw = 0.1000 kW` (`fitted_on_bound = true`, bootstrap std = `0.3771 kW`), `eta_regen = 0.1277` (bootstrap std = `0.0869`), calibration RMSE = `10.5441 Wh/km`.
- **Autocar road tests (`n = 16`)**:
  - Full calibrated physics (`n = 16`): MAE = **12.246 Wh/km**, MAPE = **9.129%**, Spearman ρ = **0.7412**.
  - Leave-one-out out-of-sample (`n = 16`): MAE = **13.7884 Wh/km**, MAPE = **10.3551%**, Spearman ρ = **0.7412**.
  - Direct Monte Carlo band (`n = 1,000`, seed=42): MAE = **11.852 Wh/km**, MAPE = **8.988%**, ρ = **0.7529**, `[p10, p90]` coverage = **14/16 (87.50%)**, mean width = **43.436 Wh/km**.
  - ML `ratio` emulator (`n = 16`): MAE = **11.927 Wh/km**, MAPE = **9.051%**, ρ = **0.7647**, coverage = **87.50%**, mean width = **53.123 Wh/km** (simulated OOF MAE = `2.8159 Wh/km`, R² = `0.9944`).

---

## Phase 6.1 — Physics Sensitivity Analysis (`backend/scripts/sensitivity_analysis.py`)

Report written to `docs/SENSITIVITY_ANALYSIS.md` (seeded, `n_mc = 1,000`, seed=42).
Top OAT swings across the 16 EVs under documented parameter spreads:
1. `stops_per_km_mixed` (`+-0.25 stops/km`, because 80 km/h highway leg falls in the `50–90 km/h` mixed bracket): **26.36 Wh/km** (`8.91%`)
2. `crr` (`N(0.011, 0.002)`): **21.14 Wh/km** (`7.15%`, **35.48%** MC variance share)
3. `v_wind_mps` (`N(0.0, 2.0)`): **17.85 Wh/km** (`6.54%`, **30.15%** MC variance share)
4. `eta_regen` (`+-0.0869`): **17.37 Wh/km** (`6.20%`, **20.79%** MC variance share)
5. `p_aux_kw` (`+-0.3771 kW`): **9.80 Wh/km** (`5.39%`, **10.33%** MC variance share)

---

## Phase 6.2 — Calibration Issue Investigation (`backend/scripts/calibration_investigation.py`)

**Why `eta_regen ≈ 0.13` and `p_aux_kw = 0.10` occur**:
1. At prior nominals (`p_aux=0.25 kW`, `eta_regen=0.65`), average bias across the 16 road tests is **-50.51 Wh/km**.
2. Additionally, `simulator.py` subtracts stop-and-go regen credit twice: `J_regen -= total_ke_J * eta_regen` **and** `J_inertia = total_ke_J * (1 - eta_regen) / eta_drive`, yielding net stop energy `total_ke_J * (1/eta_drive - eta_regen * (1 + 1/eta_drive))` which goes negative at `eta_regen = 0.65`.
3. Residuals show `MG Comet EV` (`1,045 kg`, assumed `Cd=0.35`, `A=2.05`) is already over-predicted (`+20.7 Wh/km`) when heavier EVs (`Harrier 2,150 kg`, `VF7 1,930 kg`) match reality. Because `p_aux` shifts every EV by a mass-independent constant while `eta_regen` scales with vehicle mass, the optimiser drives `p_aux` to its `0.10 kW` floor and lowers `eta_regen` to steepen mass dependence.

### Single-Factor Experiments (Reproducible via `python backend/scripts/calibration_investigation.py`)

| Variant | Prior Bias (Wh/km) | `p_aux` (kW) | `eta_regen` | Calib RMSE | All-16 MAE / MAPE / ρ | LOO MAE / MAPE / ρ | Outcome |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` (current) | -50.51 | 0.1000 (bound) | 0.1276 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.788 / 10.355% / 0.7412 | Kept baseline |
| `fix_stop_regen` (remove double-counted stop regen) | **-14.77** | 0.1000 (bound) | **0.2663** | 10.544 | 12.244 / 9.129% / 0.7412 | 13.915 / 10.380% / 0.7412 | Improves physical realism & prior bias; slight discrete LOO grid tick (`+0.13` MAE) — **deferred pending user approval** |
| `load_dep_eta` (part-load motor efficiency drop) | -33.88 | 0.1000 (bound) | 0.2956 | **9.587** | 12.866 / 9.647% / 0.7500 | 13.737 / 10.367% / 0.7324 | **Rejected**: overfits calib set, worsens 16-case MAE/MAPE and LOO ρ |
| `speed_profile` (aero `1 + 3*CV^2` turbulence factor) | -46.39 | 0.1000 (bound) | 0.1669 | 10.993 | 12.148 / 9.073% / 0.7412 | 14.837 / 11.019% / 0.6853 | **Rejected**: worsens LOO MAE/MAPE and Spearman ρ |
| `crr_0135` (`Crr = 0.0135` Indian road assumption) | -37.29 | 0.1000 (bound) | 0.2528 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.570 / 10.076% / 0.7353 | **Not forced**: equivalent in-sample fit; slightly lower LOO ρ; `Crr` unmeasured |
| `crr_0150` (`Crr = 0.0150`) | -29.36 | 0.1000 (bound) | 0.3279 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.780 / 10.352% / 0.7412 | **Not forced**: unmeasured parameter assumption |

No calibrated parameters were altered by hand; `p_aux` remains structurally on the `0.10 kW` bound across all single-factor models until measured Cd/area or independent road-test datasets resolve the light-vs-heavy mass slope.

---

## Phase 6.3, 6.4 & 6.5 — Per-Segment Road-Class Speeds, Wind Vector Input & ML Alignment

### Feature & Physics Changes
1. **Per-segment speeds (`6.3`)**: `SegmentData` now accepts `speed_kmh`; `osrm_service.py` requests `annotations=speed,distance,duration` and interpolates per-segment speeds onto 500 m waypoints while summarizing `urban_fraction` (< 50 km/h), `mixed_fraction` (50–90 km/h), `highway_fraction` (≥ 90 km/h), and `speed_std_kmh`. `simulate_energy` integrates aerodynamics, auxiliary/HVAC time, and stop-and-go losses per segment.
2. **Weather & optional request wind (`6.4`)**: `weather_service.py` extracts OpenWeatherMap `wind.speed` and `wind.deg`, projects meteorological wind-from onto route bearing (`compute_headwind_mps`), and `RecommendRequest` / `PredictRequest` accept optional `wind_speed_mps` and `wind_direction_deg` overrides.
3. **ML layer (`6.5`)**:
   - Extended `FEATURE_COLS` to **20** features (`+urban_fraction`, `+mixed_fraction`, `+speed_std_kmh`, `+headwind_mps`), plus `e0_wh_per_km` in `ratio` mode.
   - Regenerated `training_data.csv` (`4,800` rows across 16 EVs × 300 multi-segment variable-speed routes with wind) and retrained via `python -m app.cli train` + `python -m app.cli validate`.
   - Enforced `p10 <= p50 <= p90` everywhere and benchmarked `monotonic_cst` in `"energy"` mode (`kerb_weight_kg`, `drag_coefficient`, `frontal_area_m2`, `elevation_gain_per_km`, `headwind_mps` constrained `+1`).

### Before vs After Metrics

#### Physics & Calibration (`Autocar India`, `n = 16`, fixed scenario `headwind = 0`)
Unchanged on flat constant-leg benchmark scenario (`calibrated_params.json`: `p_aux_kw = 0.1000 kW`, `eta_regen = 0.1277`; LOO MAE = `13.788 Wh/km`, MAPE = `10.355%`, ρ = `0.7412`; Monte Carlo 1,000-draw MAE = `11.852 Wh/km`, MAPE = `8.988%`, ρ = `0.7529`, coverage = `14/16 = 87.5%`, mean width = `43.436 Wh/km`).

#### Simulated Cross-Validation (`labelled simulated`)

| Model | Before (16 feats) OOF MAE / RMSE / R² | After (20 feats + multi-seg) OOF MAE / RMSE / R² |
|---|---:|---:|
| `ratio` (`p50`) | 2.816 / 3.620 / 0.9944 | **2.668 / 3.413 / 0.9937** |
| `energy` (`p50`) | 9.41 / 12.22 / 0.9361 | 11.181 / 14.426 / 0.8878 |
| `energy_monotonic` (`p50`) | — | 10.956 / 14.209 / 0.8911 |

*(Direct `energy` error rises on simulated routes because multi-segment mixed speeds + ±12 m/s headwind widen trip energy variance; `ratio` normalized by `e_0` improves OOF MAE and RMSE.)*

#### Road-Test Method Comparison (`Autocar India`, `n = 16`, `labelled road test`)

| Method | Before MAE / MAPE / ρ / Cov (Width) | After MAE / MAPE / ρ / Cov (Width) |
|---|---|---|
| `physics_only` | 12.246 / 9.129% / 0.7412 / — | 12.245 / 9.129% / 0.7412 / — |
| `monte_carlo_band` (**winner**) | 11.852 / 8.988% / 0.7529 / **87.5%** (43.44) | 11.852 / 8.988% / 0.7529 / **87.5%** (43.44) |
| `ml_ratio` (saved emulator) | 11.927 / 9.051% / 0.7647 / 87.5% (53.12) | **12.091 / 9.094% / 0.7412** / **87.5%** (**49.28**) |
| `ml_conformal` (`ratio` base) | 11.927 / 9.051% / 0.7647 / 87.5% (45.70) | 12.091 / 9.094% / 0.7412 / 81.25% (42.58, 1-sided 100%) |
| `ml_energy` | 12.091 / 9.313% / 0.7588 / 87.5% (59.22) | 12.447 / 9.895% / 0.7324 / 93.75% (64.31) |
| `ml_energy_monotonic` | — | 12.298 / 9.710% / 0.7167 / 93.75% (65.79) |

**Honest Trade-off Note (Rule 6)**:
* On `n = 16` road tests, `ml_ratio` tightened band width (`53.12 → 49.28 Wh/km`, test set `54.39 → 50.27 Wh/km`) at identical `87.5%` (14/16) coverage, while its road-test point MAE increased slightly (`11.927 → 12.091 Wh/km`, ρ `0.7647 → 0.7412`) because training shifted to variable multi-segment routes + wind rather than uniform constant speeds. Monotonic constraints helped `energy` (`MAE 12.45 → 12.30`), though `ml_ratio` remains much stronger overall (`R² = 0.9937`).
* **Speed vs Accuracy**: `QuantilePredictor.predict_batch` evaluates 16 EVs in **34.47 ms** vs **1,253.71 ms** for 1,000-draw Monte Carlo (**36.4× faster**). The ML layer adds **runtime speed only**, not road-test accuracy; direct Monte Carlo remains the simplest and most accurate band method.
