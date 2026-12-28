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

---

## Step 3 — Calibration Investigation On Top Of `fix_stop_regen` (`backend/scripts/calibration_investigation.py`)

Note: `simulator.py` still contains the double-counted stop-and-go regen term pending approval (`J_regen -= seg_ke_J * eta_regen` and `J_inertia += seg_ke_J * (1 - eta_regen) / eta_drive`). Step 3 evaluates every single-factor fix **on top of** `fix_stop_regen` (`J_inertia = seg_ke_J / eta_drive`, `J_regen = -seg_ke_J * eta_regen`), with MC `[p10, p90]` band coverage (`n_mc = 1,000`, `seed = 42`) using `calibrated_params.json` bootstrap stds (`p_aux_std = 0.3771 kW`, `eta_regen_std = 0.0869`).

| Variant | Prior Bias (Wh/km) | `p_aux` (kW) | `eta_regen` | Calib RMSE | All-16 MAE / MAPE / ρ | LOO MAE / MAPE / ρ | MC Cov (Width) | Decision |
|---|---:|---:|---:|---:|---|---|---|
| `baseline` (current, double-counted) | -50.51 | 0.1000 (bound) | 0.1276 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.788 / 10.355% / 0.7412 | 14/16, 87.5% (52.05) | Reference |
| `fix_stop_regen` | **-14.77** | 0.1000 (bound) | **0.2663** | 10.544 | 12.244 / 9.129% / 0.7412 | 13.915 / 10.380% / 0.7412 | 13/16, 81.3% (49.68) | Corrects double-counting bug; pending approval to apply + run `cli all` |
| `rf_load_dep_eta` (strong) | +6.96 | 0.1000 (bound) | 0.6589 | **9.570** | 12.993 / 9.742% / 0.7265 | 14.119 / 10.402% / 0.7118 | 13/16, 81.3% (45.50) | **Rejected**: overfits 5-case calib; worsens all-16 & LOO |
| `rf_load_dep_eta_mild` | -0.46 | 0.1000 (bound) | 0.5304 | 9.701 | 12.550 / 9.391% / 0.7412 | 14.200 / 10.525% / 0.7059 | 13/16, 81.3% (47.21) | **Rejected**: worsens all-16 MAE/MAPE and LOO MAE/MAPE/ρ |
| `rf_speed_profile` (CV 0.30/0.15) | -10.66 | 0.1000 (bound) | 0.3483 | 10.993 | 12.148 / 9.073% / 0.7412 | 14.108 / 10.456% / 0.7412 | 13/16, 81.3% (48.69) | **Rejected**: worsens calib RMSE and LOO MAE/MAPE |
| `rf_speed_profile_strong` (CV 0.45/0.20) | -6.62 | 0.1000 (bound) | 0.4289 | 11.452 | **12.054 / 9.017%** / 0.7412 | **13.278 / 9.928%** / 0.7088 | 13/16, 81.3% (48.12) | **Not forced**: worsens calib RMSE and LOO ρ; high unmeasured CV |
| `rf_crr_0125` (`Crr = 0.0125`) | -6.85 | 0.1000 (bound) | 0.4230 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.578 / 10.148% / 0.7382 | 13/16, 81.3% (46.59) | **Not forced**: collinear with `eta_regen` |
| `rf_crr_0135` (`Crr = 0.0135`) | -1.56 | 0.1000 (bound) | 0.5275 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.936 / 10.389% / 0.7382 | 13/16, 81.3% (45.06) | **Not forced**: collinear with `eta_regen` |
| `rf_crr_0150` (`Crr = 0.0150`) | +6.37 | 0.1000 (bound) | 0.6843 | 10.544 | 12.244 / 9.129% / 0.7412 | 14.060 / 10.440% / 0.7412 | 13/16, 81.3% (42.99) | **Not forced**: collinear with `eta_regen` |
| `rf_crr_0165` (`Crr = 0.0165`) | +14.29 | 0.1000 (bound) | 0.8411 | 10.544 | 12.244 / 9.129% / 0.7412 | 13.699 / 10.105% / 0.7412 | 13/16, 81.3% (41.39) | **Not forced**: collinear with `eta_regen` |

