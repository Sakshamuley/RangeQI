# RangeIQ Physics Model Assumptions

This document describes the physics parameters (`backend/app/physics_config.py`),
calibration findings (`backend/data/calibrated_params.json`), uncertainty distributions,
ML architecture, and road-test assumptions.

> [!IMPORTANT]
> Parameters marked **assumed** were chosen from engineering judgement or literature
> ranges and have **not** been independently measured for the specific EV models in
> this dataset. Calibrated parameters (`p_aux_kw`, `eta_regen`) live in
> `backend/data/calibrated_params.json` (the single source of truth loaded by
> simulator, validation, `data_gen`, `predict`, and `recommend_service`).

---

## Parameter Table

| Parameter | Nominal / Calibrated | Units | Distribution | Source | Type |
|-----------|----------------------|-------|--------------|--------|------|
| G | 9.81 | m/s² | constant | physical constant | published |
| Crr | 0.011 | dimensionless | N(0.011, 0.002) | [FAR16] Table 1; assumed for EV tyres in Indian conditions | assumed |
| eta_drive | 0.92 | fraction | N(0.92, 0.02) | [DF21] §3.1; typical BEV motor + inverter + reduction gear | assumed |
| eta_regen | **0.2661** (calibrated; prior nominal 0.65) | fraction | N(0.2661, 0.1342) | [FAR16] §4; calibrated via bounded grid search (13×19 over [0.05, 0.95]) + Nelder-Mead on 5 Autocar cases after fixing double-counted stop-and-go regen; bootstrap std (1,000 resamples, seed=42) | calibrated |
| inertia_factor | 1.05 | dimensionless | N(1.05, 0.02) | [G92] Ch. 2; assumed 5% rotational-mass penalty for BEV | assumed |
| v_wind_mps | 0.0 | m/s | N(0.0, 2.0) | assumed; no meteorological model included | assumed |
| P_aux_kw | **0.10** (calibrated; prior nominal 0.25) | kW | N(0.10, 0.2844) | assumed physical lower bound 0.1 kW (always-on 12V subsystem); calibrated on 5 Autocar cases; bootstrap std (1,000 resamples, seed=42) | calibrated |
| hvac_base_kw | 0.20 | kW | U(0.7, 1.3) × 0.20 | assumed (cabin fan only at comfort temperature 15–28 °C) | assumed |
| hvac_heat_threshold_c | 15.0 | °C | constant | [YM15] Fig. 4; heating load onset below ~15 °C | assumed |
| hvac_cool_threshold_c | 28.0 | °C | constant | [YM15] Fig. 4; cooling load onset above ~28 °C | assumed |
| hvac_heat_coef_kw_per_c | 0.10 | kW/°C | U(0.7, 1.3) × 0.10 | assumed; direction per [YM15] | assumed |
| hvac_cool_coef_kw_per_c | 0.07 | kW/°C | U(0.7, 1.3) × 0.07 | assumed; direction per [YM15] | assumed |
| hvac_max_heat_kw | 5.0 | kW | constant | assumed; typical BEV heat pump / resistive heater limit | assumed |
| hvac_max_cool_kw | 3.5 | kW | constant | assumed; typical BEV AC compressor limit | assumed |
| stops_per_km_urban | 1.5 | stops/km | fixed in sim | assumed; representative of Indian urban traffic (mixed signals + intersections) | assumed |
| stops_per_km_mixed | 0.5 | stops/km | fixed in sim | assumed; mixed arterial / state-highway conditions | assumed |
| stops_per_km_highway | 0.05 | stops/km | fixed in sim | assumed; expressway toll-plaza frequency | assumed |
| usable_battery_frac | 0.95 | fraction | U(0.90, 0.97) | assumed buffer margin between gross and usable pack capacity | assumed |

---

## Calibration Findings (Phase 1)

