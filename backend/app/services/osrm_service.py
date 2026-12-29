"""
OSRM route service.

Fetches real road geometry, road distance and duration from the OSRM
routing engine.  The default endpoint is the public demo instance at
router.project-osrm.org; set OSRM_BASE_URL in the environment to point
at a self-hosted instance.

Reference: OSRM HTTP API v5 — http://project-osrm.org/docs/v5.24.0/api/
Geometry is GeoJSON LineString with [lon, lat] coordinate order.
"""

from __future__ import annotations

import logging
import math
import os
from typing import Any

import httpx

from app.services.resilience import OSRM_TIMEOUT, call_with_retry, safe_error_summary

logger = logging.getLogger(__name__)

OSRM_BASE_URL = os.getenv(
    "OSRM_BASE_URL",
    "http://router.project-osrm.org/route/v1/driving",
)

# Every ~500 m along the road a waypoint is placed for elevation sampling.
# Phase 3 uses these waypoints as physics-model segments.
SEGMENT_LENGTH_M: float = 500.0

# Detour factor applied when OSRM is unavailable and straight-line distance is used.
ROAD_DETOUR_FACTOR: float = 1.3


# ── Pure geometry helpers ─────────────────────────────────────────────────────

def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(max(0.0, a)))


def interpolate_polyline(
    coords: list[list[float]],
    segment_m: float = SEGMENT_LENGTH_M,
) -> list[dict[str, float]]:
    """
    Resample a GeoJSON polyline (list of [lon, lat] pairs) to waypoints
    spaced approximately segment_m metres apart.

    Always includes the first and last coordinate.
    Returns a list of {"lat": float, "lon": float} dicts.
    """
    if not coords:
        return []

    result: list[dict[str, float]] = [{"lat": coords[0][1], "lon": coords[0][0]}]
    if len(coords) == 1:
        return result

    accumulated = 0.0  # metres accumulated since last sample point

    for i in range(1, len(coords)):
        prev_lon, prev_lat = coords[i - 1]
        curr_lon, curr_lat = coords[i]
        edge_dist = haversine_m(prev_lat, prev_lon, curr_lat, curr_lon)

        if edge_dist == 0.0:
            continue

        # Walk along this edge, placing sample points every segment_m metres.
        t = 0.0  # fractional position along edge [0, 1]
        while True:
            needed = segment_m - accumulated
            remaining = edge_dist * (1.0 - t)
            if remaining < needed:
                accumulated += remaining
                break
            # Place one more waypoint
            t += needed / edge_dist
            accumulated = 0.0
            result.append({
                "lat": prev_lat + t * (curr_lat - prev_lat),
                "lon": prev_lon + t * (curr_lon - prev_lon),
            })

    # Always append last coord if not already there
    last = {"lat": coords[-1][1], "lon": coords[-1][0]}
    tail = result[-1]
    if abs(tail["lat"] - last["lat"]) > 1e-8 or abs(tail["lon"] - last["lon"]) > 1e-8:
        result.append(last)

    return result


def parse_osrm_geometry(data: dict[str, Any]) -> dict[str, Any]:
    """
    Extract route distance, duration, GeoJSON coordinates, and optional
    per-edge speed/distance annotations from an OSRM /route response.
    Raises ValueError if the response is malformed.
    """
    routes = data.get("routes")
    if not routes:
        raise ValueError("OSRM response contains no routes")
    route = routes[0]
    geom = route.get("geometry", {})
    coords = geom.get("coordinates")
    if not coords:
        raise ValueError("OSRM route geometry is empty")

    edge_speeds_mps: list[float] = []
    edge_distances_m: list[float] = []
    for leg in route.get("legs") or []:
        ann = leg.get("annotation") or {}
        spds = ann.get("speed")
        dists = ann.get("distance")
        if spds:
            edge_speeds_mps.extend(float(s) for s in spds)
            if dists and len(dists) == len(spds):
                edge_distances_m.extend(float(d) for d in dists)

    return {
        "distance_m": float(route["distance"]),
        "duration_s": float(route["duration"]),
        "coordinates": coords,  # [[lon, lat], ...]
        "edge_speeds_mps": edge_speeds_mps,
        "edge_distances_m": edge_distances_m,
    }


