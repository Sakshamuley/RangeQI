"""
Recommendation pipeline — Phase 5+6 -> Phase 1.1–1.3 correctness & consistency.

Key rules:
  - `feasible_count` counts only Suitable EVs; `marginal_count` counts Marginal.
  - Range margin is computed from conservative P10 range matching the paper:
    M = (R10 - Dr) / Dr; `p50_margin_km` / `p50_margin_pct` are returned separately.
  - Tie groups: EVs in the same tier whose relative P10 margins differ by less
    than TIE_MARGIN_REL (0.05 = 5% of required distance) share a `tie_group` id.
  - `rank_by`: optional on request; defaults to `"price"` when any candidate EV has a
    published ex-showroom price, otherwise `"energy"`. Also supports `"margin"`.
    Within Suitable, `"energy"` sorts by trip_energy_kwh ascending and `"price"` by
    ex-showroom price ascending (null last). Marginal and Not suitable keep their tiers.
  - If no EV is Suitable, mark the three closest by margin as `is_closest=True`.
  - Per-request and per-EV `data_quality` notes surface upstream API fallbacks
    and assumed EV physics specs (Cd, frontal area, usable battery).

Key constants (honest assumptions):
  ELECTRICITY_PRICE_INR_PER_KWH        Rs 8 per kWh (assumed public charging)
  PETROL_PRICE_INR_PER_L               Rs 100 per litre (approximate)
  PETROL_KM_PER_L                      15 km/l (assumed average petrol car)
  GRID_EMISSION_FACTOR_KG_CO2_PER_KWH  0.72 (CEA 2022 national grid average)
  PETROL_EMISSION_KG_CO2_PER_L         2.31 (combustion; IPCC standard)
  TIE_MARGIN_REL                       0.05 (5% of required distance)
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.core.ml.predict import QuantilePredictor
from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, SegmentData, simulate_energy
from app.core.simulator import range_km as phys_range_km
from app.models import EVModel, PredictionScan
from app.schemas import (
    CarbonComparison,
    DataQualityNote,
    EnergyTermBreakdown,
    EVRecommendResult,
    RangeQuantiles,
    RankBy,
    RecommendRequest,
    RecommendResponse,
)
from app.services.osrm_service import summarize_speed_profile
from app.services.route_service import get_full_route
from app.services.weather_service import compute_headwind_mps

logger = logging.getLogger(__name__)

# -- Honest assumption constants -----------------------------------------------
ELECTRICITY_PRICE_INR_PER_KWH    = 8.0    # Rs/kWh -- assumed public charging
PETROL_PRICE_INR_PER_L           = 100.0  # Rs/l  -- approximate
PETROL_KM_PER_L                  = 15.0   # km/l -- assumed average petrol car
GRID_EMISSION_KG_CO2_PER_KWH     = 0.72   # CEA 2022 national average
PETROL_EMISSION_KG_CO2_PER_L     = 2.31   # combustion (IPCC standard)

# Tie-group threshold: relative margin difference (5% of required distance)
TIE_MARGIN_REL = 0.05

# Calibrated config loaded from data/calibrated_params.json at import time.
def _load_calib_config() -> PhysicsConfig:
    """Load calibrated PhysicsConfig from JSON; fall back to defaults with a warning."""
    try:
        from app.core.validation import load_calibrated_config  # noqa: PLC0415
        return load_calibrated_config()
    except FileNotFoundError as exc:
        logger.warning(
            "calibrated_params.json not found (%s); using PhysicsConfig defaults. "
            "Run validation first.", exc
        )
        return PhysicsConfig()

_CALIBRATED_CONFIG: PhysicsConfig = _load_calib_config()

# Singleton ML predictor (loaded once per process)
_predictor: QuantilePredictor | None = None


def _get_predictor() -> QuantilePredictor:
    global _predictor
    if _predictor is None:
        _predictor = QuantilePredictor()
    return _predictor


def get_scan_provenance_snapshot() -> tuple[str, dict[str, float]]:
    """Return (model_version, calibrated_params_snapshot) for persisted scan history."""
    predictor = _get_predictor()
    if isinstance(predictor, QuantilePredictor) and predictor.is_ready:
        model_version = predictor.version or f"{predictor.ml_target}-unversioned"
    elif isinstance(predictor, QuantilePredictor) and predictor.is_loaded and predictor.is_stale:
        model_version = f"physics_fallback (stale:{predictor.version or 'unknown'})"
    else:
        model_version = "physics_fallback"

    calib_snapshot = {
        "p_aux_kw": float(_CALIBRATED_CONFIG.p_aux_kw),
        "eta_regen": float(_CALIBRATED_CONFIG.eta_regen),
        "crr": float(_CALIBRATED_CONFIG.crr),
        "eta_drive": float(_CALIBRATED_CONFIG.eta_drive),
    }
    return model_version, calib_snapshot


def _segments_from_route(
    gradient_segments: list,
    segment_speeds_kmh: list[float] | None = None,
) -> list[SegmentData]:
    """Convert route_service gradient_segments + optional segment speeds to SegmentData list."""
    result = []
    for idx, item in enumerate(gradient_segments):
        if isinstance(item, (list, tuple)):
            g, l = float(item[0]), float(item[1])
        else:
            g, l = float(item["gradient"]), float(item["length_m"])
        spd = (
            float(segment_speeds_kmh[idx])
            if segment_speeds_kmh and idx < len(segment_speeds_kmh) and segment_speeds_kmh[idx] is not None
            else None
        )
        result.append(SegmentData(gradient=g, length_m=l, speed_kmh=spd))
    return result


def _build_return_route_and_segments(
    route_info: dict,
    segments: list[SegmentData],
    req: Any,
) -> tuple[dict, list[SegmentData]]:
    """
    Build the return-leg route dictionary and segments for a round trip:
      - Swap elevation gain/loss and start/end elevation
      - Reverse segment order and negate every slope
      - Reverse route bearing (+180 deg) and recalculate headwind
    """
    return_segments = [
        SegmentData(gradient=-seg.gradient, length_m=seg.length_m, speed_kmh=seg.speed_kmh)
        for seg in reversed(segments)
    ]

    out_bearing = float(route_info.get("route_bearing_deg") or 0.0)
    ret_bearing = (out_bearing + 180.0) % 360.0

    # Resolve outward wind (request override takes precedence over weather API)
    w_spd, w_dir, out_headwind = _resolve_wind(route_info, req)
    if w_spd is not None and w_dir is not None:
        ret_headwind = compute_headwind_mps(w_spd, w_dir, ret_bearing)
    else:
        # Direct headwind without compass angle becomes an equal tailwind on return
        ret_headwind = round(-float(out_headwind), 3)

    ret_route = dict(route_info)
    ret_route["elevation_gain_m"] = route_info["elevation_loss_m"]
    ret_route["elevation_loss_m"] = route_info["elevation_gain_m"]
    out_start_elev = route_info.get("start_elevation_m", 0.0)
    out_end_elev = route_info.get("end_elevation_m", out_start_elev)
    ret_route["start_elevation_m"] = out_end_elev
    ret_route["end_elevation_m"] = out_start_elev
    ret_route["route_bearing_deg"] = round(ret_bearing, 1)
    ret_route["headwind_mps"] = ret_headwind
    if route_info.get("segment_speeds_kmh"):
        ret_route["segment_speeds_kmh"] = list(reversed(route_info["segment_speeds_kmh"]))

    # Clear user wind_direction_deg mismatch? Keep w_spd/w_dir so _resolve_wind recomputes
    # identically when w_dir is provided, or keep ret_headwind directly when w_dir is None.
    if w_dir is not None:
        ret_route["wind_speed_mps"] = w_spd
        ret_route["wind_direction_deg"] = w_dir
    else:
        ret_route["wind_speed_mps"] = w_spd
        ret_route["wind_direction_deg"] = None

    return ret_route, return_segments


def _resolve_wind(route_info: dict, req: Any) -> tuple[float | None, float | None, float]:
    """
    Resolve effective (wind_speed_mps, wind_direction_deg, headwind_mps),
    honouring optional user request wind inputs over weather API values.
    """
    req_spd = getattr(req, "wind_speed_mps", None)
    req_dir = getattr(req, "wind_direction_deg", None)
    bearing = float(route_info.get("route_bearing_deg") or 0.0)
    if req_spd is not None:
        w_spd = float(req_spd)
        w_dir = float(req_dir) if req_dir is not None else route_info.get("wind_direction_deg")
        return round(w_spd, 2), w_dir, compute_headwind_mps(w_spd, w_dir, bearing)

    w_spd_raw = route_info.get("wind_speed_mps")
    w_spd_val = float(w_spd_raw) if w_spd_raw is not None else None
    w_dir = route_info.get("wind_direction_deg")
    if route_info.get("headwind_mps") is not None:
        headwind = float(route_info["headwind_mps"])
    else:
        headwind = compute_headwind_mps(w_spd_val, w_dir, bearing)
    return w_spd_val, w_dir, headwind


def _route_speed_features(route_info: dict, avg_speed_kmh: float) -> dict[str, float]:
    """Extract road-class fractions and speed dispersion with safe fallbacks for old mocks."""
    if (
        "urban_fraction" in route_info
        and "mixed_fraction" in route_info
        and "highway_fraction" in route_info
        and "speed_std_kmh" in route_info
    ):
        return {
            "urban_fraction": float(route_info["urban_fraction"]),
            "mixed_fraction": float(route_info["mixed_fraction"]),
            "highway_fraction": float(route_info["highway_fraction"]),
            "speed_std_kmh": float(route_info["speed_std_kmh"]),
        }
    return summarize_speed_profile(route_info.get("segment_speeds_kmh") or [], default_speed_kmh=avg_speed_kmh)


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
    *,
    is_estimated: bool = False,
) -> Literal["Suitable", "Estimate only", "Marginal", "Not suitable"]:
    if p10_range >= required_km:
        return "Estimate only" if is_estimated else "Suitable"
    if p50_range >= required_km:
        return "Marginal"
    return "Not suitable"


def _verdict_detail(
    p10_range: float,
    required_km: float,
) -> Literal["needs_one_charge_stop"] | None:
    """
    Return 'needs_one_charge_stop' when a single full battery (conservative P10 leg)
    is below required_km, but one full charge stop (2 * P10 leg) covers required_km.
    """
    if p10_range < required_km and (2.0 * p10_range) >= required_km:
        return "needs_one_charge_stop"
    return None


TIER_ORDER = {"Suitable": 0, "Estimate only": 0, "Marginal": 1, "Not suitable": 2}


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


def build_ev_data_quality(ev_row: EVModel) -> tuple[list[str], DataQualityNote]:
    """Return human-readable warnings and structured data-quality summary for one EV."""
    ev_warnings: list[str] = []
    reasons: list[str] = []

    if ev_row.drag_coefficient_assumed:
        ev_warnings.append(f"Cd for {ev_row.model_name} is assumed (not published)")
        reasons.append("drag coefficient (Cd) assumed")
    if ev_row.frontal_area_assumed:
        ev_warnings.append(f"Frontal area for {ev_row.model_name} is assumed (not published)")
        reasons.append("frontal area assumed")
    if ev_row.usable_battery_assumed:
        ev_warnings.append(f"Usable battery for {ev_row.model_name} is assumed (0.95 × nominal)")
        reasons.append("usable battery assumed (0.95 × nominal)")

    if not reasons:
        dq = DataQualityNote(
            level="high",
            note="Key physics specs (Cd, frontal area, usable battery) are from published sources.",
            reasons=[],
        )
    elif len(reasons) >= 3:
        dq = DataQualityNote(
            level="low",
            note=f"Estimated specs for {ev_row.model_name}: {', '.join(reasons)}.",
            reasons=reasons,
        )
    else:
        dq = DataQualityNote(
            level="medium",
            note=f"Partially assumed specs for {ev_row.model_name}: {', '.join(reasons)}.",
            reasons=reasons,
        )
    return ev_warnings, dq


def build_request_data_quality(
    route_info: dict,
    ml_available: bool = True,
) -> DataQualityNote:
    """Return structured confidence / data-quality note for the request's route inputs."""
    reasons: list[str] = []
    if route_info.get("route_fallback"):
        reasons.append("OSRM routing unavailable (straight-line × 1.3 fallback used)")
    if route_info.get("elevation_fallback"):
        reasons.append("Open-Elevation unavailable (flat 0 m gradient fallback used)")
    if route_info.get("weather_fallback"):
        reasons.append("OpenWeatherMap unavailable (seasonal temperature fallback used)")
    if not ml_available:
        reasons.append("ML quantile models unavailable (±15% physics fallback used)")

    if not reasons:
        return DataQualityNote(
            level="high",
            note="Live OSRM route, elevation profile, and weather fetched with ML quantile band.",
            reasons=[],
        )
    level: Literal["high", "medium", "low"] = "medium" if len(reasons) == 1 else "low"
    return DataQualityNote(
        level=level,
        note=f"Fallbacks active ({len(reasons)}): {'; '.join(reasons)}.",
        reasons=reasons,
    )


