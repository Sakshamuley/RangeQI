# RangeIQ — Launch Checklist (`v1.0.0`)

Do **not** tag `v1.0.0` until every item below is ticked (`[x]`) or explicitly marked deferred by the owner.

## Code & Engineering Steps

- [x] **Step 0 — Baseline checks** (`step-0-baseline-checks`, `4a5839b`): Fixed 4 `ruff I001` import-sort errors in `alembic/` and `react-hooks/set-state-in-effect` error in `App.jsx`.
- [ ] **Step 1 — Sourced EV prices** (*awaiting owner data*): All 16 EVs in `backend/data/ev_models_seed.csv` still have empty `ex_showroom_price_lakh`, `price_date`, `price_source_url` (`price_assumed=true`). Tracked in [DATA_TODO.md](DATA_TODO.md).
- [ ] **Step 2 — Independent road-test sources** (*awaiting owner data*): All 16 Autocar rows in `backend/data/validation_cases.csv` still have empty `independent_source_url`. Tracked via `backend/scripts/check_sources.py`.
- [x] **Step 3 — Calibration fix** (`step-3-calibration`, `d2071ad`): Evaluated single-factor fixes on top of `fix_stop_regen`; removed double-counted stop-and-go regen in `simulator.py`; regenerated via `python -m app.cli all`; logged before/after in [CHANGELOG_MODEL.md](CHANGELOG_MODEL.md).
- [x] **Step 4 — Uncertainty skill** (`step-4-uncertainty`, `4f6dbcb`): Fixed double-quantiling bug (`squared_error` on pre-computed MC quantiles), added Winkler skill logging (`+1.23%` vs constant ratio, `width R² = +0.486`), retrained via `python -m app.cli train`.
- [x] **Step 5 — Ranking & UI consistency** (`step-5-ranking-ui`, `e74d7bf`): Merged duplicate controls into one `Rank EVs by` dropdown on `ResultsPage`; backend defaults to `price` when prices exist, else `energy`.
- [x] **Step 6 — Live integration** (`step-6-live-integration`, `3e012c7`): Verified Nominatim, OSRM, and OpenWeatherMap live; verified graceful fallback on Open-Elevation HTTP 503; sanitized error messages and quieted `httpx` logs to prevent API key leakage; `RUN_LIVE_API_SMOKE=1` passed.
- [x] **Step 7 — Frontend polish** (`step-7-frontend-polish`, `fa85fc0`): Fixed `VerdictBadge` Fast Refresh warning (`src/lib/verdict.js`), split `InputPage` and `ResultsPage`, added combobox keyboard navigation, fixed placeholder contrast, polished 375px layout, expanded Vitest suite (8/8 passing).
- [ ] **Step 8 — Docker build verification** (`step-8-deployment`, `3e00c5e`): Configs hardened (DB volume moved to `/workspace/db`, `/api/health` healthcheck, security headers, `.env.example`, [DEPLOY.md](DEPLOY.md)). **Pending:** run `docker compose up --build` on a host with Docker installed.
- [x] **Step 9 — Safety & privacy** (`step-9-safety-privacy`, `3623767`): Visible disclaimer (*modelled estimates, validated on 16 road tests — not guarantees*), 30-day automatic scan purge (`SCAN_RETENTION_DAYS`), rate limiting & session isolation verified.
- [x] **Step 10 — Release docs** (`step-10-release`): Updated `README.md`, `docs/ASSUMPTIONS.md`, `docs/CHANGELOG_MODEL.md`, and created this checklist.

## Before Tagging `v1.0.0`

- [ ] Merge all step branches cleanly into `main` (currently branched sequentially `step-0` → `step-10`).
- [ ] Complete Step 1 & Step 2 data (or explicitly defer with owner sign-off), then re-run `python -m app.cli all`.
- [ ] Run `docker compose up --build` and verify `GET http://localhost:8000/api/health` returns `model_ready: true, model_stale: false`.
- [ ] Run full offline verification: `pytest tests -q`, `ruff check .`, `mypy app`, `npm run lint && npx vitest run && npm run build`.
- [ ] Re-check Open-Elevation availability (returned HTTP 503 on 2026-12-24) or add a backup elevation provider.
- [ ] Fix `cli.py all` ordering quirk (`generate-data && train` before `validate` so `validation_results.json` logs fresh `ml_*` coverage).
- [ ] Rotate the `OPENWEATHER_API_KEY` that was briefly in an unpushed local `.env.example` commit.
- [ ] Tag `v1.0.0` and push.
