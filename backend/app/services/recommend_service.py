"""
Recommendation pipeline — Phase 5+6.

Phase 5 changes:
  - `recommend()` is now a plain sync function (FastAPI runs it in threadpool).
    The async route handler awaits the external I/O separately, then calls this.
  - All candidate EVs are predicted in one vectorised DataFrame call per model
    (one predict() call per quantile model, not one per EV).
  - SHAP is NOT computed here; it is deferred to an explicit /explain endpoint.

Phase 6 changes:
  - `feasible_count` counts only Suitable EVs; `marginal_count` added.
  - Tie groups: EVs whose range_margin_km values differ by < TIE_MARGIN_KM
    share a tie_group id (shown in UI).
  - Tie-breaking within tier: trip_energy_kwh ascending, then price ascending
    (null price last).
  - If no EV is Suitable, return a message and mark the three closest as
    is_closest=True.

Key constants (honest assumptions):
  ELECTRICITY_PRICE_INR_PER_KWH  Rs 8 per kWh (representative Indian charging cost; assumed)
  PETROL_PRICE_INR_PER_L         Rs 100 per litre (approximate; assumed)
  PETROL_FUEL_EFFICIENCY_KM_PER_L 15 km/l (assumed average)
  GRID_EMISSION_FACTOR_KG_CO2_PER_KWH  0.72 (CEA 2022 national grid average)
  PETROL_EMISSION_KG_CO2_PER_L   2.31 (combustion; well-known constant)
  TIE_MARGIN_KM                  0.05 km (tie-group threshold; spec says "0.05")
"""

from __future__ import annotations

import json
import logging
import math
import time
from typing import Any, Literal, Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models import BODY_TYPES, EVModel, PredictionScan
from app.physics_config import PhysicsConfig
from app.schemas import (
    CarbonComparison,
    EVRecommendResult,
    EnergyTermBreakdown,
    RangeQuantiles,
    RecommendRequest,
    RecommendResponse,
)
from app.services.route_service import get_full_route
from app.simulator import EVSpecs, SegmentData, simulate_energy, range_km as phys_range_km
from app.ml.predict import QuantilePredictor
from app.ml.train import FEATURE_COLS

logger = logging.getLogger(__name__)

# -- Honest assumption constants -----------------------------------------------
ELECTRICITY_PRICE_INR_PER_KWH    = 8.0    # Rs/kWh -- assumed public charging
PETROL_PRICE_INR_PER_L           = 100.0  # Rs/l  -- approximate
PETROL_KM_PER_L                  = 15.0   # km/l -- assumed average petrol car
GRID_EMISSION_KG_CO2_PER_KWH     = 0.72   # CEA 2022 national average
PETROL_EMISSION_KG_CO2_PER_L     = 2.31   # combustion (IPCC standard)

# Phase 6 tie-group threshold
TIE_MARGIN_KM = 0.05   # EVs whose margins differ by < this share a tie_group

# Calibrated config loaded from data/calibrated_params.json at import time.
def _load_calib_config() -> PhysicsConfig:
    """Load calibrated PhysicsConfig from JSON; fall back to defaults with a warning."""
    try:
        from app.validation import load_calibrated_config  # noqa: PLC0415
        return load_calibrated_config()
    except FileNotFoundError as exc:
        logger.warning(
            "calibrated_params.json not found (%s); using PhysicsConfig defaults. "
            "Run validation first.", exc
        )
        return PhysicsConfig()

_CALIBRATED_CONFIG: PhysicsConfig = _load_calib_config()

# Singleton ML predictor (loaded once per process)
_predictor: Optional[QuantilePredictor] = None


def _get_predictor() -> QuantilePredictor:
    global _predictor
    if _predictor is None:
        _predictor = QuantilePredictor()
    return _predictor


def _segments_from_route(gradient_segments: list) -> list[SegmentData]:
    """Convert route_service gradient_segments to simulator SegmentData list."""
    result = []
    for item in gradient_segments:
        if isinstance(item, (list, tuple)):
            g, l = float(item[0]), float(item[1])
        else:
            g, l = float(item["gradient"]), float(item["length_m"])
        result.append(SegmentData(gradient=g, length_m=l))
    return result