def _predict_single_leg(
    predictor: QuantilePredictor,
    ev: EVSpecs,
    route_info: dict,
    segments: list[SegmentData],
    req: Any,
    luggage_kg: float,
    headwind_mps: float,
) -> Any:
    distance_km = route_info["distance_km"]
    gain_m = route_info["elevation_gain_m"]
    loss_m = route_info["elevation_loss_m"]
    mean_grad = ((gain_m + loss_m) / 2.0) / max(distance_km, 1.0)
    gain_per_km = gain_m / max(distance_km, 1.0)
    loss_per_km = loss_m / max(distance_km, 1.0)
    spd_feats = _route_speed_features(route_info, route_info["avg_speed_kmh"])
    return predictor.predict(
        ev=ev,
        distance_km=distance_km,
        mean_gradient_mpkm=mean_grad,
        elevation_gain_per_km=gain_per_km,
        elevation_loss_per_km=loss_per_km,
        avg_speed_kmh=route_info["avg_speed_kmh"],
        highway_fraction=spd_feats["highway_fraction"],
        temperature_c=route_info["temperature_c"],
        num_passengers=req.num_passengers,
        ac_on=req.ac_on,
        driving_style=req.driving_style,
        elevation_gain_m=gain_m,
        elevation_loss_m=loss_m,
        urban_fraction=spd_feats["urban_fraction"],
        mixed_fraction=spd_feats["mixed_fraction"],
        speed_std_kmh=spd_feats["speed_std_kmh"],
        headwind_mps=headwind_mps,
        luggage_kg=luggage_kg,
        segments=segments,
    )


