"""Compatibility re-export shim for app.core.simulator."""
from __future__ import annotations

from app.core.simulator import (
    R_AIR,
    STYLE_ACCEL_FACTOR,
    STYLE_SPEED_FACTOR,
    DrivingStyle,
    EnergyBreakdown,
    EVSpecs,
    G,
    SegmentData,
    _road_class,
    _stops_per_km,
    air_density_kg_m3,
    hvac_power_kw,
    range_km,
    segments_from_elevation_totals,
    simulate_energy,
    simulate_energy_simple,
)

__all__ = [
    "DrivingStyle",
    "EVSpecs",
    "EnergyBreakdown",
    "G",
    "R_AIR",
    "STYLE_ACCEL_FACTOR",
    "STYLE_SPEED_FACTOR",
    "SegmentData",
    "_road_class",
    "_stops_per_km",
    "air_density_kg_m3",
    "hvac_power_kw",
    "range_km",
    "segments_from_elevation_totals",
    "simulate_energy",
    "simulate_energy_simple",
]
