"""
Phase 4 tests: timeouts, retries with backoff, circuit breaker, flagged fallbacks,
per-IP rate limiting, anonymous session history isolation, and /api/v1 prefix.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.routes import router as api_router
from app.database import get_db
from app.models import Base, EVModel
from app.seed import seed_ev_models
from app.services.rate_limiter import geocode_limiter, recommend_limiter, reset_all_limiters
from app.services.resilience import reset_all_breakers


@pytest.fixture(autouse=True)
def reset_state():
    reset_all_breakers()
    reset_all_limiters()
    yield
    reset_all_breakers()
    reset_all_limiters()


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    seed_ev_models(s)
    yield s
    s.close()


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    app.include_router(api_router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c


# ── 4.1 Timeouts, retries, circuit breakers & flagged fallbacks ───────────────

class TestUpstreamResilience:
    @pytest.mark.anyio
    async def test_osrm_retries_transient_timeout_then_succeeds(self, monkeypatch):
        import app.services.osrm_service as svc

        attempts = {"count": 0}

        async def _flaky(url: str):
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise httpx.ReadTimeout("simulated timeout")
            return {
                "routes": [{
                    "distance": 120_000.0,
                    "duration": 5_000.0,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[73.86, 18.52], [72.88, 19.08]],
                    },
                }]
            }

        monkeypatch.setattr(svc, "_osrm_get", _flaky)
        result = await svc.fetch_osrm_route(18.52, 73.86, 19.08, 72.88)
        assert attempts["count"] == 3
        assert result["fallback"] is False
        assert result["distance_km"] == pytest.approx(120.0)

    @pytest.mark.anyio
    async def test_osrm_timeout_triggers_fallback_warning_in_full_route(self, monkeypatch):
        import app.services.osrm_service as osrm_svc
        import app.services.elevation_service as elev_svc
        import app.services.weather_service as wx_svc
        from app.services.route_service import get_full_route

        async def _timeout_osrm(url: str):
            raise httpx.ReadTimeout("OSRM read timed out")

        async def _ok_elev(locations):
            return [10.0] * len(locations)

        monkeypatch.setattr(osrm_svc, "_osrm_get", _timeout_osrm)
        monkeypatch.setattr(elev_svc, "_elevation_post", _ok_elev)
        monkeypatch.delenv("OPENWEATHER_API_KEY", raising=False)

        full = await get_full_route(18.52, 73.86, 19.08, 72.88)
        assert full["route_fallback"] is True
        assert any("OSRM" in w for w in full["fallback_warnings"])

    @pytest.mark.anyio
    async def test_circuit_breaker_opens_after_repeated_failures_and_short_circuits(self, monkeypatch):
        import app.services.osrm_service as osrm_svc
        from app.services.resilience import get_breaker

        calls = {"count": 0}

        async def _always_fail(url: str):
            calls["count"] += 1
            raise httpx.ConnectTimeout("connection failed")

        monkeypatch.setattr(osrm_svc, "_osrm_get", _always_fail)

        # 3 failed operations -> 3 attempts each = 9 calls, opens circuit breaker
        for _ in range(3):
            res = await osrm_svc.fetch_osrm_route(18.52, 73.86, 19.08, 72.88)
            assert res["fallback"] is True

        assert get_breaker("osrm").is_open is True
        calls_before = calls["count"]

        # 4th call must short-circuit immediately without hitting _osrm_get
        short_res = await osrm_svc.fetch_osrm_route(18.52, 73.86, 19.08, 72.88)
        assert calls["count"] == calls_before
        assert short_res["fallback"] is True
        assert "circuit breaker" in short_res["fallback_reason"].lower()

    @pytest.mark.anyio
    async def test_nominatim_retries_then_succeeds(self, monkeypatch):
        import app.services.geocoding_service as geo_svc

        attempts = {"count": 0}

        async def _flaky_geo(place: str):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ReadTimeout("nominatim timeout")
            return [{"lat": "18.5204", "lon": "73.8567"}]

        monkeypatch.setattr(geo_svc, "_nominatim_get", _flaky_geo)
        lat, lon = await geo_svc.geocode("Pune")
        assert attempts["count"] == 2
        assert lat == pytest.approx(18.5204)
        assert lon == pytest.approx(73.8567)

    @pytest.mark.anyio
    async def test_nominatim_404_empty_result_does_not_trip_breaker(self, monkeypatch):
        import app.services.geocoding_service as geo_svc
        from app.services.resilience import get_breaker

        async def _empty(place: str):
            return []

        monkeypatch.setattr(geo_svc, "_nominatim_get", _empty)
        with pytest.raises(ValueError, match="Location not found"):
            await geo_svc.geocode("NoSuchPlaceXYZ")
        assert get_breaker("nominatim").is_open is False


# ── 4.2 Per-IP rate limiting ──────────────────────────────────────────────────

class TestRateLimiting:
    def test_recommend_rate_limit_blocks_excess_and_allows_other_ip(self, client):
        recommend_limiter.configure(max_requests=2, window_seconds=60)
        try:
            mock_route = {
                "distance_km": 100.0, "duration_s": 5400.0, "avg_speed_kmh": 66.7,
                "elevation_gain_m": 0.0, "elevation_loss_m": 0.0,
                "start_elevation_m": 0.0, "end_elevation_m": 0.0,
                "temperature_c": 28.0, "waypoints": [], "profile": [],
                "gradient_segments": [(0.0, 50000.0)], "fallback_warnings": [],
                "route_fallback": False, "elevation_fallback": False, "weather_fallback": False,
            }
            payload = {"route": {"start_lat": 18.52, "start_lon": 73.86, "end_lat": 19.08, "end_lon": 72.88}}
            with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=mock_route)):
                assert client.post("/api/recommend", json=payload, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
                assert client.post("/api/recommend", json=payload, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
                r3 = client.post("/api/recommend", json=payload, headers={"X-Forwarded-For": "1.1.1.1"})
                assert r3.status_code == 429
                assert "Retry-After" in r3.headers
                # Different IP still succeeds
                assert client.post("/api/recommend", json=payload, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200
        finally:
            recommend_limiter.configure(max_requests=60, window_seconds=60)

    def test_predict_and_geocode_rate_limits(self, client, db):
        recommend_limiter.configure(max_requests=1, window_seconds=60)
        geocode_limiter.configure(max_requests=1, window_seconds=60)
        try:
            ev = db.query(EVModel).first()
            r1 = client.post("/api/predict", json={"ev_model_ids": [ev.id], "daily_distance_km": 100.0},
                             headers={"X-Forwarded-For": "3.3.3.3"})
            r2 = client.post("/api/predict", json={"ev_model_ids": [ev.id], "daily_distance_km": 100.0},
                             headers={"X-Forwarded-For": "3.3.3.3"})
            assert r1.status_code == 200
            assert r2.status_code == 429

            with patch("app.api.routes.geocode", new=AsyncMock(return_value=(18.52, 73.86))):
                g1 = client.get("/api/geocode?place=Pune", headers={"X-Forwarded-For": "4.4.4.4"})
                g2 = client.get("/api/geocode?place=Mumbai", headers={"X-Forwarded-For": "4.4.4.4"})
            assert g1.status_code == 200
            assert g2.status_code == 429
        finally:
            recommend_limiter.configure(max_requests=60, window_seconds=60)
            geocode_limiter.configure(max_requests=30, window_seconds=60)


# ── 4.3 History privacy (anonymous session isolation) ─────────────────────────

class TestHistoryPrivacy:
    def test_sessions_cannot_see_each_others_history_or_scan_coordinates(self, db):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/v1")
        app.include_router(api_router, prefix="/api")
        app.dependency_overrides[get_db] = lambda: db

        mock_route = {
            "distance_km": 100.0, "duration_s": 5400.0, "avg_speed_kmh": 66.7,
            "elevation_gain_m": 0.0, "elevation_loss_m": 0.0,
            "start_elevation_m": 0.0, "end_elevation_m": 0.0,
            "temperature_c": 28.0, "waypoints": [], "profile": [],
            "gradient_segments": [(0.0, 50000.0)], "fallback_warnings": [],
            "route_fallback": False, "elevation_fallback": False, "weather_fallback": False,
        }

        with TestClient(app) as user_a, TestClient(app) as user_b:
            with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=mock_route)):
                resp_a = user_a.post("/api/v1/recommend", json={
                    "route": {"start_lat": 12.97, "start_lon": 77.59, "end_lat": 13.08, "end_lon": 80.27},
                })
                assert resp_a.status_code == 200
                scan_a = resp_a.json()["scan_id"]
                assert "rangeiq_session" in user_a.cookies or "X-Session-Id" in resp_a.headers

                # User A can inspect their own scan and history
                assert user_a.get(f"/api/v1/scan/{scan_a}").status_code == 200
                hist_a = user_a.get("/api/v1/history").json()
                assert len(hist_a) == 1 and hist_a[0]["id"] == scan_a

                # User B with no session gets empty history and 404 on User A's scan
                assert user_b.get("/api/v1/history").json() == []
                assert user_b.get(f"/api/v1/scan/{scan_a}").status_code == 404

                # User B with its own explicit session header also gets empty history and 404 on scan_a
                hdr_b = {"X-Session-Id": "session-user-b"}
                assert user_b.get("/api/v1/history", headers=hdr_b).json() == []
                assert user_b.get(f"/api/v1/scan/{scan_a}", headers=hdr_b).status_code == 404


# ── 4.4 /api/v1 + /api alias ──────────────────────────────────────────────────

class TestApiVersionPrefix:
    def test_main_app_mounts_both_api_v1_and_api_alias(self, db):
        import app.main as main_mod
        main_mod.app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(main_mod.app) as c:
                r_v1 = c.get("/api/v1/body-types")
                r_alias = c.get("/api/body-types")
                h_v1 = c.get("/api/v1/health")
                h_alias = c.get("/api/health")
        finally:
            main_mod.app.dependency_overrides.clear()

        assert r_v1.status_code == 200 and r_v1.json() == r_alias.json()
        assert h_v1.status_code == 200 and h_alias.status_code == 200