def interpolate_segment_speeds(
    coords: list[list[float]],
    waypoints: list[dict[str, float]],
    edge_speeds_mps: list[float] | None,
    edge_distances_m: list[float] | None,
    fallback_speed_kmh: float,
) -> list[float]:
    """
    Map OSRM per-edge speeds (m/s) onto interpolated waypoint segments.
    Returns one speed (km/h) per segment between consecutive waypoints.
    """
    n_segs = max(len(waypoints) - 1, 0)
    if n_segs == 0:
        return []
    if not edge_speeds_mps or len(coords) < 2:
        return [round(float(fallback_speed_kmh), 1)] * n_segs

    n_edges = min(len(edge_speeds_mps), len(coords) - 1)
    cum_edge_end: list[float] = []
    edge_kmh: list[float] = []
    cum = 0.0
    for idx in range(n_edges):
        if edge_distances_m and idx < len(edge_distances_m):
            d_m = max(float(edge_distances_m[idx]), 0.0)
        else:
            lon1, lat1 = coords[idx]
            lon2, lat2 = coords[idx + 1]
            d_m = haversine_m(lat1, lon1, lat2, lon2)
        cum += d_m
        cum_edge_end.append(cum)
        raw_mps = float(edge_speeds_mps[idx])
        kmh = max(10.0, min(raw_mps * 3.6, 130.0)) if raw_mps > 0.0 else float(fallback_speed_kmh)
        edge_kmh.append(kmh)

    if cum <= 0.0:
        return [round(float(fallback_speed_kmh), 1)] * n_segs

    # Total waypoint polyline distance
    seg_lengths = [
        haversine_m(
            waypoints[i - 1]["lat"], waypoints[i - 1]["lon"],
            waypoints[i]["lat"], waypoints[i]["lon"],
        )
        for i in range(1, len(waypoints))
    ]
    total_wp_dist = sum(seg_lengths) or cum
    scale = cum / total_wp_dist

    seg_speeds: list[float] = []
    edge_idx = 0
    wp_cum = 0.0
    for seg_d in seg_lengths:
        mid_m = (wp_cum + 0.5 * seg_d) * scale
        wp_cum += seg_d
        while edge_idx < n_edges - 1 and cum_edge_end[edge_idx] < mid_m:
            edge_idx += 1
        seg_speeds.append(round(edge_kmh[edge_idx], 1))
    return seg_speeds


def summarize_speed_profile(
    segment_speeds_kmh: list[float],
    waypoints: list[dict[str, float]] | None = None,
    default_speed_kmh: float = 60.0,
) -> dict[str, float]:
    """
    Compute road-class distance shares and speed dispersion from per-segment speeds.
    Road classes follow physics_config thresholds:
      urban   < 50 km/h
      mixed   50..90 km/h
      highway >= 90 km/h
    """
    if not segment_speeds_kmh:
        spd = float(default_speed_kmh)
        return {
            "urban_fraction": 1.0 if spd < 50.0 else 0.0,
            "mixed_fraction": 1.0 if 50.0 <= spd < 90.0 else 0.0,
            "highway_fraction": 1.0 if spd >= 90.0 else 0.0,
            "speed_std_kmh": 0.0,
        }

    if waypoints and len(waypoints) == len(segment_speeds_kmh) + 1:
        weights = [
            max(
                haversine_m(
                    waypoints[i]["lat"], waypoints[i]["lon"],
                    waypoints[i + 1]["lat"], waypoints[i + 1]["lon"],
                ),
                1.0,
            )
            for i in range(len(segment_speeds_kmh))
        ]
    else:
        weights = [1.0] * len(segment_speeds_kmh)

    tot_w = sum(weights) or 1.0
    urban_w = sum(w for v, w in zip(segment_speeds_kmh, weights) if v < 50.0)
    mixed_w = sum(w for v, w in zip(segment_speeds_kmh, weights) if 50.0 <= v < 90.0)
    high_w = sum(w for v, w in zip(segment_speeds_kmh, weights) if v >= 90.0)

    mean_v = sum(v * w for v, w in zip(segment_speeds_kmh, weights)) / tot_w
    var_v = sum(w * ((v - mean_v) ** 2) for v, w in zip(segment_speeds_kmh, weights)) / tot_w

    return {
        "urban_fraction": round(urban_w / tot_w, 4),
        "mixed_fraction": round(mixed_w / tot_w, 4),
        "highway_fraction": round(high_w / tot_w, 4),
        "speed_std_kmh": round(math.sqrt(max(var_v, 0.0)), 2),
    }