1. **Bounded grid search + Nelder-Mead**: Searched `p_aux_kw` ∈ [0.1, 3.0] kW (0.1 kW physical minimum for always-on 12V electronics, assumed) and `eta_regen` ∈ [0.05, 0.95] across 13×19 = 247 points on the 5 calibration cases (`MG Comet EV`, `Tata Tiago EV 24 kWh`, `Tata Nexon EV 45 kWh`, `Tata Curvv EV`, `Tata Harrier EV AWD`).
2. **Structural under-prediction finding**: After fixing double-counted stop-and-go regen in `simulator.py`, calibration RMSE remains monotone-decreasing in `p_aux_kw` down to the 0.10 kW lower bound (`eta_regen = 0.2661`, RMSE = 10.54 Wh/km). Because the lightest calibration EV (`MG Comet EV`) is over-predicted while heavier EVs are under-predicted, and `Crr` is linearly collinear with `eta_regen` on the fixed-speed benchmark, single-factor load-dependent efficiency, speed-variance, and `Crr` overrides were rejected (see `docs/CHANGELOG_MODEL.md`).
3. **Bootstrap calibration uncertainty**: 1,000 bootstrap resamples (seed=42) over the 5 calibration cases yield σ(`p_aux_kw`) = 0.2844 kW and σ(`eta_regen`) = 0.1342, loaded automatically by `ml/data_gen.py` from `calibrated_params.json`.

---

## Driving Style Parameters

| Style | speed_factor | accel_factor | Effect |
|-------|-------------|-------------|--------|
| aggressive | 1.10 | 1.50 | Higher cruise speed (+10%) and harder acceleration (+50% kinetic energy per stop) |
| normal | 1.00 | 1.00 | Baseline |
| calm | 0.92 | 0.70 | Lower cruise speed (−8%) and anticipatory braking (−30% kinetic energy per stop) |

---

## HVAC Model

Follows the direction established by Yuksel & Michalek 2015 [YM15]:

- **Heating** (ambient < 15 °C): `P_hvac = hvac_base_kw + hvac_heat_coef_kw_per_c × (15 − T)`, capped at `hvac_max_heat_kw`
- **Comfort zone** (15 °C ≤ ambient ≤ 28 °C): `P_hvac = hvac_base_kw` (fan only)
- **Cooling** (ambient > 28 °C): `P_hvac = hvac_base_kw + hvac_cool_coef_kw_per_c × (T − 28)`, capped at `hvac_max_cool_kw`

When `ac_on=False`, `P_hvac = 0`.

---

## Air Density & Stop-and-Go Correction

Air density is computed from temperature and altitude via the ISA barometric formula:

```
P = 101325 × (1 − 2.2557×10⁻⁵ × alt_m)^5.2559   [Pa]
ρ = P / (287.05 × (T_C + 273.15))                [kg/m³]
```

Traffic stops per km (assumed for Indian road classes): Urban (< 50 km/h) = 1.5, Mixed (50–90 km/h) = 0.5, Highway (> 90 km/h) = 0.05. When OSRM provides per-edge speed annotations, stops, travel time, and aerodynamic drag are integrated per ~500 m road segment using local road-class speed rather than one trip-average speed. Ambient wind (OpenWeatherMap `wind.speed`/`wind.deg` or optional user overrides) is projected onto the route forward bearing (`v_headwind = speed * cos(wind_from_deg - route_bearing_deg)`).

---

## Uncertainty Band & ML Methodology

