"""
Phase 2 tests — route geometry, elevation, weather and fallback flags.

All external HTTP calls are monkeypatched so tests run without network access.
Async tests use the anyio backend (already installed as a FastAPI dependency).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


# ═══════════════════════════════════════════════════════════════════════════════
# Pure helpers — geometry and smoothing (no I/O)
# ═══════════════════════════════════════════════════════════════════════════════

class TestHaversine:
    def test_zero_distance(self):
        from app.services.osrm_service import haversine_m
        assert haversine_m(18.52, 73.86, 18.52, 73.86) == pytest.approx(0.0, abs=1e-3)

    def test_known_distance(self):
        from app.services.osrm_service import haversine_m
        # Pune → Mumbai straight line ≈ 120 km
        dist = haversine_m(18.5204, 73.8567, 19.0760, 72.8777)
        assert 115_000 < dist < 125_000, f"Expected ~120 km, got {dist/1000:.1f} km"


class TestInterpolatePolyline:
    def test_single_point_returns_one_waypoint(self):
        from app.services.osrm_service import interpolate_polyline
        result = interpolate_polyline([[73.0, 18.0]])
        assert len(result) == 1
        assert result[0] == {"lat": 18.0, "lon": 73.0}

    def test_two_points_short_edge_returns_endpoints(self):
        from app.services.osrm_service import interpolate_polyline
        # 100m apart — shorter than 500m segment, so only start+end
        result = interpolate_polyline([[0.0, 0.0], [0.001, 0.0]], segment_m=500.0)
        assert len(result) >= 2
        assert result[0]["lon"] == pytest.approx(0.0)
        assert result[-1]["lon"] == pytest.approx(0.001)

    def test_segment_count_roughly_correct(self):
        from app.services.osrm_service import interpolate_polyline
        # ~10 km straight line → ~20 waypoints at 500 m
        coords = [[0.0, 0.0], [0.0897, 0.0]]  # ≈10 km east
        result = interpolate_polyline(coords, segment_m=500.0)
        assert 18 <= len(result) <= 23, f"Expected ~20 waypoints, got {len(result)}"

    def test_first_and_last_preserved(self):
        from app.services.osrm_service import interpolate_polyline
        coords = [[73.86, 18.52], [73.0, 19.0]]
        result = interpolate_polyline(coords, segment_m=500.0)
        assert result[0]["lat"] == pytest.approx(18.52)
        assert result[0]["lon"] == pytest.approx(73.86)
        assert result[-1]["lat"] == pytest.approx(19.0)
        assert result[-1]["lon"] == pytest.approx(73.0)

    def test_multi_segment_polyline(self):
        from app.services.osrm_service import interpolate_polyline
        # Three waypoints forming a path of ~2 km each
        coords = [[0.0, 0.0], [0.018, 0.0], [0.036, 0.0]]
        result = interpolate_polyline(coords, segment_m=500.0)
        # Total ~4 km → ~8 segments → ~9 points
        assert len(result) >= 7


class TestParseOSRMGeometry:
    def test_valid_response_parsed(self):
        from app.services.osrm_service import parse_osrm_geometry
        data = {
            "routes": [{
                "distance": 144_500.0,
                "duration": 5_800.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[73.86, 18.52], [73.0, 19.0]],
                },
            }]
        }
        result = parse_osrm_geometry(data)
        assert result["distance_m"] == pytest.approx(144_500.0)
        assert result["duration_s"] == pytest.approx(5_800.0)
        assert len(result["coordinates"]) == 2

    def test_empty_routes_raises(self):
        from app.services.osrm_service import parse_osrm_geometry
        with pytest.raises(ValueError, match="no routes"):
            parse_osrm_geometry({"routes": []})

    def test_missing_geometry_raises(self):
        from app.services.osrm_service import parse_osrm_geometry
        with pytest.raises(ValueError):
            parse_osrm_geometry({
                "routes": [{"distance": 1000, "duration": 60, "geometry": {"coordinates": []}}]
            })


# ═══════════════════════════════════════════════════════════════════════════════
# Elevation helpers
# ═══════════════════════════════════════════════════════════════════════════════

class TestSmoothElevations:
    def test_flat_unchanged(self):
        from app.services.elevation_service import smooth_elevations
        flat = [100.0] * 10
        result = smooth_elevations(flat, window=3)
        assert all(abs(v - 100.0) < 1e-9 for v in result)

    def test_spike_reduced(self):
        from app.services.elevation_service import smooth_elevations
        elev = [100.0, 100.0, 200.0, 100.0, 100.0]
        result = smooth_elevations(elev, window=3)
        # The spike at index 2 should be reduced
        assert result[2] < 200.0
        assert result[2] > 100.0

    def test_trend_preserved(self):
        from app.services.elevation_service import smooth_elevations
        # Monotonically increasing
        elev = [float(i * 10) for i in range(10)]
        result = smooth_elevations(elev, window=3)
        # Should still be monotonically increasing
        assert all(result[i] <= result[i + 1] for i in range(len(result) - 1))

    def test_short_list_unchanged(self):
        from app.services.elevation_service import smooth_elevations
        short = [50.0]
        assert smooth_elevations(short, window=3) == [50.0]

    def test_output_length_equals_input(self):
        from app.services.elevation_service import smooth_elevations
        elev = [float(i) for i in range(20)]
        result = smooth_elevations(elev, window=3)
        assert len(result) == len(elev)


class TestComputeElevationProfile:
    def _waypoints(self, n: int, spacing_m: float = 500.0) -> list[dict]:
        """Waypoints along a straight east-west line."""
        # Approx: 1° lat ≈ 111 km, so spacing_m / 111000 degrees
        return [
            {"lat": 18.52 + i * (spacing_m / 111_000), "lon": 73.86}
            for i in range(n)
        ]

    def test_flat_road_zero_gain_loss(self):
        from app.services.elevation_service import compute_elevation_profile
        waypoints = self._waypoints(5)
        elevations = [100.0] * 5
        result = compute_elevation_profile(waypoints, elevations)
        assert result["elevation_gain_m"] == pytest.approx(0.0, abs=0.1)
        assert result["elevation_loss_m"] == pytest.approx(0.0, abs=0.1)

    def test_pure_climb(self):
        from app.services.elevation_service import compute_elevation_profile
        waypoints = self._waypoints(5)
        # climb 10 m per segment
        elevations = [100.0 + i * 10 for i in range(5)]
        result = compute_elevation_profile(waypoints, elevations)
        assert result["elevation_gain_m"] == pytest.approx(40.0, abs=1.0)
        assert result["elevation_loss_m"] == pytest.approx(0.0, abs=0.1)

    def test_pure_descent(self):
        from app.services.elevation_service import compute_elevation_profile
        waypoints = self._waypoints(5)
        elevations = [100.0 - i * 10 for i in range(5)]
        result = compute_elevation_profile(waypoints, elevations)
        assert result["elevation_gain_m"] == pytest.approx(0.0, abs=0.1)
        assert result["elevation_loss_m"] == pytest.approx(40.0, abs=1.0)

    def test_profile_length(self):
        from app.services.elevation_service import compute_elevation_profile
        n = 6
        waypoints = self._waypoints(n)
        elevations = [100.0] * n
        result = compute_elevation_profile(waypoints, elevations)
        assert len(result["profile"]) == n
        assert len(result["gradient_segments"]) == n - 1

    def test_profile_distance_increases(self):
        from app.services.elevation_service import compute_elevation_profile
        n = 5
        waypoints = self._waypoints(n)
        elevations = [100.0] * n
        result = compute_elevation_profile(waypoints, elevations)
        dists = [p["distance_km"] for p in result["profile"]]
        assert dists[0] == pytest.approx(0.0)
        assert all(dists[i] < dists[i + 1] for i in range(len(dists) - 1))


# ═══════════════════════════════════════════════════════════════════════════════
# Async tests — OSRM fallback
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.anyio
async def test_osrm_fallback_on_http_error(monkeypatch):
    """When _osrm_get raises, fetch_osrm_route must return a haversine fallback."""
    import app.services.osrm_service as svc

    async def _fail(url: str):
        raise ConnectionError("simulated network error")

    monkeypatch.setattr(svc, "_osrm_get", _fail)

    result = await svc.fetch_osrm_route(18.52, 73.86, 19.08, 72.88)

    assert result["fallback"] is True
    assert result["fallback_reason"] is not None
    assert result["distance_km"] > 0          # haversine still provides distance
    assert len(result["waypoints"]) >= 2      # at least start + end


def test_haversine_fallback_applies_1_3_road_factor():
    """_haversine_fallback must apply the promised 1.3x road factor to total, duration, and segments."""
    from app.services.osrm_service import _haversine_fallback, haversine_m

    lat1, lon1, lat2, lon2 = 18.52, 73.86, 19.08, 72.88
    raw_m = haversine_m(lat1, lon1, lat2, lon2)
    expected_m = raw_m * 1.3

    result = _haversine_fallback(lat1, lon1, lat2, lon2, "simulated timeout")

    assert result["distance_km"] == pytest.approx(expected_m / 1000.0, rel=1e-3)
    assert result["duration_s"] == pytest.approx((expected_m / 1000.0) / 60.0 * 3600.0, rel=1e-3)
    assert "segment_lengths_m" in result
    assert len(result["segment_lengths_m"]) == len(result["waypoints"]) - 1
    assert sum(result["segment_lengths_m"]) == pytest.approx(expected_m, rel=1e-3)
    assert "1.3" in result["fallback_reason"]


@pytest.mark.anyio
async def test_full_route_scales_fallback_segment_distances_and_preserves_elevation(monkeypatch):
    """In route fallback mode, gradient_segments lengths sum to 1.3x straight-line while gain is preserved."""
    import app.services.elevation_service as elev_svc
    import app.services.osrm_service as osrm_svc
    from app.services.route_service import get_full_route

    async def _fail_osrm(url: str):
        raise ConnectionError("OSRM down")

    async def _climb_elev(locations):
        return [10.0 * i for i in range(len(locations))]

    monkeypatch.setattr(osrm_svc, "_osrm_get", _fail_osrm)
    monkeypatch.setattr(elev_svc, "_elevation_post", _climb_elev)
    monkeypatch.delenv("OPENWEATHER_API_KEY", raising=False)

    lat1, lon1, lat2, lon2 = 18.52, 73.86, 18.62, 73.96
    raw_m = osrm_svc.haversine_m(lat1, lon1, lat2, lon2)
    full = await get_full_route(lat1, lon1, lat2, lon2)

    assert full["route_fallback"] is True
    assert full["distance_km"] == pytest.approx((raw_m * 1.3) / 1000.0, rel=1e-3)
    total_seg_m = sum(length for _, length in full["gradient_segments"])
    assert total_seg_m == pytest.approx(raw_m * 1.3, rel=1e-3)
    # Net elevation change computed from gradient * length must match start -> end elevation
    net_delta = sum(grad * length for grad, length in full["gradient_segments"])
    assert net_delta == pytest.approx(full["end_elevation_m"] - full["start_elevation_m"], abs=0.5)


@pytest.mark.anyio
async def test_osrm_success(monkeypatch):
    """When _osrm_get returns a valid OSRM response, fallback must be False."""
    import app.services.osrm_service as svc

    async def _ok(url: str) -> dict:
        return {
            "routes": [{
                "distance": 150_000.0,
                "duration": 6_000.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[73.86, 18.52], [73.0, 19.0]],
                },
            }]
        }

    monkeypatch.setattr(svc, "_osrm_get", _ok)

    result = await svc.fetch_osrm_route(18.52, 73.86, 19.08, 72.88)

    assert result["fallback"] is False
    assert result["distance_km"] == pytest.approx(150.0, rel=1e-3)
    assert result["avg_speed_kmh"] == pytest.approx(90.0, rel=0.05)
    assert len(result["waypoints"]) >= 2


# ═══════════════════════════════════════════════════════════════════════════════
# Async tests — elevation fallback
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.anyio
async def test_elevation_fallback_on_http_error(monkeypatch):
    """When _elevation_post raises, fallback=True and elevations are all zero."""
    import app.services.elevation_service as svc

    async def _fail(locations):
        raise ConnectionError("simulated error")

    monkeypatch.setattr(svc, "_elevation_post", _fail)

    waypoints = [{"lat": 18.52, "lon": 73.86}, {"lat": 19.0, "lon": 72.88}]
    elevations, fallback, reason = await svc.fetch_elevations_batched(waypoints)

    assert fallback is True
    assert reason is not None
    assert all(e == 0.0 for e in elevations)


@pytest.mark.anyio
async def test_elevation_success(monkeypatch):
    """When _elevation_post succeeds, fallback=False and correct values returned."""
    import app.services.elevation_service as svc

    async def _ok(locations):
        return [float(10 * i) for i in range(len(locations))]

    monkeypatch.setattr(svc, "_elevation_post", _ok)

    waypoints = [{"lat": 18.0 + i * 0.01, "lon": 73.0} for i in range(5)]
    elevations, fallback, reason = await svc.fetch_elevations_batched(waypoints)

    assert fallback is False
    assert reason is None
    assert len(elevations) == 5
    assert elevations[0] == pytest.approx(0.0)
    assert elevations[-1] == pytest.approx(40.0)


@pytest.mark.anyio
async def test_elevation_batching(monkeypatch):
    """Large waypoint lists must be split into batches (each ≤ ELEVATION_BATCH_SIZE)."""
    import app.services.elevation_service as svc

    call_sizes: list[int] = []

    async def _record(locations):
        call_sizes.append(len(locations))
        return [0.0] * len(locations)

    monkeypatch.setattr(svc, "_elevation_post", _record)

    waypoints = [{"lat": 0.0, "lon": 0.0}] * 250  # 3 batches of 100, 100, 50
    await svc.fetch_elevations_batched(waypoints)

    assert len(call_sizes) == 3, f"Expected 3 batches, got {len(call_sizes)}: {call_sizes}"
    assert max(call_sizes) <= svc.ELEVATION_BATCH_SIZE


@pytest.mark.anyio
async def test_elevation_uses_backup_when_primary_fails(monkeypatch):
    """When primary fails and ELEVATION_BACKUP_URL is set, backup provider supplies elevations."""
    import app.services.elevation_service as svc

    async def _fail_primary(locations):
        raise ConnectionError("primary down")

    called_urls: list[str] = []

    async def _ok_backup(locations, url):
        called_urls.append(url)
        return [123.0 + i for i in range(len(locations))]

    monkeypatch.setenv("ELEVATION_BACKUP_URL", "https://backup-elev.example.com/api/v1/lookup")
    monkeypatch.setattr(svc, "_elevation_post", _fail_primary)
    monkeypatch.setattr(svc, "_elevation_backup_post", _ok_backup)

    waypoints = [{"lat": 18.52, "lon": 73.86}, {"lat": 19.0, "lon": 72.88}]
    elevations, fallback, reason = await svc.fetch_elevations_batched(waypoints)

    assert fallback is False
    assert reason is None
    assert elevations == [123.0, 124.0]
    assert called_urls == ["https://backup-elev.example.com/api/v1/lookup"]


@pytest.mark.anyio
async def test_elevation_falls_back_to_flat_when_primary_and_backup_fail(monkeypatch):
    """When both primary and backup fail, return flat terrain with a warning referencing both."""
    import app.services.elevation_service as svc

    async def _fail_primary(locations):
        raise ConnectionError("primary down")

    async def _fail_backup(locations, url):
        raise ConnectionError("backup down")

    monkeypatch.setenv("ELEVATION_BACKUP_URL", "https://backup-elev.example.com/api/v1/lookup")
    monkeypatch.setattr(svc, "_elevation_post", _fail_primary)
    monkeypatch.setattr(svc, "_elevation_backup_post", _fail_backup)

    waypoints = [{"lat": 18.52, "lon": 73.86}, {"lat": 19.0, "lon": 72.88}]
    elevations, fallback, reason = await svc.fetch_elevations_batched(waypoints)

    assert fallback is True
    assert reason is not None
    assert "primary" in reason.lower() and "backup" in reason.lower()
    assert all(e == 0.0 for e in elevations)


# ═══════════════════════════════════════════════════════════════════════════════
# Async tests — weather fallback
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.anyio
async def test_weather_fallback_when_no_api_key(monkeypatch):
    """Without an API key, weather service must return season-average and fallback=True."""
    import app.services.weather_service as svc

    monkeypatch.delenv("OPENWEATHER_API_KEY", raising=False)
    result = await svc.fetch_temperature(18.52, 73.86, season="winter")

    assert result["fallback"] is True
    assert result["api_used"] is False
    assert result["temperature_c"] == svc.SEASON_TEMPS["winter"]
    assert result["fallback_reason"] is not None


@pytest.mark.anyio
async def test_weather_fallback_on_http_error(monkeypatch):
    """When the API key is set but the call fails, fall back to season average."""
    import app.services.weather_service as svc

    monkeypatch.setenv("OPENWEATHER_API_KEY", "fake-key-123")

    async def _fail(url, params):
        raise ConnectionError("simulated error")

    monkeypatch.setattr(svc, "_weather_get", _fail)

    result = await svc.fetch_temperature(18.52, 73.86, season="summer")

    assert result["fallback"] is True
    assert result["temperature_c"] == svc.SEASON_TEMPS["summer"]


@pytest.mark.anyio
async def test_weather_success(monkeypatch):
    """When API key is set and call succeeds, return live temperature with fallback=False."""
    import app.services.weather_service as svc

    monkeypatch.setenv("OPENWEATHER_API_KEY", "fake-key-123")

    async def _ok(url, params):
        return {"main": {"temp": 32.5}}

    monkeypatch.setattr(svc, "_weather_get", _ok)

    result = await svc.fetch_temperature(18.52, 73.86, season="summer")

    assert result["fallback"] is False
    assert result["api_used"] is True
    assert result["temperature_c"] == pytest.approx(32.5)


def test_current_india_season_maps_all_months():
    """current_india_season must map all 12 calendar months to India's season at search time."""
    from datetime import date

    from app.services.weather_service import SEASON_TEMPS, current_india_season

    expected = {
        1: "winter",
        2: "winter",
        3: "spring",
        4: "summer",
        5: "summer",
        6: "summer",
        7: "monsoon",
        8: "monsoon",
        9: "monsoon",
        10: "autumn",
        11: "winter",
        12: "winter",
    }
    for month, season in expected.items():
        got = current_india_season(date(2026, month, 15))
        assert got == season, f"month {month}: expected {season}, got {got}"
        assert got in SEASON_TEMPS