def _carbon(trip_energy_kwh: float, trip_distance_km: float) -> CarbonComparison:
    ev_co2 = trip_energy_kwh * GRID_EMISSION_KG_CO2_PER_KWH
    petrol_litres = trip_distance_km / PETROL_KM_PER_L
    petrol_co2 = petrol_litres * PETROL_EMISSION_KG_CO2_PER_L
    ev_cost = trip_energy_kwh * ELECTRICITY_PRICE_INR_PER_KWH
    petrol_cost = petrol_litres * PETROL_PRICE_INR_PER_L
    return CarbonComparison(
        ev_co2_kg=round(ev_co2, 3),
        petrol_co2_kg=round(petrol_co2, 3),
        co2_saved_kg=round(petrol_co2 - ev_co2, 3),
        ev_cost_inr=round(ev_cost, 2),
        petrol_cost_inr=round(petrol_cost, 2),
        cost_saved_inr=round(petrol_cost - ev_cost, 2),
        trip_distance_km=round(trip_distance_km, 2),
        trip_energy_kwh=round(trip_energy_kwh, 3),
        label="illustrative",
    )


def _verdict(
    p10_range: float,
    p50_range: float,
    required_km: float,
) -> Literal["Suitable", "Marginal", "Not suitable"]:
    if p10_range >= required_km:
        return "Suitable"
    if p50_range >= required_km:
        return "Marginal"
    return "Not suitable"


TIER_ORDER = {"Suitable": 0, "Marginal": 1, "Not suitable": 2}


def _ev_to_feature_row(
    ev_row: EVModel,
    route_info: dict,
    req: RecommendRequest,
) -> dict:
    """Build the feature dict for one EV+trip combination (for ML predict)."""
    distance_km = route_info["distance_km"]
    gain_m  = route_info["elevation_gain_m"]
    loss_m  = route_info["elevation_loss_m"]
    mean_grad = ((gain_m + loss_m) / 2.0) / max(distance_km, 1.0)
    gain_per_km = gain_m / max(distance_km, 1.0)
    loss_per_km = loss_m / max(distance_km, 1.0)
    style_code = {"calm": 0, "normal": 1, "aggressive": 2}.get(req.driving_style, 1)

    return {
        "battery_capacity_kwh": ev_row.battery_capacity_kwh,
        "usable_battery_kwh": ev_row.usable_battery_kwh or ev_row.battery_capacity_kwh * 0.95,
        "kerb_weight_kg": ev_row.kerb_weight_kg,
        "drag_coefficient": ev_row.drag_coefficient,
        "frontal_area_m2": ev_row.frontal_area_m2,
        "motor_power_kw": ev_row.motor_power_kw,
        "distance_km": distance_km,
        "mean_gradient_mpkm": mean_grad,
        "elevation_gain_per_km": gain_per_km,
        "elevation_loss_per_km": loss_per_km,
        "avg_speed_kmh": route_info["avg_speed_kmh"],
        "highway_fraction": min(route_info["avg_speed_kmh"] / 90.0, 1.0),
        "temperature_c": route_info["temperature_c"],
        "num_passengers": req.num_passengers,
        "ac_on": int(req.ac_on),
        "driving_style_code": style_code,
    }


