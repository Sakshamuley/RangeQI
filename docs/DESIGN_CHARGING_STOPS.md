# Deferred Design Proposal: Charging-Stop Planning & "Needs One Charge Stop" Verdict

> **Status**: Design proposal only (deferred — no runtime code implemented).

## 1. Motivation
Long Indian intercity corridors (e.g., Mumbai–Bengaluru, Delhi–Jaipur, Bengaluru–Chennai) exceed single-charge conservative P10 range for budget and mid-pack EVs (`16–45 kWh`). Today, RangeIQ marks all such EVs `Not suitable` even when adding a single 30–40 minute DC fast charge makes the trip straightforward.

## 2. Proposed Verdict Extension
Extend the 3-tier suitability verdict to 4 tiers while preserving conservative P10 guarantees:

1. **`Suitable`**: `p10_range_km >= required_km` (0 charging stops required).
2. **`Needs 1 charge stop`**:
   - First-leg feasible to a verified corridor DC fast charger located between `50%` and `90%` of `p10_range_km` (with ≥ `10%` arrival buffer).
   - Post-stop fast charge (e.g., 15% → 80% SoC capped by vehicle DC curve / station rating) provides sufficient `p10` leg range (`0.80 × p10_range_km` minus reserve) to reach destination.
3. **`Marginal`**: `p50_range_km >= required_km > p10_range_km` (no stop planned; risky).
4. **`Not suitable`**: Cannot reach even the first viable corridor charger safely or would require 2+ stops.

## 3. Data & Physics Inputs Needed (Not Yet Implemented)
- **Corridor station feed**: OpenChargeMap / National Highways / OEM fast-charger POI catalogue (`lat`, `lon`, `max_kw`, `connector_type`, `last_verified_date`, assumed reliability score).
- **Vehicle DC charging curve parameters** (per EV in `ev_models_seed.csv`, sourced or marked `assumed`):
  - `max_dc_charge_kw`
  - `charge_time_10_80_min`
  - `connector_standard` (`CCS2`)
- **Route snapping**: Distance along the OSRM polyline from origin to candidate charger (`cum_dist_km`) and elevation profile up to the charger so leg-1 consumption uses exact leg-1 gradients & segment speeds.

## 4. API Schema Extensions (Backward-Compatible Proposal)
- `RecommendRequest`: optional `allow_one_charge_stop: bool = False`, `min_charger_kw: float = 25.0`.
- `EVRecommendResult`: optional `charging_stop: ChargingStopPlan | None = None` containing `charger_name`, `km_from_start`, `arrival_soc_p10_pct`, `departure_soc_pct`, `estimated_stop_min`, and `station_source_note`.

## 5. Evaluation & Honesty Guardrails
- Never invent charger availability or charge times; label charger reliability and 10–80% duration as `assumed` unless verified from live CPO telemetry.
- Keep `feasible_count` counting single-charge `Suitable` EVs separately from `one_stop_count` so baseline metrics stay comparable.