def _haversine_fallback(
    lat1: float, lon1: float, lat2: float, lon2: float, reason: str
) -> dict[str, Any]:
    """Straight-line × 1.3 fallback when OSRM is unavailable."""
    raw_dist_m = haversine_m(lat1, lon1, lat2, lon2)
    dist_m = raw_dist_m * ROAD_DETOUR_FACTOR
    # Assume 60 km/h average — flagged as assumed
    assumed_speed_kmh = 60.0
    duration_s = (dist_m / 1000.0) / assumed_speed_kmh * 3600.0
    # Simple two-point geometry along straight line (real coords for map & elevation)
    waypoints = interpolate_polyline(
        [[lon1, lat1], [lon2, lat2]], segment_m=SEGMENT_LENGTH_M
    )
    segment_lengths_m = [
        round(
            haversine_m(
                waypoints[i - 1]["lat"], waypoints[i - 1]["lon"],
                waypoints[i]["lat"], waypoints[i]["lon"],
            ) * ROAD_DETOUR_FACTOR,
            3,
        )
        for i in range(1, len(waypoints))
    ]
    seg_speeds = [assumed_speed_kmh] * max(len(waypoints) - 1, 0)
    summary = summarize_speed_profile(seg_speeds, waypoints, assumed_speed_kmh)
    return {
        "distance_km": round(dist_m / 1000.0, 3),
        "duration_s": round(duration_s, 1),
        "avg_speed_kmh": assumed_speed_kmh,
        "waypoints": waypoints,
        "segment_lengths_m": segment_lengths_m,
        "segment_speeds_kmh": seg_speeds,
        "distance_factor": ROAD_DETOUR_FACTOR,
        **summary,
        "fallback": True,
        "fallback_reason": (
            f"OSRM route unavailable ({reason}). "
            f"Using straight-line × {ROAD_DETOUR_FACTOR} road estimate "
            "and assumed speed of 60 km/h."
        ),
    }


# ── Thin HTTP wrapper (replaced by monkeypatch in tests) ─────────────────────

async def _osrm_get(url: str) -> dict:
    """Fetch OSRM route JSON with explicit timeout. Isolated for monkeypatching in tests."""
    async with httpx.AsyncClient(timeout=OSRM_TIMEOUT) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.json()


# ── Public API ────────────────────────────────────────────────────────────────

async def fetch_osrm_route(
    lat1: float, lon1: float,
    lat2: float, lon2: float,
) -> dict[str, Any]:
    """
    Fetch road route from OSRM with retries and circuit-breaker, segmented at SEGMENT_LENGTH_M.

    Returns dict with keys:
      distance_km, duration_s, avg_speed_kmh, waypoints [{lat, lon}],
      fallback (bool), fallback_reason (str | None).
    """
    url = (
        f"{OSRM_BASE_URL}/{lon1},{lat1};{lon2},{lat2}"
        f"?overview=full&geometries=geojson&annotations=speed,distance,duration"
    )
    try:
        data = await call_with_retry("osrm", lambda: _osrm_get(url))
        parsed = parse_osrm_geometry(data)
        waypoints = interpolate_polyline(parsed["coordinates"], SEGMENT_LENGTH_M)
        dist_km = parsed["distance_m"] / 1000.0
        dur_s = parsed["duration_s"]
        speed_kmh = (dist_km / (dur_s / 3600.0)) if dur_s > 0 else 50.0
        seg_speeds = interpolate_segment_speeds(
            parsed["coordinates"],
            waypoints,
            parsed.get("edge_speeds_mps"),
            parsed.get("edge_distances_m"),
            speed_kmh,
        )
        summary = summarize_speed_profile(seg_speeds, waypoints, speed_kmh)
        logger.info(
            "OSRM: %.1f km, %.0f s, %.1f km/h, %d waypoints (urban=%.0f%% mixed=%.0f%% hwy=%.0f%%)",
            dist_km, dur_s, speed_kmh, len(waypoints),
            summary["urban_fraction"] * 100,
            summary["mixed_fraction"] * 100,
            summary["highway_fraction"] * 100,
        )
        from app.services.service_status import record_service_status
        record_service_status("osrm", "ok", "OSRM route fetched successfully")
        return {
            "distance_km": round(dist_km, 3),
            "duration_s": round(dur_s, 1),
            "avg_speed_kmh": round(speed_kmh, 1),
            "waypoints": waypoints,
            "segment_speeds_kmh": seg_speeds,
            **summary,
            "fallback": False,
            "fallback_reason": None,
        }
    except Exception as exc:
        err_summary = safe_error_summary(exc)
        logger.warning("OSRM request failed (%s) — using straight-line fallback", err_summary)
        from app.services.service_status import record_service_status
        record_service_status("osrm", "degraded", err_summary)
        return _haversine_fallback(lat1, lon1, lat2, lon2, err_summary)
