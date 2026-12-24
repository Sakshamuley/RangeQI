# RangeIQ — Honest EV Suitability Simulator

RangeIQ helps answer: **"Can this EV actually complete my journey?"**

It combines a segment-by-segment physics simulator, calibrated parameters stored in a single config file (`backend/data/calibrated_params.json`), a quantile-ML runtime emulator trained on Monte Carlo simulations, and live OSRM/elevation/weather route data — returning a **p10 / p50 / p90 range band** per EV rather than a false-precision point estimate.

> **What we don't claim.**
> Training data for the ML layer is 100% synthetic (physics Monte Carlo).
> Band reflects assumed parameter uncertainty; coverage on road tests is the real check.
> On 16 Autocar India road tests, calibrated leave-one-out out-of-sample error is
> **10.4% MAPE** (13.9 Wh/km MAE, Spearman ρ = 0.741) vs **25.1% MAPE** (38.0 Wh/km MAE)
> for manufacturer claimed range. Ranges are modelled estimates — not guarantees.

---

## Quick Start

### Backend (Python 3.11 / FastAPI)

```bash
cd backend
python -m venv venv

# Windows
venv\Scripts\activate
# macOS / Linux
# source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env   # optional OPENWEATHER_API_KEY

uvicorn app.main:app --reload --port 8000
```

On startup the backend (`< 2s` typical):
1. Initialises `data/rangeiq.db` (SQLite with WAL mode, `busy_timeout=5000`, `pool_size=20`, `max_overflow=20`, `pool_timeout=10`, `pool_pre_ping=True`; schema migrations under `backend/alembic/`) and upserts **16 Indian EV models** keyed by `model_name` from `backend/data/ev_models_seed.csv`.
2. Loads pre-trained ML artifacts from repository-root `models/` (`quantile_models.joblib`, `best_model.joblib`, `conformal_thresholds.json`, `model_metadata.json`). Startup never runs training or full validation; if artifacts are missing or stale (versus `EV_SPECS` or `calibrated_params.json`), it logs a warning and serves the documented `±15%` physics fallback.

### Offline Pipeline CLI

```bash
cd backend
python -m app.cli seed            # upsert ev_models from ev_models_seed.csv
python -m app.cli validate        # calibration, LOO, bootstrap CIs, band coverage
python -m app.cli generate-data   # Monte Carlo synthetic training_data.csv
python -m app.cli train           # train quantile models + save model_metadata.json
python -m app.cli all             # run seed -> validate -> generate-data -> train
```

### Health, Reliability & Scan Provenance

- **Versioned API**: Routes are served under `/api/v1` with `/api` kept as a backward-compatible alias.
- `GET /api/health` checks SQLite health, model loaded/ready/version, staleness vs `EV_SPECS` and `calibrated_params.json`, and passive last-known status of `osrm`, `elevation`, and `weather` (zero blocking network calls).
- **Upstream resilience**: `OSRM`, `Open-Elevation`, `OpenWeatherMap`, and `Nominatim` use explicit timeouts, exponential-backoff retries, and per-service circuit breakers; any fallback stays surfaced in `fallback_warnings` and `data_quality`.
- **Rate limiting, privacy & retention**: `/api/recommend`, `/api/predict`, and `/api/geocode` enforce per-IP sliding-window rate limits (`HTTP 429`). Saved scans (`PredictionScan`) carry an anonymous session ID (`rangeiq_session` cookie / `X-Session-Id` header), plus active `model_version` and `calibrated_params` snapshot; `/api/history` and `/api/scan/{id}` only return scans owned by that session, and scans older than `SCAN_RETENTION_DAYS` (default `30` days) are purged automatically on startup.

> **Model artifacts location**: Root `models/` is the single canonical artifact directory (used by `train.py`, `predict.py`, and `main.py`). Legacy `backend/models/` is ignored and unused.
>
> **Adding new EVs**: Use `cd backend && python scripts/add_ev.py --json ...` (or `--csv-line` / CLI flags) to validate, append to `ev_models_seed.csv`, upsert into SQLite, and see required follow-up steps (retraining and road-test additions). Baseline schema migrations live in `backend/alembic/` (`alembic upgrade head`).

### Frontend (React 18 / Vite)

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173> (Vite proxies `/api` → `http://127.0.0.1:8000`; client calls `/api/v1` with persisted `X-Session-Id` header and cached `/ev-models`).