def _evaluate_ev(
    ev_row: EVModel,
    segments: list[SegmentData],
    route_info: dict,
    req: RecommendRequest,
    required_km: float,
    trip_distance_km: float,
    warnings_out: list[str],
    # Pre-computed ML predictions (Phase 5 vectorised path)
    ml_p10: float | None = None,
    ml_p50: float | None = None,
    ml_p90: float | None = None,
) -> EVRecommendResult:
    """Run physics + ML for one EV and return the result object."""
    usable = ev_row.usable_battery_kwh or ev_row.battery_capacity_kwh * 0.95
    ev = EVSpecs(
        battery_capacity_kwh=ev_row.battery_capacity_kwh,
        usable_battery_kwh=usable,
        kerb_weight_kg=ev_row.kerb_weight_kg,
        drag_coefficient=ev_row.drag_coefficient,
        frontal_area_m2=ev_row.frontal_area_m2,
        motor_power_kw=ev_row.motor_power_kw,
    )

    # ── Physics model (calibrated config, OSRM segments) ─────────────────────
    phys_result = simulate_energy(
        ev=ev,
        segments=segments,
        avg_speed_kmh=route_info["avg_speed_kmh"],
        temperature_c=route_info["temperature_c"],
        driving_style=req.driving_style,
        num_passengers=req.num_passengers,
        ac_on=req.ac_on,
        altitude_m=route_info.get("start_elevation_m", 0.0),
        config=_CALIBRATED_CONFIG,
    )

    # ── ML quantile predictor (vectorised results passed in) ──────────────────
    if ml_p10 is None or ml_p50 is None or ml_p90 is None:
        # Fallback: individual call (should not happen in normal flow)
        predictor = _get_predictor()
        distance_km = route_info["distance_km"]
        gain_m  = route_info["elevation_gain_m"]
        loss_m  = route_info["elevation_loss_m"]
        mean_grad = ((gain_m + loss_m) / 2.0) / max(distance_km, 1.0)
        gain_per_km = gain_m / max(distance_km, 1.0)
        loss_per_km = loss_m / max(distance_km, 1.0)
        ml_pred = predictor.predict(
            ev=ev,
            distance_km=distance_km,
            mean_gradient_mpkm=mean_grad,
            elevation_gain_per_km=gain_per_km,
            elevation_loss_per_km=loss_per_km,
            avg_speed_kmh=route_info["avg_speed_kmh"],
            highway_fraction=min(route_info["avg_speed_kmh"] / 90.0, 1.0),
            temperature_c=route_info["temperature_c"],
            num_passengers=req.num_passengers,
            ac_on=req.ac_on,
            driving_style=req.driving_style,
            elevation_gain_m=gain_m,
            elevation_loss_m=loss_m,
        )
        for w in ml_pred.warnings:
            if w not in warnings_out:
                warnings_out.append(w)
        ml_p10 = ml_pred.p10_wh_per_km
        ml_p50 = ml_pred.p50_wh_per_km
        ml_p90 = ml_pred.p90_wh_per_km

    # ── Range bands ───────────────────────────────────────────────────────────
    # ML gives Wh/km quantiles; higher Wh/km = worse (less range)
    # p10_wh_per_km → optimistic range (p90 range)
    # p90_wh_per_km → conservative range (p10 range)
    p10_range = phys_range_km(ev, ml_p90)   # conservative
    p50_range = phys_range_km(ev, ml_p50)   # expected
    p90_range = phys_range_km(ev, ml_p10)   # optimistic

    verd = _verdict(p10_range, p50_range, required_km)
    margin_km  = round(p50_range - required_km, 1)
    margin_pct = round(margin_km / max(required_km, 1.0) * 100, 1)

    # ── Energy and cost ───────────────────────────────────────────────────────
    wh_per_km       = phys_result.total_wh_per_km
    trip_energy_kwh = round(wh_per_km * trip_distance_km / 1000.0, 3)
    trip_cost_inr   = round(trip_energy_kwh * ELECTRICITY_PRICE_INR_PER_KWH, 2)

    breakdown = EnergyTermBreakdown(
        aero_wh_per_km=phys_result.aero_wh_per_km,
        rolling_wh_per_km=phys_result.rolling_wh_per_km,
        gradient_wh_per_km=phys_result.gradient_wh_per_km,
        inertia_wh_per_km=phys_result.inertia_wh_per_km,
        regen_wh_per_km=phys_result.regen_wh_per_km,
        auxiliary_wh_per_km=phys_result.auxiliary_wh_per_km,
        hvac_wh_per_km=phys_result.hvac_wh_per_km,
        total_wh_per_km=phys_result.total_wh_per_km,
    )

    ev_warnings: list[str] = []
    if ev_row.drag_coefficient_assumed:
        ev_warnings.append(f"Cd for {ev_row.model_name} is assumed (not published)")
    if ev_row.usable_battery_assumed:
        ev_warnings.append(f"Usable battery for {ev_row.model_name} is assumed (0.95 × nominal)")

    return EVRecommendResult(
        ev_model_id=ev_row.id,
        model_name=ev_row.model_name,
        variant=ev_row.variant,
        body_type=ev_row.body_type,
        ex_showroom_price_lakh=ev_row.ex_showroom_price_lakh,
        price_assumed=ev_row.price_assumed,
        claimed_range_km=ev_row.claimed_range_km,
        claimed_cycle=ev_row.claimed_cycle,
        predicted_range=RangeQuantiles(
            p10=round(p10_range, 1),
            p50=round(p50_range, 1),
            p90=round(p90_range, 1),
        ),
        verdict=verd,
        range_margin_km=margin_km,
        range_margin_pct=margin_pct,
        trip_energy_kwh=trip_energy_kwh,
        energy_wh_per_km=round(wh_per_km, 2),
        trip_cost_inr=trip_cost_inr,
        energy_breakdown=breakdown,
        carbon=_carbon(trip_energy_kwh, trip_distance_km),
        warnings=ev_warnings,
    )


