"""
Phase 6 model research tests:
  - 6.1 sensitivity analysis script output
  - 6.3 per-segment speeds from road class (simulator + OSRM annotation parsing)
  - 6.4 wind speed and direction (weather parsing + route bearing + headwind override)
  - 6.5 monotonic constraints, sorted quantiles, route-derived features, MC comparison
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from app.core.ml.train import FEATURE_COLS, _monotonic_cst
from app.core.simulator import EVSpecs, SegmentData, simulate_energy
from app.models import EVModel
from app.schemas import RecommendRequest, RouteCoords
from app.services.osrm_service import (
    interpolate_polyline,
    interpolate_segment_speeds,
    parse_osrm_geometry,
    summarize_speed_profile,
)
from app.services.recommend_service import recommend
from app.services.weather_service import (
    compute_headwind_mps,
    fetch_temperature,
    route_bearing_deg,
)


class TestSensitivityScript:
    def test_sensitivity_analysis_runs_and_writes_md(self, tmp_path):
        import sys
        scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import sensitivity_analysis

        out = tmp_path / "sens.md"
        res = sensitivity_analysis.run_sensitivity_analysis(out)
        assert out.exists()
        text = out.read_text(encoding="utf-8")
        assert "Rolling resistance" in text
        assert len(res["oat_rows"]) >= 9
        assert res["mc_summary"]["n_mc"] == 1000


class TestPerSegmentSpeed:
    def test_segment_speed_affects_simulation_energy(self):
        ev = EVSpecs(
            battery_capacity_kwh=45.0,
            usable_battery_kwh=42.75,
            kerb_weight_kg=1410.0,
            drag_coefficient=0.32,
            frontal_area_m2=2.35,
            motor_power_kw=130.0,
        )
        uniform = simulate_energy(
            ev,
            segments=[SegmentData(0.0, 20_000.0)] * 2,
            avg_speed_kmh=65.0,
            temperature_c=28.0,
        )
        varied = simulate_energy(
            ev,
            segments=[
                SegmentData(0.0, 20_000.0, speed_kmh=30.0),
                SegmentData(0.0, 20_000.0, speed_kmh=100.0),
            ],
            avg_speed_kmh=65.0,
            temperature_c=28.0,
        )
        assert varied.total_wh_per_km != uniform.total_wh_per_km
        assert varied.aero_wh_per_km > uniform.aero_wh_per_km

    def test_osrm_annotations_mapped_to_segments_and_fractions(self):
        # 2 raw edges (~5 km urban @ 10 m/s = 36 km/h, ~5 km highway @ 30 m/s = 108 km/h)
        coords = [[73.0, 18.0], [73.045, 18.0], [73.090, 18.0]]
        data = {
            "routes": [{
                "distance": 9500.0,
                "duration": 633.0,
                "geometry": {"type": "LineString", "coordinates": coords},
                "legs": [{
                    "annotation": {
                        "speed": [10.0, 30.0],
                        "distance": [4750.0, 4750.0],
                    }
                }],
            }]
        }
        parsed = parse_osrm_geometry(data)
        assert parsed["edge_speeds_mps"] == [10.0, 30.0]
        wps = interpolate_polyline(parsed["coordinates"], segment_m=500.0)
        seg_spds = interpolate_segment_speeds(
            parsed["coordinates"], wps, parsed["edge_speeds_mps"], parsed["edge_distances_m"], 60.0
        )
        assert len(seg_spds) == len(wps) - 1
        assert min(seg_spds) == pytest.approx(36.0, abs=0.5)
        assert max(seg_spds) == pytest.approx(108.0, abs=0.5)

        summary = summarize_speed_profile(seg_spds, wps)
        assert summary["urban_fraction"] == pytest.approx(0.5, abs=0.1)
        assert summary["highway_fraction"] == pytest.approx(0.5, abs=0.1)
        assert summary["speed_std_kmh"] > 25.0


class TestWindSupport:
    def test_route_bearing_and_headwind_projection(self):
        b_north = route_bearing_deg(18.0, 73.0, 19.0, 73.0)
        b_east = route_bearing_deg(18.0, 73.0, 18.0, 74.0)
        assert b_north == pytest.approx(0.0, abs=1.0)
        assert b_east == pytest.approx(90.0, abs=1.0)

        # Wind FROM North (0 deg) when driving North -> pure headwind (+10 m/s)
        assert compute_headwind_mps(10.0, 0.0, b_north) == pytest.approx(10.0, abs=0.2)
        # Wind FROM South (180 deg) when driving North -> pure tailwind (-10 m/s)
        assert compute_headwind_mps(10.0, 180.0, b_north) == pytest.approx(-10.0, abs=0.2)
        # Wind FROM North (0 deg) when driving East -> crosswind (~0 m/s)
        assert compute_headwind_mps(10.0, 0.0, b_east) == pytest.approx(0.0, abs=0.2)

    def test_fetch_temperature_parses_wind(self, monkeypatch):
        monkeypatch.setenv("OPENWEATHER_API_KEY", "test-key")

        async def fake_weather(_url, _params):
            return {"main": {"temp": 31.4}, "wind": {"speed": 6.5, "deg": 225.0}}

        with patch("app.services.weather_service._weather_get", side_effect=fake_weather):
            wx = asyncio.run(fetch_temperature(18.5, 73.8))
        assert wx["fallback"] is False
        assert wx["temperature_c"] == pytest.approx(31.4)
        assert wx["wind_speed_mps"] == pytest.approx(6.5)
        assert wx["wind_direction_deg"] == pytest.approx(225.0)

    def test_recommend_wind_override_changes_energy(self, tmp_path):
        from app.models import Base
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        eng = create_engine(f"sqlite:///{tmp_path / 'wind.db'}")
        Base.metadata.create_all(eng)
        Sess = sessionmaker(bind=eng)
        db_session = Sess()
        try:
            ev = EVModel(
                model_name="WindTest EV", body_type="suv", seats=5,
                claimed_range_km=400.0, claimed_cycle="MIDC",
                battery_capacity_kwh=50.0, usable_battery_kwh=47.5,
                kerb_weight_kg=1600.0, drag_coefficient=0.33,
                frontal_area_m2=2.45, motor_power_kw=130.0,
                spec_source_url="https://example.com",
            )
            db_session.add(ev)
            db_session.commit()

            route_info = {
                "distance_km": 100.0,
                "duration_s": 4500.0,
                "avg_speed_kmh": 80.0,
                "elevation_gain_m": 0.0,
                "elevation_loss_m": 0.0,
                "start_elevation_m": 0.0,
                "end_elevation_m": 0.0,
                "temperature_c": 28.0,
                "wind_speed_mps": 0.0,
                "wind_direction_deg": None,
                "headwind_mps": 0.0,
                "route_bearing_deg": 0.0,  # driving North
                "waypoints": [],
                "profile": [],
                "gradient_segments": [(0.0, 50_000.0), (0.0, 50_000.0)],
                "segment_speeds_kmh": [40.0, 100.0],
                "fallback_warnings": [],
            }

            calm_req = RecommendRequest(
                route=RouteCoords(start_lat=18.0, start_lon=73.0, end_lat=19.0, end_lon=73.0),
                wind_speed_mps=0.0, wind_direction_deg=0.0,
            )
            head_req = RecommendRequest(
                route=RouteCoords(start_lat=18.0, start_lon=73.0, end_lat=19.0, end_lon=73.0),
                wind_speed_mps=12.0, wind_direction_deg=0.0,
            )
            calm_res = recommend(calm_req, db_session, route_info=route_info)
            head_res = recommend(head_req, db_session, route_info=route_info)

            assert head_res.headwind_mps == pytest.approx(12.0)
            assert head_res.recommendations[0].energy_wh_per_km > calm_res.recommendations[0].energy_wh_per_km
        finally:
            db_session.close()
            eng.dispose()


class TestMLResearchAlignment:
    def test_monotonic_constraints_match_feature_cols(self):
        cst_e = _monotonic_cst(FEATURE_COLS, "energy")
        cst_r = _monotonic_cst(FEATURE_COLS, "ratio")
        assert len(cst_e) == len(FEATURE_COLS)
        assert cst_e[FEATURE_COLS.index("kerb_weight_kg")] == 1
        assert cst_e[FEATURE_COLS.index("headwind_mps")] == 1
        assert all(v == 0 for v in cst_r)