@pytest.mark.anyio
async def test_fetch_temperature_defaults_to_current_season_and_keeps_explicit(monkeypatch):
    """When season is omitted, use current_india_season(); when supplied, keep it."""
    import app.services.weather_service as svc

    monkeypatch.delenv("OPENWEATHER_API_KEY", raising=False)
    monkeypatch.setattr(svc, "current_india_season", lambda dt=None: "winter")

    default_res = await svc.fetch_temperature(18.52, 73.86)
    assert default_res["temperature_c"] == svc.SEASON_TEMPS["winter"]
    assert "winter" in default_res["fallback_reason"]

    explicit_res = await svc.fetch_temperature(18.52, 73.86, season="monsoon")
    assert explicit_res["temperature_c"] == svc.SEASON_TEMPS["monsoon"]
    assert "monsoon" in explicit_res["fallback_reason"]


@pytest.mark.anyio
async def test_get_full_route_uses_current_season_and_keeps_explicit(monkeypatch):
    """get_full_route must derive season dynamically when omitted and keep explicit season."""
    import app.services.elevation_service as elev_svc
    import app.services.osrm_service as osrm_svc
    import app.services.weather_service as wx_svc
    from app.services.route_service import get_full_route

    async def _ok_osrm(url: str):
        return {
            "routes": [{
                "distance": 10_000.0,
                "duration": 600.0,
                "geometry": {"type": "LineString", "coordinates": [[73.86, 18.52], [73.92, 18.58]]},
            }]
        }

    async def _ok_elev(locations):
        return [100.0] * len(locations)

    monkeypatch.setattr(osrm_svc, "_osrm_get", _ok_osrm)
    monkeypatch.setattr(elev_svc, "_elevation_post", _ok_elev)
    monkeypatch.delenv("OPENWEATHER_API_KEY", raising=False)
    monkeypatch.setattr(wx_svc, "current_india_season", lambda dt=None: "winter")

    default_full = await get_full_route(18.52, 73.86, 18.58, 73.92)
    assert default_full["temperature_c"] == wx_svc.SEASON_TEMPS["winter"]

    explicit_full = await get_full_route(18.52, 73.86, 18.58, 73.92, season="summer")
    assert explicit_full["temperature_c"] == wx_svc.SEASON_TEMPS["summer"]