# ── Phase 5: Vectorised ML prediction ─────────────────────────────────────────

def _predict_all_evs_vectorised(
    evs: list[EVModel],
    route_info: dict,
    req: RecommendRequest,
) -> tuple[list[float], list[float], list[float], bool, list[str]]:
    """
    Predict p10/p50/p90 Wh/km for ALL evs in a single vectorised call per model
    via QuantilePredictor.predict_batch (supports energy, ratio, conformal).
    Returns (p10s, p50s, p90s, ml_available, warnings).
    """
    predictor = _get_predictor()

    if not isinstance(predictor, QuantilePredictor):
        return (
            [None] * len(evs),  # type: ignore[list-item]
            [None] * len(evs),  # type: ignore[list-item]
            [None] * len(evs),  # type: ignore[list-item]
            False, [],
        )

    if not predictor.is_ready:
        warn = predictor._load_error or "ML model unavailable; using physics fallback."
        return (
            [None] * len(evs),  # type: ignore[list-item]
            [None] * len(evs),  # type: ignore[list-item]
            [None] * len(evs),  # type: ignore[list-item]
            False, [warn],
        )

    ev_specs_list = [
        EVSpecs(
            battery_capacity_kwh=ev_row.battery_capacity_kwh,
            usable_battery_kwh=ev_row.usable_battery_kwh or ev_row.battery_capacity_kwh * 0.95,
            kerb_weight_kg=ev_row.kerb_weight_kg,
            drag_coefficient=ev_row.drag_coefficient,
            frontal_area_m2=ev_row.frontal_area_m2,
            motor_power_kw=ev_row.motor_power_kw,
        )
        for ev_row in evs
    ]

    distance_km = route_info["distance_km"]
    gain_m = route_info["elevation_gain_m"]
    loss_m = route_info["elevation_loss_m"]
    mean_grad = ((gain_m + loss_m) / 2.0) / max(distance_km, 1.0)
    gain_per_km = gain_m / max(distance_km, 1.0)
    loss_per_km = loss_m / max(distance_km, 1.0)

    t0 = time.monotonic()
    p10s, p50s, p90s, _src, warnings = predictor.predict_batch(
        evs=ev_specs_list,
        distance_km=distance_km,
        mean_gradient_mpkm=mean_grad,
        elevation_gain_per_km=gain_per_km,
        elevation_loss_per_km=loss_per_km,
        avg_speed_kmh=route_info["avg_speed_kmh"],
        highway_fraction=min(route_info["avg_speed_kmh"] / 90.0, 1.0),
        temperature_c=route_info["temperature_c"],
        num_passengers=req.num_passengers,
        ac_on=req.ac_on,
        driving_style=req.driving_style,
        elevation_gain_m=gain_m,
        elevation_loss_m=loss_m,
    )
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    logger.info(
        "Phase 5 vectorised ML predict: %d EVs in %.2f ms (%.2f ms/EV; single predict() per quantile model)",
        len(evs), elapsed_ms, elapsed_ms / max(len(evs), 1),
    )

    return p10s, p50s, p90s, True, warnings