**Why `p_aux_kw` stays on the `0.10 kW` lower bound in every variant**:
- Under `fix_stop_regen`, the lightest calibration car (`MG Comet EV`, 1,045 kg, assumed `Cd=0.35`, `A=2.05`) is **over-predicted by `+20.74 Wh/km`** (89.5 measured vs 110.2 predicted), while heavier EVs (`Tata Harrier EV AWD` 2,150 kg `-6.88`, `VinFast VF7 AWD` 1,930 kg `-15.38`, `Mahindra BE 6` 1,900 kg `-12.99`) are **under-predicted**.
- `p_aux_kw` shifts every EV equally (independent of mass), so raising it worsens the Comet over-prediction. The optimiser therefore pins `p_aux_kw` at `0.10 kW` and uses `eta_regen` to tilt the mass slope.
- Shifting `Crr` is **exact linear collinearity** with `eta_regen` on the fixed-speed benchmark because both rolling resistance and stop-and-go kinetic energy scale linearly with vehicle mass (`m`): all-16 MAE/MAPE/ρ are bit-for-bit identical across `Crr = 0.011–0.0165`.
- Biggest individual test-set residual outliers are `MG Windsor EV` (`+33.33 Wh/km`, assumed `Cd=0.34, A=2.55`) and `Hyundai Creta Electric LR` (`+19.58 Wh/km`, published `Cd=0.28`, assumed `A=2.40`).

No bounds were widened, and no files in `backend/data/*.json` were modified during the experiment phase.

### Applied: `fix_stop_regen` in `backend/app/core/simulator.py` + `python -m app.cli all`

Applied true energy conservation for stop-and-go events (`J_regen -= seg_ke_J * cfg.eta_regen`, `J_inertia += seg_ke_J / cfg.eta_drive`) and regenerated all artifacts via `python -m app.cli all` (model version `ratio-20261224T125221Z-1a56b3fc`, `calibrated_params_hash = e90afecc`).

| Metric | Before (double-counted) | After (`fix_stop_regen`) |
|---|---:|---:|
| `p_aux_kw` (bootstrap std) | 0.1000 kW (0.3771) | 0.1000 kW (0.2844) |
| `eta_regen` (bootstrap std) | 0.1277 (0.0869) | **0.2661** (0.1342) |
| Calibration RMSE (`n=5`) | 10.5441 Wh/km | 10.5441 Wh/km |
| All-16 physics MAE / MAPE / ρ | 12.246 / 9.129% / 0.7412 | **12.244** / 9.129% / 0.7412 |
| LOO out-of-sample MAE / MAPE / ρ (`n=16`) | 13.788 / 10.355% / 0.7412 | 13.915 / 10.380% / 0.7412 |
| MC band coverage, all-16 (mean width) | 14/16, 87.50% (43.44 Wh/km) | 13/16, 81.25% (**41.54 Wh/km**) |
| MC band coverage, 5-case test `n=11` (width) | 9/11, 81.82% (44.7 Wh/km) | 9/11, 81.82% (**42.73 Wh/km**) |
| MC band coverage, LOO `n=16` (width) | 14/16, 87.50% (45.3 Wh/km) | 13/16, 81.25% (**42.37 Wh/km**) |
| Road-test `monte_carlo_band` MAE / MAPE / ρ | 11.852 / 8.988% / 0.7529 | **11.822 / 8.951%** / 0.7529 |
| Road-test `ml_ratio` MAE / MAPE / ρ / Cov (width) | 12.091 / 9.094% / 0.7412 / 87.5% (49.28) | **12.088 / 9.087%** / 0.7412 / 87.5% (**45.90**) |
| Simulated OOF `ml_ratio` `p50` MAE / RMSE / R² | 2.668 / 3.413 / 0.9937 | **2.627 / 3.355 / 0.9938** |
| Simulated held-out post-conformal cov (width) | 79.9% | **80.56%** (44.56 Wh/km) |

*Note on `cli all` ordering*: `validate` ran before `generate-data && train`, so the `ml_*_cases` entries inside `validation_results.json` logged `0/0` (stale hash warning during `validate`). The fresh `ml_ratio` road-test coverage reported by `train` in `benchmark_results.json` is **14/16 (87.50%, width 45.90 Wh/km)**.

