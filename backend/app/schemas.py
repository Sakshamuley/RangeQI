"""Pydantic request/response schemas for RangeIQ."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

DrivingStyle = Literal["aggressive", "normal", "calm"]
BodyType = Literal["hatchback", "sedan", "compact_suv", "suv", "mpv"]
RankBy = Literal["margin", "energy", "price"]
DataQualityLevel = Literal["high", "medium", "low"]


# ── Input schemas ─────────────────────────────────────────────────────────────

class RouteCoords(BaseModel):
    """Source and destination as decimal-degree coordinates."""
    start_lat: float = Field(..., ge=-90.0, le=90.0)
    start_lon: float = Field(..., ge=-180.0, le=180.0)
    end_lat: float = Field(..., ge=-90.0, le=90.0)
    end_lon: float = Field(..., ge=-180.0, le=180.0)


class PredictRequest(BaseModel):
    """
    POST /api/predict — check a specific EV model against a route.
    At least one of daily_distance_km or route must be provided.
    """
    ev_model_ids: list[int] = Field(..., min_length=1)
    daily_distance_km: float | None = Field(None, gt=0)
    route: RouteCoords | None = None
    driving_style: DrivingStyle = "normal"
    num_passengers: int = Field(1, ge=1, le=7)
    ac_on: bool = True
    reserve_pct: float = Field(10.0, ge=5.0, le=20.0)
    round_trip: bool = False
    luggage_kg: float = Field(0.0, ge=0.0, le=300.0)
    wind_speed_mps: float | None = Field(None, ge=0.0, le=50.0)
    wind_direction_deg: float | None = Field(None, ge=0.0, le=360.0)

    @model_validator(mode="after")
    def require_distance_or_route(self) -> PredictRequest:
        if self.daily_distance_km is None and self.route is None:
            raise ValueError("Provide daily_distance_km or route coordinates")
        return self


class RecommendRequest(BaseModel):
    """
    POST /api/recommend — find ranked EVs for a route within a price/body-type filter.
    The user does NOT pick an EV model; the system shortlists and ranks them.
    When `rank_by` is omitted (None), the backend defaults to "price" if any
    candidate EV has a published ex-showroom price, otherwise "energy".
    """
    route: RouteCoords
    price_min_lakh: float | None = Field(None, ge=0)
    price_max_lakh: float | None = Field(None, ge=0)
    body_type: BodyType | None = None
    rank_by: RankBy | None = None
    # Advanced (optional)
    driving_style: DrivingStyle = "normal"
    num_passengers: int = Field(1, ge=1, le=7)
    ac_on: bool = True
    reserve_pct: float = Field(10.0, ge=5.0, le=20.0)
    round_trip: bool = False
    luggage_kg: float = Field(0.0, ge=0.0, le=300.0)
    wind_speed_mps: float | None = Field(None, ge=0.0, le=50.0)
    wind_direction_deg: float | None = Field(None, ge=0.0, le=360.0)


# ── Output schemas ────────────────────────────────────────────────────────────

class RangeQuantiles(BaseModel):
    """p10 = conservative, p50 = expected, p90 = optimistic."""
    p10: float
    p50: float
    p90: float


class EnergyTermBreakdown(BaseModel):
    """Per-term energy in Wh/km, summed over the trip."""
    aero_wh_per_km: float
    rolling_wh_per_km: float
    gradient_wh_per_km: float
    inertia_wh_per_km: float
    regen_wh_per_km: float        # negative = energy returned
    auxiliary_wh_per_km: float
    hvac_wh_per_km: float
    total_wh_per_km: float


class DataQualityNote(BaseModel):
    """Confidence / data-quality summary for upstream API fallbacks or assumed EV specs."""
    level: DataQualityLevel
    note: str
    reasons: list[str] = []


class SuitabilityResult(BaseModel):
    """
    Verdict logic:
      required_km = trip_distance × (2 if round_trip else 1) × (1 + reserve_pct/100)
      Suitable     if p10_range >= required_km
      Marginal     if p50_range >= required_km > p10_range
      Not suitable if p50_range < required_km
      M = (R10 - Dr) / Dr (conservative P10 margin)
    """
    verdict: Literal["Suitable", "Marginal", "Not suitable"]
    required_km: float
    p10_range_km: float
    p50_range_km: float
    range_margin_km: float          # p10_range - required_km
    range_margin_pct: float         # (p10_range - required_km) / required_km * 100
    p50_margin_km: float | None = None


class CarbonComparison(BaseModel):
    """Illustrative CO₂ and cost comparison (label 'illustrative' in UI)."""
    ev_co2_kg: float
    petrol_co2_kg: float
    co2_saved_kg: float
    ev_cost_inr: float
    petrol_cost_inr: float
    cost_saved_inr: float
    trip_distance_km: float
    trip_energy_kwh: float
    label: str = "illustrative"


class EVRecommendResult(BaseModel):
    """Single EV entry in the recommendation response."""
    ev_model_id: int
    model_name: str
    variant: str | None = None
    body_type: str
    ex_showroom_price_lakh: float | None = None
    price_date: str | None = None
    price_source_url: str | None = None
    price_assumed: bool
    claimed_range_km: float
    claimed_cycle: str
    spec_source_url: str | None = None
    verified: bool = False
    predicted_range: RangeQuantiles
    verdict: Literal["Suitable", "Marginal", "Not suitable"]
    verdict_detail: Literal["needs_one_charge_stop"] | None = None
    range_margin_km: float          # P10 conservative margin: R10 - Dr
    range_margin_pct: float         # P10 relative margin (%): (R10 - Dr) / Dr * 100
    p50_margin_km: float | None = None   # P50 expected margin: R50 - Dr
    p50_margin_pct: float | None = None  # P50 relative margin (%): (R50 - Dr) / Dr * 100
    trip_energy_kwh: float
    energy_wh_per_km: float
    trip_cost_inr: float
    energy_breakdown: EnergyTermBreakdown
    carbon: CarbonComparison
    tie_group: int | None = None   # EVs with P10 relative margins within 0.05 (5pp) share a group
    is_closest: bool = False          # True when no EV is Suitable and this is one of the 3 closest
    warnings: list[str] = []
    data_quality: DataQualityNote | None = None


class RecommendResponse(BaseModel):
    scan_id: int
    trip_distance_km: float
    route_distance_km: float          # road distance (from OSRM)
    temperature_c: float
    wind_speed_mps: float | None = None
    wind_direction_deg: float | None = None
    headwind_mps: float = 0.0
    elevation_gain_m: float
    elevation_loss_m: float
    required_km: float
    rank_by: RankBy = "margin"
    round_trip: bool = False
    feasible_count: int
    marginal_count: int = 0
    recommendations: list[EVRecommendResult]
    route_profile: list[dict] = []
    waypoints: list[dict] = []
    fallback_warnings: list[str] = []
    data_quality: DataQualityNote | None = None


class EVPredictionResult(BaseModel):
    """Result for POST /api/predict (single-model mode)."""
    ev_model_id: int
    model_name: str
    claimed_range_km: float
    predicted_range: RangeQuantiles
    verdict: Literal["Suitable", "Marginal", "Not suitable"]
    range_margin_km: float          # P10 conservative margin: R10 - Dr
    range_margin_pct: float | None = None
    p50_margin_km: float | None = None
    p50_margin_pct: float | None = None
    trip_energy_kwh: float
    energy_breakdown: EnergyTermBreakdown
    carbon: CarbonComparison
    warnings: list[str] = []
    data_quality: DataQualityNote | None = None


class PredictResponse(BaseModel):
    scan_id: int
    trip_distance_km: float
    temperature_c: float
    elevation_gain_m: float
    elevation_loss_m: float
    required_km: float
    predictions: list[EVPredictionResult]
    route_profile: list[dict] = []
    api_warnings: list[str] = []
    data_quality: DataQualityNote | None = None


# ── EV model read schema ──────────────────────────────────────────────────────

class EVModelOut(BaseModel):
    id: int
    model_name: str
    variant: str | None = None
    body_type: str
    seats: int
    ex_showroom_price_lakh: float | None = None
    price_date: str | None = None
    price_source_url: str | None = None
    price_assumed: bool
    claimed_range_km: float
    claimed_cycle: str
    spec_source_url: str | None = None
    verified: bool = False
    battery_capacity_kwh: float
    usable_battery_kwh: float | None = None
    usable_battery_assumed: bool
    kerb_weight_kg: float
    drag_coefficient: float
    drag_coefficient_assumed: bool
    frontal_area_m2: float
    frontal_area_assumed: bool
    motor_power_kw: float
    drivetrain_eff_assumed: bool
    regen_eff_assumed: bool

    model_config = {"from_attributes": True}
