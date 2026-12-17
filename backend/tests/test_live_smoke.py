"""
Phase 7.3: Optional live-API end-to-end smoke test.

Skipped by default in CI/local offline test runs. Enable explicitly with:
    RUN_LIVE_API_SMOKE=1 pytest tests/test_live_smoke.py -v
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

LIVE_ENABLED = os.getenv("RUN_LIVE_API_SMOKE") == "1"


@pytest.mark.skipif(
    not LIVE_ENABLED,
    reason="Live API smoke test is skipped by default (set RUN_LIVE_API_SMOKE=1 to run).",
)
def test_live_route_and_recommend_smoke():
    """Verify live Nominatim + OSRM + Open-Elevation integration via /api/v1/recommend."""
    from app.main import app

    with TestClient(app) as client:
        geo = client.get("/api/v1/geocode", params={"place": "Pune, India"})
        assert geo.status_code == 200
        gdata = geo.json()
        assert 17.0 < gdata["lat"] < 20.0

        rec = client.post(
            "/api/v1/recommend",
            json={
                "route": {
                    "start_lat": 18.5204,
                    "start_lon": 73.8567,
                    "end_lat": 19.0760,
                    "end_lon": 72.8777,
                },
                "driving_style": "normal",
                "num_passengers": 2,
                "ac_on": True,
                "reserve_pct": 10.0,
            },
        )
        assert rec.status_code == 200
        body = rec.json()
        assert body["route_distance_km"] > 100.0
        assert len(body["recommendations"]) > 0