def test_route_elevation_endpoint_defaults_to_current_season(monkeypatch):
    """GET /api/route-elevation omits season -> current India season; explicit ?season= wins."""
    from unittest.mock import AsyncMock, patch

    from app.api.routes import router as api_router
    from app.database import get_db
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    seen_seasons: list[str | None] = []

    async def _fake_route(lat1, lon1, lat2, lon2, season=None, db=None):
        seen_seasons.append(season)
        return {
            "distance_km": 10.0,
            "duration_s": 600.0,
            "avg_speed_kmh": 60.0,
            "elevation_gain_m": 0.0,
            "elevation_loss_m": 0.0,
            "start_elevation_m": 0.0,
            "end_elevation_m": 0.0,
            "temperature_c": 18.0,
            "waypoints": [],
            "profile": [],
            "gradient_segments": [],
            "fallback_warnings": [],
            "route_fallback": False,
            "elevation_fallback": False,
            "weather_fallback": False,
        }

    test_app = FastAPI()
    test_app.include_router(api_router, prefix="/api")
    test_app.dependency_overrides[get_db] = lambda: None

    with patch("app.api.routes.get_full_route", new=AsyncMock(side_effect=_fake_route)):
        with TestClient(test_app) as c:
            r1 = c.get("/api/route-elevation?start_lat=18.52&start_lon=73.86&end_lat=18.58&end_lon=73.92")
            assert r1.status_code == 200
            r2 = c.get("/api/route-elevation?start_lat=18.52&start_lon=73.86&end_lat=18.58&end_lon=73.92&season=summer")
            assert r2.status_code == 200

    assert seen_seasons == [None, "summer"]