def _predict_round_trip_evs_vectorised(
    evs: list[EVModel],
    route_info: dict,
    req: Any,
    segments: list[SegmentData],
) -> tuple[Sequence[float | None], Sequence[float | None], Sequence[float | None], bool, list[str]]:
    """
    Predict per-EV Wh/km quantiles across one way or both legs of a round trip.
    On round trips, runs outward and return legs separately (swapped elevation
    gain/loss, reversed negated slopes, recalculated headwind) and averages them.
    """
    out_p10s, out_p50s, out_p90s, out_ok, out_warns = _predict_all_evs_vectorised(
        evs, route_info, req, segments=segments
    )
    if not getattr(req, "round_trip", False):
        return out_p10s, out_p50s, out_p90s, out_ok, out_warns

    ret_route, ret_segs = _build_return_route_and_segments(route_info, segments, req)
    ret_req = req
    if getattr(req, "wind_speed_mps", None) is not None and getattr(req, "wind_direction_deg", None) is None:
        # Avoid _resolve_wind overriding return headwind with the outward scalar headwind
        class _RetReq:
            driving_style = req.driving_style
            num_passengers = req.num_passengers
            ac_on = req.ac_on
            round_trip = True
            luggage_kg = getattr(req, "luggage_kg", 0.0)
            wind_speed_mps = None
            wind_direction_deg = None

        ret_req = _RetReq()

    ret_p10s, ret_p50s, ret_p90s, ret_ok, ret_warns = _predict_all_evs_vectorised(
        evs, ret_route, ret_req, segments=ret_segs
    )

    def _avg_pair(a: float | None, b: float | None) -> float | None:
        if a is None or b is None:
            return None
        return round(0.5 * (a + b), 2)

    avg_p10s = [_avg_pair(a, b) for a, b in zip(out_p10s, ret_p10s)]
    avg_p50s = [_avg_pair(a, b) for a, b in zip(out_p50s, ret_p50s)]
    avg_p90s = [_avg_pair(a, b) for a, b in zip(out_p90s, ret_p90s)]
    warns = list(dict.fromkeys([*out_warns, *ret_warns]))
    return avg_p10s, avg_p50s, avg_p90s, (out_ok and ret_ok), warns