---

## Step 4 — Uncertainty Skill & Double-Quantiling Fix (`backend/app/core/ml/train.py`, `backend/scripts/uncertainty_skill_check.py`)

**Root cause of negative skill vs constant band**:
- `training_data.csv` stores `p10_ratio`, `p50_ratio`, and `p90_ratio` computed from 40 Monte Carlo physics draws per trip (already trip-dependent: ratio width correlates with `e0_wh_per_km` `r=-0.476`, `elevation_gain_per_km` `r=-0.434`, `mean_gradient_mpkm` `r=-0.409`, `urban_fraction` `r=+0.280`, `avg_speed_kmh` `r=-0.278`, `headwind_mps` `r=-0.109`).
- Previously, `train.py` fitted `HistGradientBoostingRegressor(loss="quantile", quantile=0.10/0.90)` on those pre-computed `p10`/`p90` targets (**double-quantiling** the tails to roughly `p1`–`p2` and `p98`–`p99`), inflating width ~22% (`51.83` vs true MC `42.38 Wh/km`) and forcing a negative conformal correction (`q_symmetric_widen = -0.02171`).

**Fix**: Changed `_make_model` default loss from `"quantile"` to `"squared_error"` (keeping `loss="quantile"` available as an explicit argument) and logged `pre_conformal_winkler_20`, `const_ratio_winkler_20`, `winkler_skill_vs_const_ratio_pct`, and `width_r2_vs_true_mc` in `benchmark_results.json`. Retrained via `python -m app.cli train` (model version `ratio-20261224T134223Z-1a56b3fc`).

### Skill Comparison vs Constant Baseline (Held-out Simulated EVs, `n = 900`)

| Method | Cov | Mean Width (Wh/km) | Avg Pinball (↓) | Winkler α=0.2 (↓) | Skill vs Const Ratio | Width R² vs True MC |
|---|---:|---:|---:|---:|---:|---:|
| `Const Wh/km (e0 + q10/q90)` | 77.4% | 42.17 | 3.1706 | 63.413 | -0.69% | -0.001 |
| `Const ratio (e0 * (1 + q10/q90))` | 80.1% | 46.15 | 3.1488 | 62.976 | 0.00% | -0.013 |
| Before: double-quantiled `ml_ratio` | 86.4% | 51.83 | 3.1760 | 63.521 | **-0.87%** | **-0.550** |
| After: `squared_error` on `p10/p50/p90_ratio` | **78.3%** | **42.32** | **3.1100** | **62.200** | **+1.23%** | **+0.486** |
| Alt tested: `quantile` on `mc_sample_ratio` | 69.2% | 37.05 | 3.2186 | 64.372 | -2.22% | -0.088 |

### Before vs After Metrics (`ml_ratio`, version `ratio-20261224T134223Z-1a56b3fc`)

| Metric | Before (double-quantiled) | After (`squared_error`) |
|---|---:|---:|
| `p10` / `p90` CV MAE (Wh/km, `simulated`) | 5.095 / 5.540 | **3.450 / 3.806** |
| `p50` OOF MAE / RMSE / R² (`simulated`) | 2.627 / 3.355 / 0.9938 | 2.697 / 3.440 / 0.9935 |
| Conformal `q_symmetric_widen` | -0.02171 (shrink) | **+0.00727** (small widen) |
| Held-out post-conformal cov (width) | 80.56% (44.56 Wh/km) | **80.44%** (44.75 Wh/km) |
| Held-out 1-sided conservative cov | 90.89% | **90.33%** |
| Road-test `ml_ratio` MAE / MAPE / ρ (`n=16`) | 12.088 / 9.087% / 0.7412 | **12.045 / 9.076%** / 0.7412 |
| Road-test `ml_ratio` cov (mean width) | 14/16, 87.5% (45.90 Wh/km) | **13/16, 81.25%** (**36.67 Wh/km**) |
| Road-test `ml_conformal` cov (mean width) | 13/16, 81.25% (39.53 Wh/km) | **13/16, 81.25%** (**38.81 Wh/km**) |
| Road-test `monte_carlo_band` (unchanged) | 11.822 / 8.951% / 81.25% (41.54) | 11.822 / 8.951% / 81.25% (41.54) |