@pytest.mark.anyio
async def test_cached_route_does_not_cache_or_serve_fallback_results(monkeypatch):
    """Fallback OSRM results must never be written to api_cache or served from it."""
    import app.services.osrm_service as osrm_svc
    from app.models import ApiCache, Base
    from app.services.cache import cache_set, make_key
    from app.services.route_service import _cached_route
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()

    try:
        # 1) Failure must NOT be persisted to cache
        async def _fail(url: str):
            raise ConnectionError("OSRM down")

        monkeypatch.setattr(osrm_svc, "_osrm_get", _fail)
        res = await _cached_route(18.52, 73.86, 19.08, 72.88, db)
        assert res["fallback"] is True
        assert db.query(ApiCache).count() == 0

        # 2) Pre-existing fallback entry in cache must be ignored and refetched
        key = make_key("osrm_v2", lat1=18.52, lon1=73.86, lat2=19.08, lon2=72.88)
        cache_set(db, key, {"fallback": True, "distance_km": 99.0, "waypoints": []})

        async def _ok(url: str):
            return {
                "routes": [{
                    "distance": 120_000.0,
                    "duration": 5_400.0,
                    "geometry": {"type": "LineString", "coordinates": [[73.86, 18.52], [72.88, 19.08]]},
                }]
            }

        monkeypatch.setattr(osrm_svc, "_osrm_get", _ok)
        res2 = await _cached_route(18.52, 73.86, 19.08, 72.88, db)
        assert res2["fallback"] is False
        assert res2["distance_km"] == pytest.approx(120.0)
    finally:
        db.close()