Key frontend behaviours:
- **Shareable result URLs**: Submitting `/recommend` navigates to `/results/:scanId`, which loads via `GET /api/v1/scan/{id}` without `sessionStorage` so links open directly in a fresh tab.
- **Trip inputs & optional fields**: Supports automatic geocoding on submit, debounced Nominatim city suggestions, optional Leaflet map coordinate picker, client-side validation, and `luggage_kg` (`0–300 kg`, passed into `simulate_energy`). `departure_time` is intentionally omitted from the UI because neither the route weather lookup nor physics simulator models time-of-day traffic/temperature yet.
- **Results, accessibility & performance**: Skeleton loaders, shared API error formatting, top-3 summary, verdict/search/price filters, 2–3 EV side-by-side comparison table, `Estimated route` fallback badge, plain-language `"On a bad day about X km..."` band summary, `RangeBand` required-distance text/dashed marker + `sr-only` summary, and lazy-loaded Leaflet map & Chart.js bundles.

---

## Calibration & Road-Test Results

Calibrated on 5 Autocar India cases via bounded grid search (13×19 over `p_aux_kw` ∈ [0.1, 3.0] kW, `eta_regen` ∈ [0.05, 0.95]) + Nelder-Mead local refinement, with uncertainty from 1,000 bootstrap resamples (seed=42):

- **Calibrated values (`data/calibrated_params.json`)**: `p_aux_kw = 0.100 kW` (σ = 0.2844), `eta_regen = 0.2661` (σ = 0.1342), calibration RMSE = `10.54 Wh/km` (after fixing double-counted stop-and-go regen in `simulator.py`).
- **Structural note**: `p_aux_kw` hits its 0.10 kW physical lower bound (minimum realistic 12V electronics, assumed) because the lightest calibration car (`MG Comet EV`, assumed `Cd/A`) is over-predicted while heavier EVs are under-predicted; shifting `Crr` is linearly collinear with `eta_regen` on the fixed-speed benchmark (documented in `docs/CHANGELOG_MODEL.md`).
- **Gaadify Tiago EV 24 kWh cross-check**: **Calibration-set cross-check, not independent** (`Tata Tiago EV 24 kWh` is in the 5-case calibration set; predicted 128.83 vs measured 129.73 Wh/km, -0.7%).
- **Missing independent sources**: All 16 Autocar EVs currently have empty `independent_source_url` in `backend/data/validation_cases.csv` (check anytime via `python backend/scripts/check_sources.py`).

### Out-of-Sample & 5-Case Split Metrics (Autocar India, n = 16)

| Split / Baseline | n | MAE (Wh/km) | MAPE | Spearman ρ |
|---|---|---:|---:|---:|
| Leave-one-out (out-of-sample, refit on other 15) | 16 | 13.92 | 10.4% | 0.741 (p=0.001) |
| 5-case calibration set (in-sample) | 5 | 8.35 | 7.5% | — |
| 5-case held-out test set | 11 | 14.01 | 9.9% | — |
| Full calibrated set (with 10,000-resample 95% CI) | 16 | 12.24 [8.50, 16.30] | 9.1% [5.9%, 12.9%] | 0.741 [0.339, 0.917] |
| Claimed-range baseline (MIDC / ARAI) | 16 | 37.96 | 25.1% | — |

Paired difference vs claimed-range baseline MAE (10,000 bootstrap resamples): **-25.70 Wh/km** (95% CI [-36.06, -14.35]).

### Band Coverage & Method Comparison (Simulated vs Road Test)

- **Band coverage (1,000 MC draws, seed=42 vs ML `ratio` emulator)**:
  - Monte Carlo (all 16 cases): **13/16 = 81.3%** (Wilson 95% CI [57.0%, 93.4%]), mean width 41.5 Wh/km
  - Monte Carlo (5-case held-out test, n=11): **9/11 = 81.8%**, mean width 42.7 Wh/km
  - Monte Carlo (LOO out-of-sample, n=16): **13/16 = 81.3%**, mean width 42.4 Wh/km
  - ML `ratio` (all 16 cases, `squared_error` on pre-computed MC quantiles): **13/16 = 81.3%**, mean width 36.7 Wh/km
  - ML `conformal` (all 16 cases): **13/16 = 81.3%**, mean width 38.8 Wh/km (1-sided conservative coverage 100%)
- **Simulated CV (`ML_TARGET = "ratio"`, labelled `simulated`)**:
  - `ratio` (OOF median, 20 route/wind/EV features + `e_0`): MAE = 2.70 Wh/km, RMSE = 3.44 Wh/km, R² = 0.9935; held-out simulated Winkler skill vs constant-ratio baseline: **+1.23%** (`width R² = +0.486`); post-conformal coverage: **80.4%** (width 44.8 Wh/km)
  - `energy` (OOF median): MAE = 10.92 Wh/km, RMSE = 14.12 Wh/km, R² = 0.8911