*(Note: `p10`/`p90` pinball loss reported in `quantile_models` measures against the already-computed `p10_ratio`/`p90_ratio` targets; true out-of-sample probabilistic skill is measured by `pre_conformal_winkler_20` and `winkler_skill_vs_const_ratio_pct` against `mc_sample_wh_per_km` above.)*

---

## Usable-Battery Basis Alignment & Gaadify Fix (`backend/app/core/validation/{data,metrics,reporting}.py`)

**Issue**: `validation_cases.csv` stored `measured_wh_per_km` as `1000 / km_per_kwh` (total-battery basis), while `simulator.range_km()` uses `usable_battery_kwh` (`0.95 × total`, assumed). In addition, `metrics.py` hard-coded `24_000.0 / 185.0` and the Gaadify URL instead of reading from `validation_cases.csv` (which also had a `135.1` typo on the Gaadify row).

> **Honesty note (basis change, NOT an accuracy improvement):** Switching both the validation target and claimed baseline from total-battery Wh/km to usable-battery Wh/km (`0.95 × total`, assumed for all EVs) mechanically scales Wh/km values and absolute errors (`MAE`, `RMSE`) down by ~5%. Scale-invariant `MAPE` barely changed (`9.129% → 9.083%` on `n = 16`) and Spearman `ρ` was unchanged (`0.7412`). Do **not** read the lower MAE/RMSE below as a model accuracy improvement — it is purely a unit/basis alignment so calibration and validation match `simulator.range_km()`.

**Fix**:
- Converted `_load_validation_cases()` and added `_load_gaadify_case()` in `backend/app/core/validation/data.py` to compute `measured_wh_per_km` on the **usable-battery basis** (`(usable_battery_kwh / battery_kwh) * (1000 / km_per_kwh)` for Autocar rows, `usable_battery_kwh * 1000 / tested_km` for Gaadify).
- Updated `_per_case_result()` and `_bootstrap_ci_metrics()` in `metrics.py` so `claimed_wh_per_km` uses `usable_battery_kwh * 1000 / claimed_km`.
- Replaced hard-coded `24_000.0 / 185.0` and URL in `_gaadify_cross_check()` with `_load_gaadify_case()`.
- Recalibrated and retrained on the usable-battery basis (model version `ratio-20261225T134526Z-1a56b3fc`). *(No tuning on test cases; no invented data.)*

### Before vs After Metrics

| Metric | Before (total-battery basis) | After (usable-battery basis) |
|---|---:|---:|
| `p_aux_kw` (bootstrap std) | 0.1000 kW (0.2844) | 0.1000 kW (**0.2466**) |
| `eta_regen` (bootstrap std) | 0.2661 (0.1342) | **0.4125** (**0.1254**) |
| Calibration RMSE (`n=5`) | 10.5441 Wh/km | **10.2574 Wh/km** |
| Calibration set MAE / MAPE (`n=5`) | 8.350 / 7.508% | **8.136** / 7.680% |
| Test set MAE / MAPE (`n=11`) | 14.014 / 9.866% | **13.118 / 9.720%** |
| All-16 physics MAE / MAPE / ρ | 12.244 / 9.129% / 0.7412 | **11.561 / 9.083%** / 0.7412 |
| Claimed baseline MAE / MAPE (`n=16`) | 37.955 / 25.141% | 36.047 / 25.137% |
| **LOO out-of-sample MAE / MAPE / ρ (`n=16`)** | 13.915 / 10.380% / 0.7412 | **12.978 / 10.179%** / 0.7412 |
| Gaadify cross-check (measured vs pred) | 129.73 vs 128.83 (-0.69%) | **123.24 vs 122.69 (-0.45%)** |
| MC band coverage, all-16 (width) | 13/16, 81.25% (41.54 Wh/km) | 13/16, 81.25% (**41.08 Wh/km**) |
| MC band coverage, LOO `n=16` (width) | 13/16, 81.25% (42.37 Wh/km) | **14/16, 87.50%** (**41.59 Wh/km**) |
| Road-test `monte_carlo_band` MAE / MAPE / ρ | 11.822 / 8.951% / 0.7529 | **11.157 / 8.895%** / 0.7529 |
| Road-test `ml_ratio` MAE / MAPE / Cov (width) | 12.045 / 9.076% / 81.25% (36.67) | **11.320 / 9.027%** / 81.25% (**35.88**) |
| Road-test `ml_conformal` cov (width) | 13/16, 81.25% (38.81) | 13/16, 81.25% (**38.07**) |
| Simulated OOF `ml_ratio` `p50` MAE / RMSE / R² | 2.697 / 3.440 / 0.9935 | **2.694 / 3.434** / 0.9931 |
| Simulated held-out Winkler skill (width R²) | +1.23% (+0.486) | **+0.95%** (**+0.488**) |