# ── Phase 6: Tie-group assignment and sorting ─────────────────────────────────

def _assign_tie_groups(results: list[EVRecommendResult]) -> list[EVRecommendResult]:
    """
    Group EVs whose range_margin_km differ by < TIE_MARGIN_KM.
    Assign sequential tie_group id (0-based) within each suitability tier.
    """
    if not results:
        return results

    # Sort by tier, then margin descending
    results = sorted(results, key=lambda r: (TIER_ORDER[r.verdict], -r.range_margin_km))

    group_id = 0
    # First result is anchor for group 0
    results[0] = results[0].model_copy(update={"tie_group": group_id})

    for i in range(1, len(results)):
        prev = results[i - 1]
        curr = results[i]
        # New tier always starts new group
        if curr.verdict != prev.verdict:
            group_id += 1
        elif abs(curr.range_margin_km - prev.range_margin_km) >= TIE_MARGIN_KM:
            group_id += 1
        results[i] = curr.model_copy(update={"tie_group": group_id})

    return results


def _sort_with_tiebreak(results: list[EVRecommendResult]) -> list[EVRecommendResult]:
    """
    Sort by: suitability tier, tie_group descending margin, then
    within tie group: trip_energy_kwh ascending, then price ascending (null last).
    """
    def sort_key(r: EVRecommendResult):
        price = r.ex_showroom_price_lakh if r.ex_showroom_price_lakh is not None else float("inf")
        return (TIER_ORDER[r.verdict], r.tie_group, r.trip_energy_kwh, price)

    return sorted(results, key=sort_key)


def _mark_closest(results: list[EVRecommendResult], n: int = 3) -> list[EVRecommendResult]:
    """
    Mark the N EVs with the largest (least negative) range_margin_km as is_closest=True.
    Used when no EV is Suitable.
    """
    if not results:
        return results
    # Sort by margin descending to find closest
    sorted_by_margin = sorted(results, key=lambda r: -r.range_margin_km)
    closest_ids = {r.ev_model_id for r in sorted_by_margin[:n]}
    return [
        r.model_copy(update={"is_closest": r.ev_model_id in closest_ids})
        for r in results
    ]


# ── Main recommendation pipeline ──────────────────────────────────────────────