def _evaluate_ev(
    ev_row: EVModel,
    segments: list[SegmentData],
    route_info: dict,
    req: Any,
    required_km: float,
    trip_distance_km: float,
    warnings_out: list[str],
    # Pre-computed ML predictions (Phase 5 vectorised path)
    ml_p10: float | None = None,
    ml_p50: float | None = None,
    ml_p90: float | None = None,
) -> EVRecommendResult:
    """Run physics + ML for one EV (separate outward/return legs when round_trip=True)."""
    usable = ev_row.usable_battery_kwh or ev_row.battery_capacity_kwh * 0.95
    ev = EVSpecs(
        battery_capacity_kwh=ev_row.battery_capacity_kwh,
        usable_battery_kwh=usable,
        kerb_weight_kg=ev_row.kerb_weight_kg,
        drag_coefficient=ev_row.drag_coefficient,
        frontal_area_m2=ev_row.frontal_area_m2,
        motor_power_kw=ev_row.motor_power_kw,
    )

    is_round_trip = bool(getattr(req, "round_trip", False))
    luggage_kg = float(getattr(req, "luggage_kg", 0.0) or 0.0)
    _, out_w_dir, out_headwind_mps = _resolve_wind(route_info, req)
    out_cfg = replace(_CALIBRATED_CONFIG, v_wind_mps=out_headwind_mps)
    out_phys = simulate_energy(
        ev=ev,
        segments=segments,
        avg_speed_kmh=route_info["avg_speed_kmh"],
        temperature_c=route_info["temperature_c"],
        driving_style=req.driving_style,
        num_passengers=req.num_passengers,
        ac_on=req.ac_on,
        altitude_m=route_info.get("start_elevation_m", 0.0),
        luggage_kg=luggage_kg,
        config=out_cfg,
    )

    ret_route: dict | None = None
    ret_segs: list[SegmentData] | None = None
    ret_headwind_mps = -out_headwind_mps

    if is_round_trip:
        ret_route, ret_segs = _build_return_route_and_segments(route_info, segments, req)
        ret_headwind_mps = (
            float(ret_route["headwind_mps"])
            if out_w_dir is not None or getattr(req, "wind_speed_mps", None) is None
            else round(-out_headwind_mps, 3)
        )
        ret_cfg = replace(_CALIBRATED_CONFIG, v_wind_mps=ret_headwind_mps)
        ret_phys = simulate_energy(
            ev=ev,
            segments=ret_segs,
            avg_speed_kmh=ret_route["avg_speed_kmh"],
            temperature_c=ret_route["temperature_c"],
            driving_style=req.driving_style,
            num_passengers=req.num_passengers,
            ac_on=req.ac_on,
            altitude_m=ret_route.get("start_elevation_m", 0.0),
            luggage_kg=luggage_kg,
            config=ret_cfg,
        )
        breakdown = EnergyTermBreakdown(
            aero_wh_per_km=round(0.5 * (out_phys.aero_wh_per_km + ret_phys.aero_wh_per_km), 2),
            rolling_wh_per_km=round(0.5 * (out_phys.rolling_wh_per_km + ret_phys.rolling_wh_per_km), 2),
            gradient_wh_per_km=round(0.5 * (out_phys.gradient_wh_per_km + ret_phys.gradient_wh_per_km), 2),
            inertia_wh_per_km=round(0.5 * (out_phys.inertia_wh_per_km + ret_phys.inertia_wh_per_km), 2),
            regen_wh_per_km=round(0.5 * (out_phys.regen_wh_per_km + ret_phys.regen_wh_per_km), 2),
            auxiliary_wh_per_km=round(0.5 * (out_phys.auxiliary_wh_per_km + ret_phys.auxiliary_wh_per_km), 2),
            hvac_wh_per_km=round(0.5 * (out_phys.hvac_wh_per_km + ret_phys.hvac_wh_per_km), 2),
            total_wh_per_km=round(0.5 * (out_phys.total_wh_per_km + ret_phys.total_wh_per_km), 2),
        )
        wh_per_km = breakdown.total_wh_per_km
        leg_km = trip_distance_km / 2.0
        trip_energy_kwh = round((out_phys.total_wh_per_km * leg_km + ret_phys.total_wh_per_km * leg_km) / 1000.0, 3)
    else:
        breakdown = EnergyTermBreakdown(
            aero_wh_per_km=out_phys.aero_wh_per_km,
            rolling_wh_per_km=out_phys.rolling_wh_per_km,
            gradient_wh_per_km=out_phys.gradient_wh_per_km,
            inertia_wh_per_km=out_phys.inertia_wh_per_km,
            regen_wh_per_km=out_phys.regen_wh_per_km,
            auxiliary_wh_per_km=out_phys.auxiliary_wh_per_km,
            hvac_wh_per_km=out_phys.hvac_wh_per_km,
            total_wh_per_km=out_phys.total_wh_per_km,
        )
        wh_per_km = out_phys.total_wh_per_km
        trip_energy_kwh = round(wh_per_km * trip_distance_km / 1000.0, 3)

    # ── ML quantile predictor (vectorised results passed in) ──────────────────
    if ml_p10 is None or ml_p50 is None or ml_p90 is None:
        predictor = _get_predictor()
        out_pred = _predict_single_leg(
            predictor, ev, route_info, segments, req, luggage_kg, out_headwind_mps
        )
        for w in out_pred.warnings:
            if w not in warnings_out:
                warnings_out.append(w)
        if is_round_trip and ret_route is not None and ret_segs is not None:
            ret_pred = _predict_single_leg(
                predictor, ev, ret_route, ret_segs, req, luggage_kg, ret_headwind_mps
            )
            for w in ret_pred.warnings:
                if w not in warnings_out:
                    warnings_out.append(w)
            ml_p10 = 0.5 * (out_pred.p10_wh_per_km + ret_pred.p10_wh_per_km)
            ml_p50 = 0.5 * (out_pred.p50_wh_per_km + ret_pred.p50_wh_per_km)
            ml_p90 = 0.5 * (out_pred.p90_wh_per_km + ret_pred.p90_wh_per_km)
        else:
            ml_p10 = out_pred.p10_wh_per_km
            ml_p50 = out_pred.p50_wh_per_km
            ml_p90 = out_pred.p90_wh_per_km

    # ── Range bands ───────────────────────────────────────────────────────────
    # ML gives Wh/km quantiles; higher Wh/km = worse (less range)
    # p10_wh_per_km → optimistic range (p90 range)
    # p90_wh_per_km → conservative range (p10 range)
    p10_range = phys_range_km(ev, ml_p90)   # conservative
    p50_range = phys_range_km(ev, ml_p50)   # expected
    p90_range = phys_range_km(ev, ml_p10)   # optimistic

    is_estimated = bool(route_info.get("route_fallback") or route_info.get("elevation_fallback"))
    verd = _verdict(p10_range, p50_range, required_km, is_estimated=is_estimated)
    verd_detail = _verdict_detail(p10_range, required_km)
    denom_km = max(required_km, 1.0)
    # Paper margin: M = (R10 - Dr) / Dr from conservative P10 range
    p10_margin_km  = round(p10_range - required_km, 1)
    p10_margin_pct = round((p10_range - required_km) / denom_km * 100.0, 1)
    p50_margin_km  = round(p50_range - required_km, 1)
    p50_margin_pct = round((p50_range - required_km) / denom_km * 100.0, 1)

    # ── Cost ──────────────────────────────────────────────────────────────────
    trip_cost_inr = round(trip_energy_kwh * ELECTRICITY_PRICE_INR_PER_KWH, 2)

    ev_warnings, ev_data_quality = build_ev_data_quality(ev_row)

    return EVRecommendResult(
        ev_model_id=ev_row.id,
        model_name=ev_row.model_name,
        variant=ev_row.variant,
        body_type=ev_row.body_type,
        ex_showroom_price_lakh=ev_row.ex_showroom_price_lakh,
        price_date=ev_row.price_date,
        price_source_url=ev_row.price_source_url,
        price_assumed=ev_row.price_assumed,
        claimed_range_km=ev_row.claimed_range_km,
        claimed_cycle=ev_row.claimed_cycle,
        spec_source_url=ev_row.spec_source_url,
        verified=bool(ev_row.verified),
        predicted_range=RangeQuantiles(
            p10=round(p10_range, 1),
            p50=round(p50_range, 1),
            p90=round(p90_range, 1),
        ),
        verdict=verd,
        verdict_detail=verd_detail,
        range_margin_km=p10_margin_km,
        range_margin_pct=p10_margin_pct,
        p50_margin_km=p50_margin_km,
        p50_margin_pct=p50_margin_pct,
        trip_energy_kwh=trip_energy_kwh,
        energy_wh_per_km=round(wh_per_km, 2),
        trip_cost_inr=trip_cost_inr,
        energy_breakdown=breakdown,
        carbon=_carbon(trip_energy_kwh, trip_distance_km),
        warnings=ev_warnings,
        data_quality=ev_data_quality,
    )