*(Note: `backend/data/validation_cases.csv` and `training_data.csv` were locked by Excel PID 20228 during this run, so `data.py` computes the usable-battery basis on load and training rows were generated to a scratch path before calling `train(data_path=..., evaluate_road_tests=True)`. Resolved in Phase 1.4 below.)*

---

## Phase 1 — Validation Honesty & Usable-Battery Fraction Sensitivity (`backend/scripts/usable_fraction_sensitivity.py`)

**Dataset note**: Includes the 17th EV / Autocar validation case (`Tata Punch EV 40 kWh`, `2026-08-31`, `set=test`) alongside the original 16 Autocar cases (`5` calibration, `12` test; `n = 17` total). `validation_cases.csv` now includes `source` (`Autocar India` / `Gaadify`) and `case_type` (`validation` / `cross_check`) columns, usable-basis `measured_wh_per_km` values (fixing Gaadify `135.1 → 123.2`), and explicit usable-basis derivation notes. Loader code no longer matches `"Gaadify"` in `ev_name`, uses one named constant (`DEFAULT_USABLE_BATTERY_FRACTION = 0.95`), raises clearly if an EV is missing from `ev_models_seed.csv`, requires `km_per_kwh` (no redundant fallback branches), and `metrics.py` indexes `usable_battery_kwh` directly.

### Sensitivity to Assumed Usable-Battery Fraction (`n = 17` Autocar validation cases, `5` calibration)

Reproducible via `cd backend && python scripts/usable_fraction_sensitivity.py` (does not modify JSON artifacts):

| Usable Fraction | `p_aux_kw` (bound) | `eta_regen` | Calib RMSE (Wh/km) | All-17 MAE (Wh/km) | All-17 MAPE | LOO MAE (Wh/km) | LOO MAPE | LOO Spearman ρ |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `0.90` | `0.1000` (`True`) | `0.5584` | `10.0178` | `10.345` | `8.590%` | `11.834` | `9.778%` | `0.7279` |
| `0.95` | `0.1000` (`True`) | `0.4125` | `10.2676` | `10.954` | `8.608%` | `12.236` | `9.598%` | `0.7279` |
| `1.00` | `0.1000` (`True`) | `0.2663` | `10.5257` | `11.562` | `8.624%` | `13.091` | `9.767%` | `0.7279` |

**Key findings**:
- Lowering the assumed usable fraction from `1.00 → 0.95 → 0.90` reduces `All-17 MAE` by ~5.3% per step (`11.562 → 10.954 → 10.345 Wh/km`) purely from target rescaling; scale-invariant `All-17 MAPE` barely changes (`8.624% → 8.608% → 8.590%`) and `LOO Spearman ρ` is identical (`0.7279`).
- `eta_regen` absorbs nearly the entire assumption (`+0.146` per `-0.05` usable fraction: `0.2663 → 0.4125 → 0.5584`). Until actual usable battery capacities are published for Indian EVs, `eta_regen` should **not** be interpreted as a direct physical measurement of regenerative braking efficiency.
- `p_aux_kw` remains pinned on its `0.1000 kW` lower bound at every usable fraction tested.
- *(Tiny difference between `10.2676` at exact `0.95` above vs `10.2574` in `calibrated_params.json` comes from 2-decimal rounding of `usable_battery_kwh` in `ev_models_seed.csv`, e.g., MG Comet EV `17.3 × 0.95 = 16.435 → 16.44`.)*

