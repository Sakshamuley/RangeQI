# RangeIQ — Missing / Assumed Data To Fill With Sources

Per Global Rule 4, no EV specs, prices, drag coefficients, or road-test numbers are invented. Every empty or `assumed=true` field below awaits a verifiable published source URL.

## 1. Unpublished Ex-Showroom Prices (`backend/data/ev_models_seed.csv`)

All 16 EVs currently have empty `ex_showroom_price_lakh`, `price_date`, and `price_source_url` (`price_assumed=true`):

- `MG Comet EV`
- `Tata Tiago EV 24 kWh`
- `Tata Tigor EV`
- `Citroen eC3`
- `MG Windsor EV`
- `Tata Nexon EV 40.5 kWh`
- `Tata Nexon EV 45 kWh`
- `MG ZS EV`
- `Hyundai Creta Electric LR`
- `Kia Carens Clavis EV`
- `Tata Curvv EV`
- `VinFast VF7 AWD`
- `Tata Harrier EV AWD`
- `Mahindra BE 6`
- `Mahindra XEV 9e`
- `Mahindra XEV 9S`

When filling a price row in `ev_models_seed.csv`, populate `ex_showroom_price_lakh`, `price_date` (`YYYY-MM`), `price_source_url`, and set `price_assumed=false`.

## 2. Assumed EV Physics Specs (`backend/data/ev_models_seed.csv`)

- **`usable_battery_kwh` (`usable_battery_assumed=true`)**: All 16 EVs currently assume `0.95 × battery_capacity_kwh`.
- **`drag_coefficient` (`drag_coefficient_assumed=true`)**: 15 of 16 EVs currently use assumed `Cd` values (only `Hyundai Creta Electric LR` has `Cd = 0.28`, `drag_coefficient_assumed=false`).
- **`frontal_area_m2` (`frontal_area_assumed=true`)**: All 16 EVs currently use assumed frontal areas.

## 3. Independent Second Road-Test Source (`backend/data/validation_cases.csv`)

All 16 Autocar India rows currently have an empty `independent_source_url` column (run `python backend/scripts/check_sources.py` to list them).
The Gaadify check on `Tata Tiago EV 24 kWh` is a calibration-set cross-check, not independent.