- **Direct Monte Carlo vs ML**: On 16 Autocar India road-test cases (50% city 35 km/h + 50% highway 80 km/h, flat, 28 °C, 2 passengers, AC on), direct Monte Carlo (1,000 draws, seed=42) achieves **MAE = 11.82 Wh/km**, **MAPE = 8.95%**, Spearman ρ = 0.753, and 13/16 (81.25%, Wilson 95% CI [57.0%, 93.4%]) [p10, p90] coverage at mean width 41.5 Wh/km. The vectorised ML emulator (`ratio` target `r = e_MC / e_0` with 20 route/wind/EV features + `e_0`, `squared_error` regression on pre-computed MC quantiles to eliminate double-quantiling, `GroupKFold(4)` by EV, sorted quantiles `p10 <= p50 <= p90`) achieves **+1.23% Winkler skill vs constant-ratio baseline** (`width R² = +0.486`, simulated OOF `R² = 0.9935`, MAE = 2.70 Wh/km; road-test MAE = 12.05 Wh/km, coverage 13/16 = 81.25%, width = 36.7 Wh/km) and scores 16 EVs in **12.0 ms vs 1,039 ms** (**86.3× speedup**).
- **Retention & privacy**: Anonymous session-scoped `PredictionScan` records (containing route coordinates) are automatically purged after `SCAN_RETENTION_DAYS` (default **30 days**) on backend startup.
- **Band interpretation**: Band reflects assumed parameter uncertainty; coverage on road tests is the real check.
- **Artifact staleness & runtime fallback**: Trained quantile artifacts in `models/` carry `model_metadata.json` (`version`, `created_at`, `git_commit`, `ev_specs_hash`, `calibrated_params_hash`, `training_row_count`). Server startup only loads artifacts; if missing or stale versus `ev_models_seed.csv` or `calibrated_params.json`, it logs a warning and falls back to the physics simulator with a `±15%` uncertainty band until retrained via `python -m app.cli all`.
- **Independent source tracking**: `independent_source_url` in `validation_cases.csv` is empty for all 16 Autocar rows (reported by `backend/scripts/check_sources.py`). The Gaadify Tiago EV 24 kWh test is a **calibration-set cross-check, not independent**.
- **EV catalogue single source of truth**: All EV physics specs, prices, and provenance flags (`spec_source_url`, `price_source_url`, `price_date`, `verified`) live in `backend/data/ev_models_seed.csv` and are loaded via cached `load_ev_specs()` across `seed.py`, `validation.py`, `ml/data_gen.py`, and `ml/train.py`. All 16 EVs currently have `verified=false` pending complete source verification (tracked in `docs/DATA_TODO.md`).

---

## Economic & Emission Assumptions (Illustrative Only)

| Constant | Value | Note |
|----------|-------|------|
| `ELECTRICITY_PRICE_INR_PER_KWH` | ₹8.0 / kWh | Assumed public charging tariff |
| `PETROL_PRICE_INR_PER_L` | ₹100.0 / L | Approximate reference |
| `PETROL_KM_PER_L` | 15.0 km/L | Assumed average petrol baseline |
| `GRID_EMISSION_KG_CO2_PER_KWH` | 0.72 kg CO₂ / kWh | CEA 2022 Indian national grid average |
| `PETROL_EMISSION_KG_CO2_PER_L` | 2.31 kg CO₂ / L | Standard combustion emission factor |
| `TIE_MARGIN_REL` | 0.05 (5% of required distance) | Threshold on relative P10 margin M = (R10 - Dr) / Dr for grouping roughly equal EVs |

---

## References

| Code | Full Citation |
|------|--------------|
| [FAR16] | Fiori, C., Ahn, K. & Rakha, H.A. (2016). Power-based electric vehicle energy consumption model: Model development and validation. *Applied Energy*, 168, 257–268. |
| [DF21] | Dollinger, C. & Fischerauer, G. (2021). Modelling and prediction of electric vehicle energy consumption. *Energies*, 14(18), 5804. |
| [G92] | Gillespie, T.D. (1992). *Fundamentals of Vehicle Dynamics*. SAE International. |
| [ARAI] | ARAI (2019). AIS-040: Method of Measuring the Range of Battery Operated Electric Vehicles. Automotive Research Association of India (MIDC test cycle). |
| [YM15] | Yuksel, T. & Michalek, J.J. (2015). Effects of regional temperature on electric vehicle efficiency, range, and emissions in the United States. *Environmental Science & Technology*, 49(6), 3974–3980. |