@pytest.mark.anyio
async def test_cached_elevation_does_not_cache_or_serve_fallback_results(monkeypatch):
    """Fallback elevation results must never be written to api_cache or served from it."""
    import app.services.elevation_service as elev_svc
    from app.models import ApiCache, Base
    from app.services.cache import cache_set, make_key
    from app.services.resilience import reset_all_breakers
    from app.services.route_service import _cached_elevation
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    reset_all_breakers()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    waypoints = [
        {"lat": 18.52, "lon": 73.86},
        {"lat": 18.53, "lon": 73.87},
        {"lat": 18.54, "lon": 73.88},
        {"lat": 18.55, "lon": 73.89},
    ]

    try:
        # 1) Failure must NOT be persisted to cache
        async def _fail_primary(locations):
            raise ConnectionError("primary down")

        async def _fail_backup(locations, url):
            raise ConnectionError("backup down")

        monkeypatch.setattr(elev_svc, "_elevation_post", _fail_primary)
        monkeypatch.setattr(elev_svc, "_elevation_backup_post", _fail_backup)
        res = await _cached_elevation(18.52, 73.86, 18.55, 73.89, waypoints, db)
        assert res["elevation_fallback"] is True
        assert db.query(ApiCache).count() == 0

        # 2) Pre-existing fallback entry in cache must be ignored and refetched
        reset_all_breakers()
        key = make_key("elev", lat1=18.52, lon1=73.86, lat2=18.55, lon2=73.89, n=len(waypoints))
        cache_set(db, key, {"elevation_fallback": True, "elevation_gain_m": 0.0, "gradient_segments": []})

        async def _ok_primary(locations):
            return [100.0, 120.0, 140.0, 160.0]

        monkeypatch.setattr(elev_svc, "_elevation_post", _ok_primary)
        res2 = await _cached_elevation(18.52, 73.86, 18.55, 73.89, waypoints, db)
        assert res2["elevation_fallback"] is False
        assert res2["elevation_gain_m"] > 20.0
    finally:
        reset_all_breakers()
        db.close()


