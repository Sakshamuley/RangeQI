# RangeIQ — Baseline Metrics (Before Phase 0 Changes)

Recorded on `2026-12-10` from `main` before any code or hygiene changes.

## Test & Build Baseline

- **Backend tests**: `cd backend && venv\Scripts\python.exe -m pytest tests/ -q` → **260 passed**, 1 warning (`StarletteDeprecationWarning` on `TestClient`).
- **Frontend build**: `cd frontend && npm run build` → **built cleanly** (`dist/`, 108 modules).

## Validation Metrics (`backend/data/validation_results.json`)

Fixed scenario: 50% city (35 km/h) + 50% highway (80 km/h), flat road, 28 °C, 2 occupants, AC on.

### Calibration (`calibrated_params.json`)

- Calibration set (`n = 5`): `MG Comet EV`, `Tata Tiago EV 24 kWh`, `Tata Nexon EV 45 kWh`, `Tata Curvv EV`, `Tata Harrier EV AWD`
- Fitted `p_aux_kw`: **0.1000 kW** (bootstrap std: `0.3771` kW, `fitted_on_bound = true`)
- Fitted `eta_regen`: **0.1277** (bootstrap std: `0.0869`)
- Calibration RMSE: **10.5441 Wh/km**

### Point Error & Ranking Correlation (Autocar India, `n = 16`)

| Setting | n | MAE (Wh/km) | MAPE (%) | Spearman ρ |
|---|---:|---:|---:|---:|
| **Leave-one-out (out-of-sample)** | 16 | **13.7884** | **10.3551** | **0.7412** (p = 0.001018) |
| 5-case calibration set (in-sample) | 5 | 8.354 | 7.510 | — |
| 5-case held-out test set | 11 | 14.015 | 9.865 | — |
| All cases combined (full calibrated config) | 16 | 12.246 [8.505, 16.296] | 9.129 [5.914, 12.857] | 0.7412 [0.3393, 0.9169] |
| **Claimed-range baseline (MIDC/ARAI)** | 16 | **37.955** | **25.141** | — |

- Paired MAE difference (physics − claimed baseline, 10,000 bootstrap resamples, seed=42): **-25.695 Wh/km** (95% CI `[-36.053, -14.348]`).
- Gaadify `Tata Tiago EV 24 kWh` check: calibration-set cross-check, not independent (128.82 vs 129.73 Wh/km, `-0.7%`).

### p10–p90 Band Coverage (`validation_results.json`)

| Method / Split | n | Inside Band | Coverage | Wilson 95% CI | Mean Width (Wh/km) |
|---|---:|---:|---:|---|---:|
| Monte Carlo (all cases) | 16 | 14 / 16 | 87.50% | [63.98%, 96.50%] | 43.436 |
| Monte Carlo (5-case test set) | 11 | 9 / 11 | 81.82% | [52.30%, 94.86%] | 44.672 |
| Monte Carlo (LOO out-of-sample) | 16 | 14 / 16 | 87.50% | [63.98%, 96.50%] | 45.344 |
| ML ratio quantiles (all cases) | 16 | 14 / 16 | 87.50% | [63.98%, 96.50%] | 53.123 |
| ML ratio quantiles (5-case test set) | 11 | 10 / 11 | 90.91% | [62.26%, 98.38%] | 54.390 |

## ML Benchmark Baseline (`backend/data/benchmark_results.json`)

- Active emulator target: `ratio` (`r = e_MC / e_0`), `4,800` simulated rows across 16 EVs.
- Simulated OOF `p50` (`n = 3,900`, 13 dev EVs): MAE = **2.8159 Wh/km**, RMSE = **3.6202 Wh/km**, R² = **0.9944**.
- Held-out simulated coverage (`n = 900`, 3 EVs): `88.11%` pre-conformal → `80.89%` post-conformal (α = 0.20), one-sided conservative coverage `91.22%` (α = 0.10).
- Road-test method comparison (`n = 16`):
  - `physics_only`: MAE `12.246`, MAPE `9.129%`, ρ = `0.7412`
  - `monte_carlo_band` (**selected**): MAE `11.852`, MAPE `8.988%`, ρ = `0.7529`, coverage `87.5%` (width `43.436`)
  - `ml_energy`: MAE `12.091`, MAPE `9.313%`, ρ = `0.7588`, coverage `87.5%` (width `59.222`)
  - `ml_ratio`: MAE `11.927`, MAPE `9.051%`, ρ = `0.7647`, coverage `87.5%` (width `53.123`)
  - `ml_conformal`: MAE `11.927`, MAPE `9.051%`, ρ = `0.7647`, coverage `87.5%` (width `45.702`)