---

## Phase 5 — Model Experiments (`backend/scripts/phase5_experiments.py`)

Both experiments below are reproducible via `cd backend && python scripts/phase5_experiments.py` and **leave production physics, calibration, and saved model artifacts unchanged**.

### 5.1 Trip-Dependent Monte Carlo Parameter Noise (`n_train = 3,300`, `n_test = 900` held-out simulated EVs)

Compares the existing homoscedastic (constant) MC parameter spread (`training_data.csv`) against a bounded heteroscedastic multiplier `scale ∈ [0.60, 2.20]` driven by route gradient (`mean_gradient_mpkm`), thermal departure (`|temperature_c - 22|`), and speed (`avg_speed_kmh`). Bootstrap 95% CIs use `2,000` paired resamples (`seed = 42`).

| Noise Model | Grad / Temp / Speed Corr w/ Ratio Width | Const-Ratio Cov (Width) | ML-Ratio Cov (Width) | Width R² vs True MC | Winkler Skill vs Const Ratio [95% CI] | Winkler Skill vs Const Wh/km [95% CI] |
|---|---:|---:|---:|---:|---:|---:|
| Constant MC noise (current `training_data.csv`) | `-0.335 / -0.088 / -0.301` | `81.00%` (`43.07`) | `79.33%` (`40.13`) | `0.5441` | **`+1.58%`** `[+0.22%, +3.01%]` | `+1.91%` `[+0.19%, +3.67%]` |
| Trip-dependent MC noise (`17 × 300 × 40`) | **`+0.357 / +0.386 / +0.229`** | `80.00%` (`43.80`) | `79.11%` (`41.19`) | **`0.7762`** | `+1.31%` `[-0.31%, +2.92%]` | **`+4.77%`** `[+2.29%, +7.18%]` |

**Honest takeaway**:
- Under the current saved model selection, `ml_energy` has **negative** Winkler skill vs the constant-ratio baseline (`-23.14%`, `benchmark_results.json`), whereas `ml_ratio` (L2 on `p10/p50/p90_ratio`) already achieves a small positive skill (`+1.58%`, 95% CI `[+0.22%, +3.01%]`).
- Scaling MC noise with gradient, temperature, and speed makes width–condition correlations physically positive and raises `width R²` (`0.5441 → 0.7762`) and skill vs constant-Wh/km (`+1.91% → +4.77%`), while skill vs constant-ratio (`+1.31%`, 95% CI `[-0.31%, +2.92%]`) slightly overlaps zero.
- **Not applied to production**: these variance multipliers are unvalidated assumptions until multi-condition road-test datasets exist.

### 5.2 Leave-One-EV-Out Residual Correction Experiment (`n = 17` Autocar validation cases, **OFF by default**)

Evaluated on identical LOO folds (grid-search calibrated `(p_aux_kw, eta_regen)` fitted on the other 16 EVs per fold):

| Variant | LOO MAE (Wh/km) | LOO MAPE | LOO RMSE (Wh/km) | LOO Spearman ρ | ΔMAE vs Physics [95% Boot CI] | Verdict |
|---|---:|---:|---:|---:|---:|---|
| `physics_only` (baseline) | **`12.236`** | `9.597%` | `14.956` | **`0.7279`** | `0.000` | **Kept** |
| `mult_correction` (1 scalar `k`) | `12.234` | `9.577%` | `14.942` | `0.7279` | `-0.002` `[-0.264, +0.253]` | **Rejected** (noise) |
| `ridge_2feat` (`kerb_weight_kg`, `battery_capacity_kwh`, α=5) | `12.478` | `9.758%` | `14.883` | `0.7230` | `+0.242` `[-0.537, +1.061]` | **Rejected** (worse MAE & ρ) |
| `ridge_3feat` (`kerb_weight_kg`, `Cd*A`, `motor_power_kw`, α=5) | `13.702` | `10.756%` | `16.484` | `0.6642` | **`+1.466`** `[+0.309, +2.838]` | **Rejected** (statistically worse; overfits) |

**Decision**: All three residual corrections are **kept OFF by default**; with `n = 17` road tests, even 2–3 residual features degrade out-of-sample accuracy and ranking.