# ═══════════════════════════════════════════════════════════════════════════════
# Cache helpers
# ═══════════════════════════════════════════════════════════════════════════════

class TestCacheHelpers:
    def _make_db(self):
        """Create a minimal in-memory SQLite session for cache tests."""
        from app.models import Base
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        Session = sessionmaker(bind=engine)
        return Session()

    def test_cache_miss_returns_none(self):
        from app.services.cache import cache_get
        db = self._make_db()
        assert cache_get(db, "nonexistent") is None

    def test_cache_set_then_get(self):
        from app.services.cache import cache_get, cache_set
        db = self._make_db()
        data = {"distance_km": 120.5, "items": [1, 2, 3]}
        cache_set(db, "test:key", data, ttl_seconds=3600)
        result = cache_get(db, "test:key")
        assert result == data

    def test_expired_entry_returns_none(self):
        from datetime import datetime, timedelta

        from app.models import ApiCache
        from app.services.cache import cache_get, cache_set
        db = self._make_db()
        data = {"x": 1}
        cache_set(db, "old:key", data, ttl_seconds=60)
        # Manually back-date the entry
        entry = db.query(ApiCache).filter(ApiCache.key == "old:key").first()
        entry.created_at = datetime.utcnow() - timedelta(seconds=120)
        db.commit()
        assert cache_get(db, "old:key") is None

    def test_cache_overwrite(self):
        from app.services.cache import cache_get, cache_set
        db = self._make_db()
        cache_set(db, "key", {"v": 1})
        cache_set(db, "key", {"v": 2})
        assert cache_get(db, "key") == {"v": 2}

    def test_make_key_deterministic(self):
        from app.services.cache import make_key
        k1 = make_key("osrm", lat1=18.52, lon1=73.86, lat2=19.08, lon2=72.88)
        k2 = make_key("osrm", lat1=18.52, lon1=73.86, lat2=19.08, lon2=72.88)
        assert k1 == k2

    def test_make_key_different_for_different_params(self):
        from app.services.cache import make_key
        k1 = make_key("osrm", lat1=18.52, lon1=73.86)
        k2 = make_key("osrm", lat1=19.0, lon1=72.88)
        assert k1 != k2