def recommend(
    req: RecommendRequest,
    db: Session,
    route_info: dict | None = None,
) -> RecommendResponse:
    """
    Full recommendation pipeline (Phase 5+6, sync).

    route_info may be pre-fetched by the async route handler (which awaited
    the external I/O).  If None, it is fetched synchronously (fallback for tests).

    Returns a RecommendResponse with all EVs sorted by suitability then
    tie_group then tie-breaking rules.  Never raises — fallbacks are warnings.
    """
    import asyncio  # noqa: PLC0415

    # ── 1. Route + elevation + weather ───────────────────────────────────────
    if route_info is None:
        # Synchronous fallback (used in tests and direct calls)
        loop = asyncio.new_event_loop()
        try:
            route_info = loop.run_until_complete(
                get_full_route(
                    req.route.start_lat, req.route.start_lon,
                    req.route.end_lat, req.route.end_lon,
                    db=db,
                )
            )
        finally:
            loop.close()

    fallback_warnings: list[str] = list(route_info["fallback_warnings"])

    distance_km = route_info["distance_km"]
    trip_distance_km = distance_km * (2 if req.round_trip else 1)
    reserve_factor   = 1.0 + req.reserve_pct / 100.0
    required_km      = round(trip_distance_km * reserve_factor, 1)

    segments = _segments_from_route(route_info["gradient_segments"])

    # ── 2. Filter EV catalogue ────────────────────────────────────────────────
    q = db.query(EVModel)
    if req.body_type:
        q = q.filter(EVModel.body_type == req.body_type)
    evs = q.order_by(EVModel.model_name).all()

    null_price_excluded = 0
    if req.price_min_lakh is not None or req.price_max_lakh is not None:
        filtered = []
        for ev in evs:
            if ev.ex_showroom_price_lakh is None:
                null_price_excluded += 1
                continue
            if req.price_min_lakh and ev.ex_showroom_price_lakh < req.price_min_lakh:
                continue
            if req.price_max_lakh and ev.ex_showroom_price_lakh > req.price_max_lakh:
                continue
            filtered.append(ev)
        evs = filtered
        if null_price_excluded:
            fallback_warnings.append(
                f"{null_price_excluded} EV(s) excluded from price filter "
                f"because ex-showroom price is not yet published."
            )

    # ── 3. Phase 5: Vectorised ML prediction ─────────────────────────────────
    ml_p10s, ml_p50s, ml_p90s, ml_available, ml_warns = _predict_all_evs_vectorised(
        evs, route_info, req
    )
    if not ml_available:
        for w in ml_warns:
            if w not in fallback_warnings:
                fallback_warnings.append(w)

    # ── 4. Evaluate each EV (physics only; ML results passed in) ─────────────
    results: list[EVRecommendResult] = []
    ev_ml_warns: list[str] = []

    for i, ev_row in enumerate(evs):
        try:
            result = _evaluate_ev(
                ev_row, segments, route_info, req,
                required_km=required_km,
                trip_distance_km=trip_distance_km,
                warnings_out=ev_ml_warns,
                ml_p10=ml_p10s[i],
                ml_p50=ml_p50s[i],
                ml_p90=ml_p90s[i],
            )
            results.append(result)
        except Exception as exc:
            logger.warning("EV %s evaluation failed: %s", ev_row.model_name, exc)
            fallback_warnings.append(f"Could not evaluate {ev_row.model_name}: {exc}")

    for w in ev_ml_warns:
        if w not in fallback_warnings:
            fallback_warnings.append(w)

    if not results and evs:
        fallback_warnings.append(
            "No EV could be evaluated. Check that all required physics specs are populated."
        )
    elif not evs:
        fallback_warnings.append(
            "No EVs match the given filters. "
            "Note: all prices are currently NULL; price filters exclude all EVs."
        )

    # ── 5. Phase 6: Assign tie groups then sort ───────────────────────────────
    results = _assign_tie_groups(results)
    results = _sort_with_tiebreak(results)

    # ── 6. Phase 6: Counts and closest EVs ───────────────────────────────────
    feasible_count  = sum(1 for r in results if r.verdict == "Suitable")
    marginal_count  = sum(1 for r in results if r.verdict == "Marginal")

    has_suitable = feasible_count > 0
    if not has_suitable and results:
        fallback_warnings.append(
            "No EV is Suitable for this trip. "
            "The three closest options are marked below."
        )
        results = _mark_closest(results, n=3)

    # ── 7. Persist scan ───────────────────────────────────────────────────────
    scan = PredictionScan(
        input_json=json.dumps(req.model_dump()),
        output_json=json.dumps({
            "feasible_count": feasible_count,
            "marginal_count": marginal_count,
            "top_verdict": results[0].verdict if results else None,
        }),
    )
    db.add(scan)
    db.commit()
    db.refresh(scan)

    route_profile = route_info.get("profile", [])

    return RecommendResponse(
        scan_id=scan.id,
        trip_distance_km=round(trip_distance_km, 2),
        route_distance_km=round(distance_km, 2),
        temperature_c=round(route_info["temperature_c"], 1),
        elevation_gain_m=round(route_info["elevation_gain_m"], 1),
        elevation_loss_m=round(route_info["elevation_loss_m"], 1),
        required_km=required_km,
        feasible_count=feasible_count,
        marginal_count=marginal_count,
        recommendations=results,
        route_profile=route_profile[:200],
        fallback_warnings=fallback_warnings,
    )