# ── Phase 5: Vectorised ML prediction ─────────────────────────────────────────

def _predict_all_evs_vectorised(
    evs: list[EVModel],
    route_info: dict,
    req: Any,
    segments: list[SegmentData] | None = None,
) -> tuple[Sequence[float | None], Sequence[float | None], Sequence[float | None], bool, list[str]]:
    """
    Predict p10/p50/p90 Wh/km for ALL evs in a single vectorised call per model
    via QuantilePredictor.predict_batch (supports energy, ratio, conformal).
    Returns (p10s, p50s, p90s, ml_available, warnings).
    """
    predictor = _get_predictor()

    if not isinstance(predictor, QuantilePredictor):
        return (
            [None] * len(evs),
            [None] * len(evs),
            [None] * len(evs),
            False, [],
        )

    if not predictor.is_ready:
        warn = predictor._load_error or "ML model unavailable; using physics fallback."
        return (
            [None] * len(evs),
            [None] * len(evs),
            [None] * len(evs),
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
    spd_feats = _route_speed_features(route_info, route_info["avg_speed_kmh"])
    _, _, headwind_mps = _resolve_wind(route_info, req)
    luggage_kg = float(getattr(req, "luggage_kg", 0.0) or 0.0)
    segs = segments if segments is not None else _segments_from_route(
        route_info.get("gradient_segments", []), route_info.get("segment_speeds_kmh")
    )

    t0 = time.monotonic()
    p10s, p50s, p90s, _src, warnings = predictor.predict_batch(
        evs=ev_specs_list,
        distance_km=distance_km,
        mean_gradient_mpkm=mean_grad,
        elevation_gain_per_km=gain_per_km,
        elevation_loss_per_km=loss_per_km,
        avg_speed_kmh=route_info["avg_speed_kmh"],
        highway_fraction=spd_feats["highway_fraction"],
        temperature_c=route_info["temperature_c"],
        num_passengers=req.num_passengers,
        ac_on=req.ac_on,
        driving_style=req.driving_style,
        elevation_gain_m=gain_m,
        elevation_loss_m=loss_m,
        urban_fraction=spd_feats["urban_fraction"],
        mixed_fraction=spd_feats["mixed_fraction"],
        speed_std_kmh=spd_feats["speed_std_kmh"],
        headwind_mps=headwind_mps,
        luggage_kg=luggage_kg,
        segments=segs,
    )
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    logger.info(
        "Phase 5 vectorised ML predict: %d EVs in %.2f ms (%.2f ms/EV; single predict() per quantile model)",
        len(evs), elapsed_ms, elapsed_ms / max(len(evs), 1),
    )

    return p10s, p50s, p90s, True, warnings


# ── Phase 1 / Phase 6: Tie-group assignment and sorting ───────────────────────

def _assign_tie_groups(
    results: list[EVRecommendResult],
    required_km: float | None = None,
) -> list[EVRecommendResult]:
    """
    Group EVs whose P10 relative margins differ by < TIE_MARGIN_REL (0.05 = 5% of
    required distance).  Assign sequential tie_group id (0-based) within each tier.
    """
    if not results:
        return results

    # Sort by tier, then P10 margin descending
    results = sorted(
        results,
        key=lambda r: (TIER_ORDER[r.verdict], -r.range_margin_km, -r.range_margin_pct),
    )

    def _rel_margin(res: EVRecommendResult) -> float:
        if required_km is not None and required_km > 0:
            return res.range_margin_km / required_km
        return res.range_margin_pct / 100.0

    group_id = 0
    anchor = results[0]
    anchor_rel = _rel_margin(anchor)
    results[0] = anchor.model_copy(update={"tie_group": group_id})

    for i in range(1, len(results)):
        curr = results[i]
        curr_rel = _rel_margin(curr)
        # New tier or relative margin difference >= TIE_MARGIN_REL starts a new group
        if curr.verdict != anchor.verdict or abs(curr_rel - anchor_rel) >= TIE_MARGIN_REL:
            group_id += 1
            anchor = curr
            anchor_rel = curr_rel
        results[i] = curr.model_copy(update={"tie_group": group_id})

    return results


def _sort_with_tiebreak(
    results: list[EVRecommendResult],
    rank_by: RankBy = "margin",
) -> list[EVRecommendResult]:
    """
    Sort by suitability tier (Suitable -> Marginal -> Not suitable), then:
      - rank_by == "margin": tie_group, trip_energy_kwh asc, price asc (null last)
      - rank_by == "energy": within Suitable -> trip_energy_kwh asc (tie-break margin desc, price asc);
        Marginal / Not suitable keep tier ordering by margin/tiebreak.
      - rank_by == "price": within Suitable -> ex_showroom_price_lakh asc (null last, then energy asc);
        Marginal / Not suitable keep tier ordering by margin/tiebreak.
    """
    def sort_key(r: EVRecommendResult):
        tier = TIER_ORDER[r.verdict]
        price_missing = r.ex_showroom_price_lakh is None
        price = r.ex_showroom_price_lakh if r.ex_showroom_price_lakh is not None else float("inf")
        if r.verdict in ("Suitable", "Estimate only") and rank_by == "energy":
            return (tier, 0, r.trip_energy_kwh, -r.range_margin_km, price, r.model_name)
        if r.verdict in ("Suitable", "Estimate only") and rank_by == "price":
            return (tier, 0, int(price_missing), price, r.trip_energy_kwh, -r.range_margin_km, r.model_name)
        return (
            tier,
            1,
            r.tie_group if r.tie_group is not None else 0,
            r.trip_energy_kwh,
            price,
            r.model_name,
        )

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
    session_id: str | None = None,
) -> RecommendResponse:
    """
    Full recommendation pipeline (sync).

    route_info may be pre-fetched by the async route handler (which awaited
    the external I/O).  If None, it is fetched synchronously (fallback for tests).

    Returns a RecommendResponse with all EVs sorted by suitability tier then
    ranking mode (`rank_by`: margin, energy, or price) and tie-breaking rules.
    Never raises — fallbacks are surfaced as warnings + data_quality notes.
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

    segments = _segments_from_route(
        route_info["gradient_segments"], route_info.get("segment_speeds_kmh")
    )
    wind_speed_mps, wind_direction_deg, headwind_mps = _resolve_wind(route_info, req)

    # ── 2. Filter EV catalogue ────────────────────────────────────────────────
    q = db.query(EVModel)
    if req.body_type:
        q = q.filter(EVModel.body_type == req.body_type)
    evs = q.order_by(EVModel.model_name).all()

    candidate_count_before_seats = len(evs)
    evs = [ev for ev in evs if ev.seats >= req.num_passengers]
    seats_excluded = candidate_count_before_seats - len(evs)
    if seats_excluded > 0:
        if evs:
            fallback_warnings.append(
                f"{seats_excluded} EV(s) excluded because they have fewer than "
                f"{req.num_passengers} seats (including the driver)."
            )
        else:
            fallback_warnings.append(
                f"No EVs have enough seats for {req.num_passengers} people "
                "(including the driver). Try lowering the passenger count."
            )

    candidate_count_before_price = len(evs)

    null_price_excluded = 0
    price_filter_active = req.price_min_lakh is not None or req.price_max_lakh is not None
    if price_filter_active:
        filtered = []
        for ev in evs:
            if ev.ex_showroom_price_lakh is None:
                null_price_excluded += 1
                continue
            if req.price_min_lakh is not None and ev.ex_showroom_price_lakh < req.price_min_lakh:
                continue
            if req.price_max_lakh is not None and ev.ex_showroom_price_lakh > req.price_max_lakh:
                continue
            filtered.append(ev)
        if candidate_count_before_price > 0 and null_price_excluded == candidate_count_before_price:
            fallback_warnings.append(
                "Price filter could not be applied because ex-showroom prices are not yet "
                f"published for any matching EV. Showing all {candidate_count_before_price} "
                "EV(s) without price filtering."
            )
        else:
            evs = filtered
            if null_price_excluded:
                fallback_warnings.append(
                    f"{null_price_excluded} EV(s) excluded from price filter "
                    f"because ex-showroom price is not yet published."
                )

    # ── 3. Phase 5: Vectorised ML prediction (separate legs on round trip) ──
    ml_p10s, ml_p50s, ml_p90s, ml_available, ml_warns = _predict_round_trip_evs_vectorised(
        evs, route_info, req, segments=segments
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
        if not (seats_excluded > 0 and candidate_count_before_price == 0):
            fallback_warnings.append("No EVs match the given filters.")

    # ── 5. Assign tie groups then sort ────────────────────────────────────────
    has_published_price = any(r.ex_showroom_price_lakh is not None for r in results)
    if req.rank_by == "price" and results and not has_published_price:
        fallback_warnings.append(
            "Ranking by price was requested, but ex-showroom prices are not yet "
            "published for any matching EV; ordering fell back to energy use."
        )
    effective_rank_by: RankBy = req.rank_by or ("price" if has_published_price else "energy")
    results = _assign_tie_groups(results, required_km=required_km)
    results = _sort_with_tiebreak(results, rank_by=effective_rank_by)

    # ── 6. Counts and closest EVs ─────────────────────────────────────────────
    feasible_count = sum(1 for r in results if r.verdict == "Suitable")
    estimate_only_count = sum(1 for r in results if r.verdict == "Estimate only")
    marginal_count = sum(1 for r in results if r.verdict == "Marginal")

    if estimate_only_count > 0:
        fallback_warnings.append(
            "Route or elevation data is unavailable, so qualifying EVs are marked "
            "'Estimate only' rather than confirmed Suitable."
        )

    has_suitable = feasible_count > 0
    if not has_suitable and estimate_only_count == 0 and results:
        fallback_warnings.append(
            "No EV is Suitable for this trip. "
            "The three closest options are marked below."
        )
        results = _mark_closest(results, n=3)

    # ── 7. Persist full scan output for shareable /results/:scanId ───────────
    model_version, calib_snapshot = get_scan_provenance_snapshot()
    route_profile = route_info.get("profile", [])[:200]
    waypoints = route_info.get("waypoints", [])[:200]
    req_data_quality = build_request_data_quality(route_info, ml_available=ml_available or not ev_ml_warns)

    scan = PredictionScan(
        session_id=session_id,
        input_json=json.dumps(req.model_dump()),
        output_json="{}",
        model_version=model_version,
        calibrated_params_json=json.dumps(calib_snapshot),
    )
    db.add(scan)
    db.flush()

    response = RecommendResponse(
        scan_id=scan.id,
        trip_distance_km=round(trip_distance_km, 2),
        route_distance_km=round(distance_km, 2),
        temperature_c=round(route_info["temperature_c"], 1),
        wind_speed_mps=wind_speed_mps,
        wind_direction_deg=wind_direction_deg,
        headwind_mps=headwind_mps,
        elevation_gain_m=round(route_info["elevation_gain_m"], 1),
        elevation_loss_m=round(route_info["elevation_loss_m"], 1),
        required_km=required_km,
        rank_by=effective_rank_by,
        round_trip=req.round_trip,
        feasible_count=feasible_count,
        marginal_count=marginal_count,
        recommendations=results,
        route_profile=route_profile,
        waypoints=waypoints,
        fallback_warnings=fallback_warnings,
        data_quality=req_data_quality,
    )
    stored_output = response.model_dump()
    stored_output["top_verdict"] = results[0].verdict if results else None
    scan.output_json = json.dumps(stored_output)
    db.commit()
    db.refresh(scan)

    return response
