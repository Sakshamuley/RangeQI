"""SQLAlchemy ORM models for RangeIQ."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all RangeIQ SQLAlchemy models."""


# Allowed values (enforced in seed loader, not as DB constraints)
BODY_TYPES = ("hatchback", "sedan", "compact_suv", "suv", "mpv")
CLAIMED_CYCLES = ("ARAI", "MIDC", "WLTP")


class EVModel(Base):
    """
    Real-world EV specifications sold in India.

    Physics specs (kerb_weight_kg, drag_coefficient, frontal_area_m2, motor_power_kw)
    are mandatory for the route energy model and may never be NULL.  All other
    assumed flags default to True; set to False only when the value comes from an
    official published source that can be independently verified.
    """

    __tablename__ = "ev_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Identity
    model_name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    variant: Mapped[str | None] = mapped_column(String(80), nullable=True)  # e.g. "Long Range", "AWD"
    body_type: Mapped[str] = mapped_column(String(20), nullable=False)        # hatchback|sedan|compact_suv|suv|mpv
    seats: Mapped[int] = mapped_column(Integer, nullable=False)

    # ── Pricing ──────────────────────────────────────────────────────────────
    # NULL when the ex-showroom price has not been sourced to a verifiable URL.
    # NULL-price EVs are excluded from price-range filtering with a visible warning.
    ex_showroom_price_lakh: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_date: Mapped[str | None] = mapped_column(String(20), nullable=True)        # YYYY-MM format
    price_source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    price_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # ── Range claim ──────────────────────────────────────────────────────────
    claimed_range_km: Mapped[float] = mapped_column(Float, nullable=False)
    claimed_cycle: Mapped[str] = mapped_column(String(10), nullable=False)    # ARAI|MIDC|WLTP
    spec_source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # ── Battery ───────────────────────────────────────────────────────────────
    battery_capacity_kwh: Mapped[float] = mapped_column(Float, nullable=False)  # nominal (gross) kWh
    # usable_battery_kwh: NULL means loader applied 0.95 × nominal (assumed).
    usable_battery_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    usable_battery_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # ── Mandatory physics specs ───────────────────────────────────────────────
    kerb_weight_kg: Mapped[float] = mapped_column(Float, nullable=False)

    drag_coefficient: Mapped[float] = mapped_column(Float, nullable=False)
    drag_coefficient_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    frontal_area_m2: Mapped[float] = mapped_column(Float, nullable=False)
    frontal_area_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    motor_power_kw: Mapped[float] = mapped_column(Float, nullable=False)

    # Drivetrain and regen efficiencies are parameters in the physics config;
    # these flags indicate that the default config values are assumed for this EV.
    drivetrain_eff_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    regen_eff_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ApiCache(Base):
    """
    Key-value cache for external API responses (OSRM, Open-Elevation, weather).
    Keyed by a deterministic hash of the request parameters.
    """

    __tablename__ = "api_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    json_data: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)


class PredictionScan(Base):
    """Persisted prediction for history / GET /api/scan/{id}."""

    __tablename__ = "prediction_scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ev_model_ids: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON array of int; NULL for /recommend
    input_json: Mapped[str] = mapped_column(Text, nullable=False)
    output_json: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(120), nullable=True)
    calibrated_params_json: Mapped[str | None] = mapped_column(Text, nullable=True)