- **Method comparison on road tests (`n = 16`, labelled `road test`) & runtime speed**:
  - **Monte Carlo band wins** on simplicity and road-test error (MAE = 11.82 Wh/km, MAPE = 8.95%, width = 41.5 Wh/km, 81.3% coverage) vs physics point (12.24 Wh/km), `ml_ratio` (12.05 Wh/km, width 36.7 Wh/km, 81.3% coverage), `ml_conformal` (12.05 Wh/km, width 38.8 Wh/km, 81.3% coverage), `ml_energy` (12.76 Wh/km), and `ml_energy_monotonic` (12.16 Wh/km). Vectorised `ml_ratio` scores all 16 EVs in **12.0 ms** vs **1,039 ms** for 1,000-draw Monte Carlo (**86.3× speedup**).
- **Model research track docs**: See [docs/SENSITIVITY_ANALYSIS.md](docs/SENSITIVITY_ANALYSIS.md) and [docs/CHANGELOG_MODEL.md](docs/CHANGELOG_MODEL.md) for sensitivity rankings and calibration experiments.

---

## Ranking & Concurrency

- **Verdict & counts**: `feasible_count` counts only `Suitable` EVs (`p10_range >= required_km`); `marginal_count` counts `Marginal` EVs (`p50_range >= required_km > p10_range`).
- **Margins & ranking modes (`rank_by`)**: `range_margin_km` and `range_margin_pct` are computed from conservative **P10 range** matching the paper ($M = (R_{10} - D_r) / D_r$), with `p50_margin_km` / `p50_margin_pct` returned separately. When `rank_by` is omitted, the backend defaults to `"price"` if any candidate EV has a published ex-showroom price, otherwise `"energy"`; callers may also pass `"margin"`. The UI exposes one unified **`Rank EVs by`** control on `ResultsPage` driving both Top picks and the full list.
- **Tie groups & tie-breaking**: EVs in the same suitability tier whose P10 relative margins differ by `< 0.05` (`5%` of required distance) share a `tie_group` ID ("Roughly equal" badge in the UI) and break ties by `trip_energy_kwh` ascending, then `ex_showroom_price_lakh` ascending (NULL prices last).
- **Empty / infeasible handling**: When no EV is `Suitable`, a warning banner is returned and the three EVs with largest margin are marked `is_closest=True` ("Closest option" in the UI).
- **Data-quality notes**: Per-request `data_quality` flags upstream fallbacks (OSRM, Open-Elevation, OpenWeatherMap, ML fallback); per-EV `data_quality` and `warnings` flag assumed specs (`Cd`, frontal area, usable battery).
- **Concurrency**: External HTTP calls (`OSRM`, elevation, weather) are awaited in async route handlers (`/api/recommend`, `/api/predict`) while blocking SQLite + simulation work executes via `run_in_threadpool` with vectorised batch prediction across candidate EVs.

---

## Architecture, Docker & Quality

- **Core package (`backend/app/core/`)**: Pure physics (`physics_config.py`, `simulator.py`), CSV EV catalogue (`ev_catalog.py`), split validation pipeline (`validation/{data,calibration,metrics,reporting}.py`), and ML pipeline (`ml/{data_gen,train,predict,metadata}.py`) with zero FastAPI/Starlette/SQLAlchemy imports. Compatibility shims remain at `app/simulator.py`, `app/physics_config.py`, `app/validation.py`, and `app/ml/`.
- **Structured logging**: `LOG_FORMAT=json` (default) emits single-line JSON logs with `request_id`, `method`, `path`, `status_code`, `duration_ms` and sets `X-Request-Id` response headers.
- **Containers & deployment**: `docker compose up --build` builds `backend/Dockerfile` (`:8000`, `/api/health` check, DB volume mounted at `/workspace/db`) and `frontend/Dockerfile` (Vite + nginx `:8080`, proxying `/api/`). See [docs/DEPLOY.md](docs/DEPLOY.md) and [docs/LAUNCH_CHECKLIST.md](docs/LAUNCH_CHECKLIST.md).
- **Deferred proposals**: [docs/DESIGN_CHARGING_STOPS.md](docs/DESIGN_CHARGING_STOPS.md) outlines charging-stop planning (design only, no code).

---

## Running Checks & Tests

```bash
cd backend
ruff check app scripts tests
mypy app
venv\Scripts\python.exe -m pytest tests/ -q --cov=app --cov-report=term-missing
```

Optional live-API smoke test (skipped by default):

```bash
cd backend
set RUN_LIVE_API_SMOKE=1 && venv\Scripts\python.exe -m pytest tests/test_live_smoke.py -v
```

Frontend lint, tests, and build:

```bash
cd frontend
npm run lint
npm run test
npm run build
npm run test:e2e
```
