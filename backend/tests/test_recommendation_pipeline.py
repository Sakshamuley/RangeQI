"""
Phase 6 tests: recommendation endpoint and pipeline.

All external HTTP calls are mocked (OSRM, Open-Elevation, OpenWeatherMap,
Nominatim). The ML predictor is replaced with a stub that returns fixed
quantiles so tests are deterministic.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.core.simulator import SegmentData
from app.database import get_db
from app.models import Base, EVModel
from app.services.recommend_service import (
    ELECTRICITY_PRICE_INR_PER_KWH,
    GRID_EMISSION_KG_CO2_PER_KWH,
    PETROL_EMISSION_KG_CO2_PER_L,
    _carbon,
    _evaluate_ev,
    _verdict,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# ── Test DB fixture ────────────────────────────────────────────────────────────

@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,   # all threads share one in-memory connection
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed one EV per relevant body type for testing
    evs = [
        EVModel(
            model_name="MG Comet EV", body_type="hatchback", seats=4,
            claimed_range_km=230, claimed_cycle="MIDC", battery_capacity_kwh=17.3,
            usable_battery_kwh=16.44, kerb_weight_kg=1045, drag_coefficient=0.35,
            frontal_area_m2=2.05, motor_power_kw=42, drag_coefficient_assumed=True,
            frontal_area_assumed=True, usable_battery_assumed=True,
            drivetrain_eff_assumed=True, regen_eff_assumed=True, price_assumed=True,
            spec_source_url="https://example.com",
        ),
        EVModel(
            model_name="Tata Nexon EV 45 kWh", body_type="compact_suv", seats=5,
            claimed_range_km=489, claimed_cycle="MIDC", battery_capacity_kwh=45.0,
            usable_battery_kwh=42.75, kerb_weight_kg=1410, drag_coefficient=0.32,
            frontal_area_m2=2.35, motor_power_kw=130, drag_coefficient_assumed=True,
            frontal_area_assumed=True, usable_battery_assumed=True,
            drivetrain_eff_assumed=True, regen_eff_assumed=True, price_assumed=True,
            spec_source_url="https://example.com",
        ),
        EVModel(
            model_name="Tata Harrier EV AWD", body_type="suv", seats=5,
            claimed_range_km=622, claimed_cycle="MIDC", battery_capacity_kwh=75.0,
            usable_battery_kwh=71.25, kerb_weight_kg=2150, drag_coefficient=0.33,
            frontal_area_m2=2.65, motor_power_kw=170, drag_coefficient_assumed=True,
            frontal_area_assumed=True, usable_battery_assumed=True,
            drivetrain_eff_assumed=True, regen_eff_assumed=True, price_assumed=True,
            spec_source_url="https://example.com",
        ),
    ]
    for ev in evs:
        session.add(ev)
    session.commit()

    yield session
    session.close()


@pytest.fixture
def client(db):
    """
    Minimal FastAPI app (no lifespan) with DB overridden to the in-memory
    test session.  This matches the Phase 1/2 test pattern and avoids the
    lifespan's seed_ev_models call touching the real rangeiq.db file.
    """
    from app.api.routes import router as api_router
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(api_router, prefix="/api")
    test_app.dependency_overrides[get_db] = lambda: db

    with TestClient(test_app) as c:
        yield c


def _ml_stub(n: int):
    """Deterministic ML quantile stub sized to `n` candidate EVs."""
    return ([110.0] * n, [135.0] * n, [165.0] * n, True, [])


# ── Mock route info ────────────────────────────────────────────────────────────

MOCK_ROUTE_INFO = {
    "distance_km": 150.0,
    "duration_s": 7200.0,
    "avg_speed_kmh": 75.0,
    "elevation_gain_m": 500.0,
    "elevation_loss_m": 450.0,
    "start_elevation_m": 560.0,
    "end_elevation_m": 10.0,
    "temperature_c": 28.0,
    "waypoints": [{"lat": 18.52, "lon": 73.86}, {"lat": 19.07, "lon": 72.87}],
    "profile": [{"distance_km": 0, "elevation_m": 560, "gradient": 0}],
    "gradient_segments": [(0.0, 500_000.0 / 20)] * 20,   # 20 flat-ish segments
    "fallback_warnings": [],
    "route_fallback": False,
    "elevation_fallback": False,
    "weather_fallback": False,
}


def _mock_ml_pred():
    """Return a fixed ML prediction stub."""
    from app.core.ml.predict import QuantilePrediction
    pred = QuantilePrediction(
        p10_wh_per_km=110.0,   # efficient case (→ longer range)
        p50_wh_per_km=135.0,   # expected
        p90_wh_per_km=165.0,   # worst case (→ shorter range)
        source="ml",
    )
    return pred


# ── 1. Utility functions ──────────────────────────────────────────────────────

class TestVerdict:
    def test_suitable_when_p10_ge_required(self):
        assert _verdict(p10_range=200, p50_range=250, required_km=190) == "Suitable"

    def test_marginal_when_p50_ge_required_p10_lt(self):
        assert _verdict(p10_range=100, p50_range=200, required_km=150) == "Marginal"

    def test_not_suitable_when_p50_lt_required(self):
        assert _verdict(p10_range=80, p50_range=120, required_km=150) == "Not suitable"

    def test_exactly_at_boundary_suitable(self):
        assert _verdict(p10_range=150, p50_range=200, required_km=150) == "Suitable"

    def test_exactly_at_boundary_marginal(self):
        assert _verdict(p10_range=140, p50_range=150, required_km=150) == "Marginal"


class TestCarbon:
    def test_ev_co2_calculated(self):
        c = _carbon(trip_energy_kwh=30.0, trip_distance_km=150.0)
        expected_ev_co2 = 30.0 * GRID_EMISSION_KG_CO2_PER_KWH
        assert abs(c.ev_co2_kg - expected_ev_co2) < 0.01

    def test_petrol_co2_calculated(self):
        c = _carbon(trip_energy_kwh=30.0, trip_distance_km=150.0)
        litres = 150.0 / 15.0   # PETROL_KM_PER_L = 15
        expected = litres * PETROL_EMISSION_KG_CO2_PER_L
        assert abs(c.petrol_co2_kg - expected) < 0.01

    def test_ev_cost_calculated(self):
        c = _carbon(trip_energy_kwh=30.0, trip_distance_km=150.0)
        expected = 30.0 * ELECTRICITY_PRICE_INR_PER_KWH
        assert abs(c.ev_cost_inr - expected) < 0.01

    def test_label_is_illustrative(self):
        c = _carbon(10.0, 100.0)
        assert c.label == "illustrative"


# ── 2. _evaluate_ev ───────────────────────────────────────────────────────────

class TestEvaluateEv:
    def _fake_req(self):
        class R:
            driving_style = "normal"
            num_passengers = 2
            ac_on = True
            round_trip = False
        return R()

    def test_returns_ev_recommend_result(self, db):
        from app.schemas import EVRecommendResult
        ev_row = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        segs = [SegmentData(gradient=0.0, length_m=7500.0)] * 20
        route_info = dict(MOCK_ROUTE_INFO)

        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            mock_pred.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            result = _evaluate_ev(
                ev_row, segs, route_info, self._fake_req(),
                required_km=165.0, trip_distance_km=150.0, warnings_out=[],
            )
        assert isinstance(result, EVRecommendResult)
        assert result.model_name == "Tata Nexon EV 45 kWh"

    def test_verdict_not_suitable_for_short_range_ev(self, db):
        ev_row = db.query(EVModel).filter(EVModel.model_name == "MG Comet EV").first()
        segs = [SegmentData(gradient=0.0, length_m=7500.0)] * 20
        route_info = dict(MOCK_ROUTE_INFO)

        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            mock_pred.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            result = _evaluate_ev(
                ev_row, segs, route_info, self._fake_req(),
                required_km=165.0, trip_distance_km=150.0, warnings_out=[],
            )
        # MG Comet: usable=16.44 kWh / 0.135 kWh/km ≈ 121 km range → Not suitable for 165 km
        assert result.verdict == "Not suitable"

    def test_quantile_ordering_in_predicted_range(self, db):
        ev_row = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        segs = [SegmentData(gradient=0.0, length_m=7500.0)] * 20
        route_info = dict(MOCK_ROUTE_INFO)

        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            mock_pred.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            result = _evaluate_ev(
                ev_row, segs, route_info, self._fake_req(),
                required_km=165.0, trip_distance_km=150.0, warnings_out=[],
            )
        # p10 (conservative) ≤ p50 (expected) ≤ p90 (optimistic)
        assert result.predicted_range.p10 <= result.predicted_range.p50
        assert result.predicted_range.p50 <= result.predicted_range.p90

    def test_trip_energy_positive(self, db):
        ev_row = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        segs = [SegmentData(gradient=0.0, length_m=7500.0)] * 20
        route_info = dict(MOCK_ROUTE_INFO)

        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            mock_pred.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            result = _evaluate_ev(
                ev_row, segs, route_info, self._fake_req(),
                required_km=165.0, trip_distance_km=150.0, warnings_out=[],
            )
        assert result.trip_energy_kwh > 0.0

    def test_round_trip_larger_required_km(self, db):
        ev_row = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        segs = [SegmentData(gradient=0.0, length_m=7500.0)] * 20
        route_info = dict(MOCK_ROUTE_INFO)

        class _OneWay:
            driving_style = "normal"
            num_passengers = 2
            ac_on = True
            round_trip = False

        class _RoundTrip:
            driving_style = "normal"
            num_passengers = 2
            ac_on = True
            round_trip = True

        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            mock_pred.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            r_one = _evaluate_ev(
                ev_row, segs, route_info, _OneWay(),
                required_km=165.0, trip_distance_km=150.0, warnings_out=[],
            )
            r_rt = _evaluate_ev(
                ev_row, segs, route_info, _RoundTrip(),
                required_km=330.0, trip_distance_km=300.0, warnings_out=[],
            )
        assert r_rt.trip_energy_kwh > r_one.trip_energy_kwh


# ── 3. POST /api/recommend via TestClient ─────────────────────────────────────

class TestRecommendEndpoint:
    """Integration tests — mock all external HTTP calls."""

    def _base_body(self):
        return {
            "route": {
                "start_lat": 18.5204, "start_lon": 73.8567,
                "end_lat": 19.0760, "end_lon": 72.8777,
            },
            "driving_style": "normal",
            "num_passengers": 2,
            "ac_on": True,
            "reserve_pct": 10.0,
            "round_trip": False,
        }

    def test_returns_200(self, client, db):
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json=self._base_body())
        assert resp.status_code == 200

    def test_response_has_required_fields(self, client, db):
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json=self._base_body())
        data = resp.json()
        for key in ("scan_id", "trip_distance_km", "required_km",
                    "feasible_count", "recommendations"):
            assert key in data, f"Missing key: {key}"

    def test_recommendations_sorted_by_verdict_then_margin(self, client, db):
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={**self._base_body(), "rank_by": "margin"})
        recs = resp.json()["recommendations"]
        tier = {"Suitable": 0, "Marginal": 1, "Not suitable": 2}
        for i in range(len(recs) - 1):
            t_curr = tier[recs[i]["verdict"]]
            t_next = tier[recs[i + 1]["verdict"]]
            if t_curr == t_next:
                assert recs[i]["range_margin_km"] >= recs[i + 1]["range_margin_km"] or \
                       recs[i].get("tie_group") == recs[i + 1].get("tie_group"), \
                    "Within same tier, should be sorted by descending margin (or same tie group)"
            else:
                assert t_curr <= t_next, "Tiers must be in Suitable→Marginal→Not suitable order"

    def test_body_type_filter(self, client, db):
        body = self._base_body()
        body["body_type"] = "hatchback"
        n_match = db.query(EVModel).filter(EVModel.body_type == "hatchback").count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_match)):
            resp = client.post("/api/recommend", json=body)
        recs = resp.json()["recommendations"]
        assert len(recs) == n_match
        assert all(r["body_type"] == "hatchback" for r in recs)

    def test_reserve_pct_affects_required_km(self, client, db):
        n_evs = db.query(EVModel).count()
        body_10 = {**self._base_body(), "reserve_pct": 10.0}
        body_20 = {**self._base_body(), "reserve_pct": 20.0}
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            r10 = client.post("/api/recommend", json=body_10).json()
            r20 = client.post("/api/recommend", json=body_20).json()
        assert r20["required_km"] > r10["required_km"]

    def test_round_trip_doubles_trip_distance(self, client, db):
        n_evs = db.query(EVModel).count()
        body_ow = {**self._base_body(), "round_trip": False}
        body_rt = {**self._base_body(), "round_trip": True}
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            r_ow = client.post("/api/recommend", json=body_ow).json()
            r_rt = client.post("/api/recommend", json=body_rt).json()
        assert abs(r_rt["trip_distance_km"] - 2 * r_ow["trip_distance_km"]) < 0.1

    def test_per_result_has_energy_breakdown(self, client, db):
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json=self._base_body())
        for r in resp.json()["recommendations"]:
            bd = r["energy_breakdown"]
            for term in ("aero_wh_per_km", "rolling_wh_per_km", "gradient_wh_per_km",
                         "inertia_wh_per_km", "regen_wh_per_km", "auxiliary_wh_per_km",
                         "hvac_wh_per_km", "total_wh_per_km"):
                assert term in bd, f"Missing breakdown term: {term}"

    def test_fallback_warnings_surfaced(self, client, db):
        n_evs = db.query(EVModel).count()
        route_with_warning = dict(MOCK_ROUTE_INFO,
                                  fallback_warnings=["Weather API unavailable; using season average."],
                                  weather_fallback=True)
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=route_with_warning)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json=self._base_body())
        assert len(resp.json()["fallback_warnings"]) > 0

    def test_scan_id_returned_and_persisted(self, client, db):
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json=self._base_body())
        scan_id = resp.json()["scan_id"]
        assert scan_id is not None
        # Verify scan is in DB
        from app.models import PredictionScan
        scan = db.query(PredictionScan).filter(PredictionScan.id == scan_id).first()
        assert scan is not None

    def test_null_price_warning_when_price_filter_applied(self, client, db):
        n_evs = db.query(EVModel).count()
        body = {**self._base_body(), "price_min_lakh": 10.0, "price_max_lakh": 50.0}
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json=body)
        assert resp.status_code == 200
        data = resp.json()
        # All candidate prices are NULL → do NOT wipe out results; skip price filter and warn clearly
        assert len(data["recommendations"]) == n_evs
        warnings = data["fallback_warnings"]
        assert any("price filter could not be applied" in w.lower() for w in warnings)


# ── 4. POST /api/predict ──────────────────────────────────────────────────────

class TestPredictEndpoint:
    def test_predict_with_distance_only(self, client, db):
        ev = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        with patch("app.services.recommend_service._get_predictor") as mp:
            mp.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            resp = client.post("/api/predict", json={
                "ev_model_ids": [ev.id],
                "daily_distance_km": 100.0,
            })
        assert resp.status_code == 200
        data = resp.json()
        assert "predictions" in data
        assert len(data["predictions"]) == 1

    def test_predict_unknown_ev_returns_404(self, client):
        resp = client.post("/api/predict", json={
            "ev_model_ids": [99999],
            "daily_distance_km": 100.0,
        })
        assert resp.status_code == 404

    def test_predict_missing_both_distance_and_route_returns_400(self, client, db):
        ev = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        resp = client.post("/api/predict", json={"ev_model_ids": [ev.id]})
        assert resp.status_code in (400, 422)


# ── 5. GET /api/geocode ───────────────────────────────────────────────────────

class TestGeocodeEndpoint:
    def test_geocode_success(self, client):
        with patch("app.api.routes.geocode",
                   new=AsyncMock(return_value=(18.5204, 73.8567))):
            resp = client.get("/api/geocode?place=Pune")
        assert resp.status_code == 200
        data = resp.json()
        assert "lat" in data and "lon" in data

    def test_geocode_not_found_returns_404(self, client):
        with patch("app.api.routes.geocode",
                   side_effect=ValueError("Location not found: 'xyzzy123'")):
            resp = client.get("/api/geocode?place=xyzzy123")
        assert resp.status_code == 404


# ── 6. Phase 6: Ranking rules ─────────────────────────────────────────────────

class TestPhase6Ranking:
    """Tests for marginal_count, tie groups, closest EVs, and tiebreaking."""

    def _make_ev_result(self, verdict, margin_km, trip_energy_kwh=10.0, price=None, ev_id=None):
        from app.schemas import CarbonComparison, EnergyTermBreakdown, EVRecommendResult, RangeQuantiles
        return EVRecommendResult(
            ev_model_id=ev_id or hash(verdict + str(margin_km)) % 10000,
            model_name=f"EV_{verdict}_{margin_km}",
            variant=None,
            body_type="hatchback",
            ex_showroom_price_lakh=price,
            price_assumed=True,
            claimed_range_km=200.0,
            claimed_cycle="MIDC",
            predicted_range=RangeQuantiles(p10=100.0, p50=150.0, p90=200.0),
            verdict=verdict,
            range_margin_km=margin_km,
            range_margin_pct=margin_km / 150.0 * 100,
            trip_energy_kwh=trip_energy_kwh,
            energy_wh_per_km=100.0,
            trip_cost_inr=80.0,
            energy_breakdown=EnergyTermBreakdown(
                aero_wh_per_km=20.0, rolling_wh_per_km=15.0,
                gradient_wh_per_km=0.0, inertia_wh_per_km=10.0,
                regen_wh_per_km=-5.0, auxiliary_wh_per_km=10.0,
                hvac_wh_per_km=5.0, total_wh_per_km=55.0,
            ),
            carbon=CarbonComparison(
                ev_co2_kg=5.0, petrol_co2_kg=23.0, co2_saved_kg=18.0,
                ev_cost_inr=80.0, petrol_cost_inr=1000.0, cost_saved_inr=920.0,
                trip_distance_km=100.0, trip_energy_kwh=10.0,
            ),
        )

    def test_feasible_count_only_suitable(self):
        """feasible_count must count only Suitable, not Marginal."""
        from app.services.recommend_service import _assign_tie_groups, _sort_with_tiebreak
        results = [
            self._make_ev_result("Suitable", 20.0, ev_id=1),
            self._make_ev_result("Marginal", 5.0, ev_id=2),
            self._make_ev_result("Not suitable", -10.0, ev_id=3),
        ]
        results = _assign_tie_groups(results)
        results = _sort_with_tiebreak(results)
        feasible = sum(1 for r in results if r.verdict == "Suitable")
        marginal  = sum(1 for r in results if r.verdict == "Marginal")
        assert feasible == 1
        assert marginal == 1

    def test_marginal_count_in_response(self, client, db):
        """RecommendResponse must include marginal_count."""
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {
                    "start_lat": 18.5204, "start_lon": 73.8567,
                    "end_lat": 19.0760, "end_lon": 72.8777,
                },
                "driving_style": "normal",
                "num_passengers": 2,
                "ac_on": True,
                "reserve_pct": 10.0,
                "round_trip": False,
            })
        data = resp.json()
        assert "marginal_count" in data, "Response must include marginal_count"
        assert isinstance(data["marginal_count"], int)

    def test_tie_groups_assigned(self):
        """EVs whose P10 relative margins differ by < TIE_MARGIN_REL (0.05) share a tie_group."""
        from app.services.recommend_service import TIE_MARGIN_REL, _assign_tie_groups
        assert TIE_MARGIN_REL == pytest.approx(0.05)
        results = [
            self._make_ev_result("Suitable", 20.0, ev_id=1),    # 20 / 200 = 10.0%
            self._make_ev_result("Suitable", 28.0, ev_id=2),    # 28 / 200 = 14.0% (diff 4.0% < 5%)
            self._make_ev_result("Suitable", 45.0, ev_id=3),    # 45 / 200 = 22.5% (diff vs anchor >= 5%)
        ]
        results = _assign_tie_groups(results, required_km=200.0)
        by_id = {r.ev_model_id: r for r in results}
        assert by_id[1].tie_group == by_id[2].tie_group, (
            "EVs within 5% of required_km should share tie_group"
        )
        assert by_id[3].tie_group != by_id[1].tie_group, (
            "EV differing by >= 5% of required_km should be in a different tie_group"
        )

    def test_tie_threshold_scales_with_required_distance(self):
        """Relative threshold (0.05 * required_km) depends on required distance, not fixed 0.05 km."""
        from app.services.recommend_service import _assign_tie_groups
        # Gap of 6 km: < 5% of 200 km (10 km) -> same group; >= 5% of 100 km (5 km) -> different groups
        ev_a = self._make_ev_result("Suitable", 16.0, ev_id=1)
        ev_b = self._make_ev_result("Suitable", 10.0, ev_id=2)

        grouped_long = {r.ev_model_id: r.tie_group for r in _assign_tie_groups([ev_a, ev_b], required_km=200.0)}
        grouped_short = {r.ev_model_id: r.tie_group for r in _assign_tie_groups([ev_a, ev_b], required_km=100.0)}
        assert grouped_long[1] == grouped_long[2]
        assert grouped_short[1] != grouped_short[2]

    def test_p10_margin_matches_paper_and_p50_separate(self, db):
        """range_margin_km/pct use P10 conservative range; p50_margin_km/pct are reported separately."""
        ev_row = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        segs = [SegmentData(gradient=0.0, length_m=7500.0)] * 20
        route_info = dict(MOCK_ROUTE_INFO)

        class _Req:
            driving_style = "normal"
            num_passengers = 2
            ac_on = True
            round_trip = False

        required_km = 200.0
        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            mock_pred.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            result = _evaluate_ev(
                ev_row, segs, route_info, _Req(),
                required_km=required_km, trip_distance_km=150.0, warnings_out=[],
            )
        expected_p10_margin = round(result.predicted_range.p10 - required_km, 1)
        expected_p10_pct = round((result.predicted_range.p10 - required_km) / required_km * 100.0, 1)
        expected_p50_margin = round(result.predicted_range.p50 - required_km, 1)

        assert result.range_margin_km == pytest.approx(expected_p10_margin, abs=0.2)
        assert result.range_margin_pct == pytest.approx(expected_p10_pct, abs=0.2)
        assert result.p50_margin_km == pytest.approx(expected_p50_margin, abs=0.2)
        assert result.p50_margin_km > result.range_margin_km

    def test_rank_by_energy_within_suitable_keeps_tiers(self):
        """rank_by='energy' sorts Suitable EVs by trip_energy_kwh ascending; Marginal/Not suitable keep tiers."""
        from app.services.recommend_service import _assign_tie_groups, _sort_with_tiebreak
        results = [
            self._make_ev_result("Suitable", 60.0, trip_energy_kwh=25.0, price=30.0, ev_id=1),
            self._make_ev_result("Suitable", 20.0, trip_energy_kwh=14.0, price=20.0, ev_id=2),
            self._make_ev_result("Marginal", -2.0, trip_energy_kwh=10.0, price=10.0, ev_id=3),
            self._make_ev_result("Not suitable", -30.0, trip_energy_kwh=9.0, price=8.0, ev_id=4),
        ]
        results = _assign_tie_groups(results, required_km=200.0)
        sorted_res = _sort_with_tiebreak(results, rank_by="energy")
        assert [r.ev_model_id for r in sorted_res] == [2, 1, 3, 4]

    def test_rank_by_price_within_suitable_null_last_and_keeps_tiers(self):
        """rank_by='price' sorts Suitable EVs by price asc (null last); Marginal/Not suitable keep tiers."""
        from app.services.recommend_service import _assign_tie_groups, _sort_with_tiebreak
        results = [
            self._make_ev_result("Suitable", 50.0, trip_energy_kwh=20.0, price=None, ev_id=1),
            self._make_ev_result("Suitable", 40.0, trip_energy_kwh=18.0, price=24.0, ev_id=2),
            self._make_ev_result("Suitable", 15.0, trip_energy_kwh=22.0, price=15.0, ev_id=3),
            self._make_ev_result("Marginal", -2.0, trip_energy_kwh=12.0, price=9.0, ev_id=4),
            self._make_ev_result("Not suitable", -25.0, trip_energy_kwh=10.0, price=7.0, ev_id=5),
        ]
        results = _assign_tie_groups(results, required_km=200.0)
        sorted_res = _sort_with_tiebreak(results, rank_by="price")
        assert [r.ev_model_id for r in sorted_res] == [3, 2, 1, 4, 5]

    def test_different_tiers_different_groups(self):
        """EVs in different verdict tiers always get different tie_group."""
        from app.services.recommend_service import _assign_tie_groups
        results = [
            self._make_ev_result("Suitable", 10.0, ev_id=1),
            self._make_ev_result("Marginal", 10.0, ev_id=2),  # same margin, different tier
        ]
        results = _assign_tie_groups(results)
        by_id = {r.ev_model_id: r for r in results}
        assert by_id[1].tie_group != by_id[2].tie_group, (
            "Different verdict tiers must have different tie_group even if margin is same"
        )

    def test_tiebreak_by_energy_then_price(self):
        """Within same tie group, sort by trip_energy_kwh then price."""
        from app.services.recommend_service import _assign_tie_groups, _sort_with_tiebreak
        # Two Suitable EVs with almost identical margins (same tie group)
        results = [
            self._make_ev_result("Suitable", 10.02, trip_energy_kwh=15.0, price=50.0, ev_id=1),
            self._make_ev_result("Suitable", 10.00, trip_energy_kwh=12.0, price=60.0, ev_id=2),
        ]
        results = _assign_tie_groups(results)
        results = _sort_with_tiebreak(results)
        # ev_id=2 has lower energy → should come first
        assert results[0].ev_model_id == 2, (
            "EV with lower trip_energy_kwh should come first within tie group"
        )

    def test_tiebreak_null_price_last(self):
        """EV with null price comes last within tie group."""
        from app.services.recommend_service import _assign_tie_groups, _sort_with_tiebreak
        results = [
            self._make_ev_result("Suitable", 10.0, trip_energy_kwh=12.0, price=None, ev_id=1),
            self._make_ev_result("Suitable", 10.02, trip_energy_kwh=12.0, price=40.0, ev_id=2),
        ]
        results = _assign_tie_groups(results)
        results = _sort_with_tiebreak(results)
        # price=40 should come before price=None
        priced = next(r for r in results if r.ev_model_id == 2)
        null_p = next(r for r in results if r.ev_model_id == 1)
        assert results.index(priced) < results.index(null_p), (
            "EV with null price should come after EV with known price in same tie group"
        )

    def test_no_suitable_marks_closest(self):
        """When no EV is Suitable, mark 3 closest as is_closest=True."""
        from app.services.recommend_service import _mark_closest
        results = [
            self._make_ev_result("Not suitable", -5.0, ev_id=1),
            self._make_ev_result("Not suitable", -20.0, ev_id=2),
            self._make_ev_result("Not suitable", -3.0, ev_id=3),
            self._make_ev_result("Not suitable", -50.0, ev_id=4),
        ]
        results = _mark_closest(results, n=3)
        closest = [r for r in results if r.is_closest]
        # ev_ids 1, 2, 3 have margins -5, -20, -3 → closest are 1, 2, 3 (top 3 by margin)
        # Actually: -3 > -5 > -20 > -50, so closest 3 are ev_id=3, 1, 2
        assert len(closest) == 3
        closest_ids = {r.ev_model_id for r in closest}
        assert 3 in closest_ids and 1 in closest_ids and 2 in closest_ids

    def test_no_suitable_in_response(self, client, db):
        """When no EV is Suitable, fallback_warnings should mention it."""
        # Use very large required_km (small range) so all EVs are Not suitable
        # Set reserve_pct so required_km > any EV's range
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value={
                       **MOCK_ROUTE_INFO,
                       "distance_km": 999.0,  # huge distance → all Not suitable
                   })), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {
                    "start_lat": 18.5204, "start_lon": 73.8567,
                    "end_lat": 19.0760, "end_lon": 72.8777,
                },
                "driving_style": "normal",
                "num_passengers": 2,
                "ac_on": True,
                "reserve_pct": 10.0,
                "round_trip": False,
            })
        data = resp.json()
        assert data["feasible_count"] == 0
        # At least one warning about no suitable EVs
        assert any("No EV" in w or "Suitable" in w or "closest" in w.lower()
                   for w in data["fallback_warnings"])

    def test_response_has_tie_group_field(self, client, db):
        """Each recommendation should have a tie_group field."""
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {
                    "start_lat": 18.5204, "start_lon": 73.8567,
                    "end_lat": 19.0760, "end_lon": 72.8777,
                },
                "driving_style": "normal",
                "num_passengers": 2,
                "ac_on": True,
                "reserve_pct": 10.0,
                "round_trip": False,
            })
        data = resp.json()
        for r in data["recommendations"]:
            assert "tie_group" in r, "Each recommendation must have tie_group"
            assert "is_closest" in r, "Each recommendation must have is_closest"

    def test_empty_shortlist_returns_message(self, client):
        """Empty shortlist (no matching EVs) returns empty recommendations + warning."""
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=([], [], [], True, [])):
            resp = client.post("/api/recommend", json={
                "route": {
                    "start_lat": 18.5204, "start_lon": 73.8567,
                    "end_lat": 19.0760, "end_lon": 72.8777,
                },
                "body_type": "mpv",  # test DB fixture has hatchback, compact_suv, suv only
                "driving_style": "normal",
                "num_passengers": 2,
                "ac_on": True,
                "reserve_pct": 10.0,
                "round_trip": False,
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["recommendations"] == []
        assert data["feasible_count"] == 0
        assert data["marginal_count"] == 0
        assert any("no ev" in w.lower() for w in data["fallback_warnings"])

    def test_round_trip_ranking_and_counts(self, client, db):
        """Round trip doubles required_km and updates Suitable/Marginal/Not suitable verdicts."""
        n_evs = db.query(EVModel).count()
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            one_way = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "round_trip": False,
            }).json()
            round_trip = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "round_trip": True,
            }).json()
        assert abs(round_trip["required_km"] - 2 * one_way["required_km"]) < 0.2
        assert round_trip["feasible_count"] <= one_way["feasible_count"]

    def test_price_filter_with_published_prices_returns_matching_and_warns_null(self, client, db):
        """When some EVs have published prices, price filter returns matching priced EVs and excludes nulls with warning."""
        nexon = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        harrier = db.query(EVModel).filter(EVModel.model_name == "Tata Harrier EV AWD").first()
        nexon.ex_showroom_price_lakh = 16.99
        nexon.price_date = "2026-10"
        nexon.price_source_url = "https://example.com/nexon"
        nexon.price_assumed = False
        harrier.ex_showroom_price_lakh = 28.99
        harrier.price_assumed = False
        db.commit()

        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(1)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "price_min_lakh": 15.0,
                "price_max_lakh": 20.0,
            })
        assert resp.status_code == 200
        data = resp.json()
        assert [r["model_name"] for r in data["recommendations"]] == ["Tata Nexon EV 45 kWh"]
        assert data["recommendations"][0]["price_assumed"] is False
        assert data["recommendations"][0]["price_date"] == "2026-10"
        assert any("1 ev(s) excluded from price filter" in w.lower() for w in data["fallback_warnings"])

    def test_rank_by_price_with_all_null_prices_warns_and_uses_energy(self, client, db):
        """Explicit rank_by='price' when all candidate prices are NULL warns and sorts by energy."""
        n_evs = db.query(EVModel).count()
        short_route = {**MOCK_ROUTE_INFO, "distance_km": 40.0}
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=short_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "rank_by": "price",
            })
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["recommendations"]) == n_evs
        energies = [r["trip_energy_kwh"] for r in data["recommendations"]]
        assert energies == sorted(energies)
        assert any("ranking by price was requested" in w.lower() for w in data["fallback_warnings"])

    def test_price_filter_skipped_when_body_type_narrows_to_all_null_prices(self, client, db):
        """If body_type leaves only NULL-price EVs (even while other body types are priced), skip price filter and warn."""
        nexon = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        nexon.ex_showroom_price_lakh = 16.99
        nexon.price_assumed = False
        db.commit()

        n_hatch = db.query(EVModel).filter(EVModel.body_type == "hatchback").count()
        assert n_hatch > 0
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_hatch)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "body_type": "hatchback",
                "price_min_lakh": 10.0,
                "price_max_lakh": 50.0,
            })
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["recommendations"]) == n_hatch
        assert all(r["body_type"] == "hatchback" for r in data["recommendations"])
        assert any("price filter could not be applied" in w.lower() for w in data["fallback_warnings"])

    def test_recommend_endpoint_rank_by_price_and_energy(self, client, db):
        """POST /api/recommend honours rank_by='price' and 'energy' within Suitable tier."""
        n_evs = db.query(EVModel).count()
        comet = db.query(EVModel).filter(EVModel.model_name == "MG Comet EV").first()
        nexon = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        harrier = db.query(EVModel).filter(EVModel.model_name == "Tata Harrier EV AWD").first()
        comet.ex_showroom_price_lakh = 8.0
        nexon.ex_showroom_price_lakh = 16.0
        harrier.ex_showroom_price_lakh = 28.0
        db.commit()

        short_route = {**MOCK_ROUTE_INFO, "distance_km": 40.0}  # all Suitable
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=short_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            by_price = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "rank_by": "price",
            }).json()
            by_energy = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "rank_by": "energy",
            }).json()

        assert by_price["rank_by"] == "price"
        assert [r["model_name"] for r in by_price["recommendations"]] == [
            "MG Comet EV", "Tata Nexon EV 45 kWh", "Tata Harrier EV AWD"
        ]
        assert by_energy["rank_by"] == "energy"
        energies = [r["trip_energy_kwh"] for r in by_energy["recommendations"]]
        assert energies == sorted(energies)

    def test_recommend_default_rank_by_favors_price_when_present_else_energy(self, client, db):
        """Omitting rank_by defaults to 'energy' when all prices are NULL, and 'price' once any price exists."""
        n_evs = db.query(EVModel).count()
        short_route = {**MOCK_ROUTE_INFO, "distance_km": 40.0}
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=short_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            no_prices = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
            }).json()

            comet = db.query(EVModel).filter(EVModel.model_name == "MG Comet EV").first()
            comet.ex_showroom_price_lakh = 8.0
            db.commit()

            with_price = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
            }).json()
            explicit_margin = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "rank_by": "margin",
            }).json()

        assert no_prices["rank_by"] == "energy"
        assert with_price["rank_by"] == "price"
        assert explicit_margin["rank_by"] == "margin"

    def test_data_quality_notes_for_fallbacks_and_assumed_specs(self, client, db):
        """Response and EVs include structured data_quality notes for fallbacks and assumed specs."""
        n_evs = db.query(EVModel).count()
        route_with_fallbacks = {
            **MOCK_ROUTE_INFO,
            "fallback_warnings": [
                "OSRM unavailable; straight-line × 1.3 estimate used.",
                "Weather unavailable; seasonal average used.",
            ],
            "route_fallback": True,
            "elevation_fallback": False,
            "weather_fallback": True,
        }
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=route_with_fallbacks)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["data_quality"]["level"] == "low"
        assert len(data["data_quality"]["reasons"]) == 2
        ev_dq = data["recommendations"][0]["data_quality"]
        assert ev_dq["level"] == "low"
        assert len(ev_dq["reasons"]) == 3
        assert any("area" in w.lower() for w in data["recommendations"][0]["warnings"])

    def test_verdict_detail_needs_one_charge_stop_boundary(self):
        """needs_one_charge_stop iff p10_range < required_km <= 2 * p10_range."""
        from app.services.recommend_service import _verdict_detail

        assert _verdict_detail(p10_range=200.0, required_km=200.0) is None
        assert _verdict_detail(p10_range=250.0, required_km=200.0) is None
        assert _verdict_detail(p10_range=199.9, required_km=200.0) == "needs_one_charge_stop"
        assert _verdict_detail(p10_range=100.0, required_km=200.0) == "needs_one_charge_stop"
        assert _verdict_detail(p10_range=99.9, required_km=200.0) is None

    def test_recommend_returns_needs_one_charge_stop_detail(self, client, db):
        """POST /api/recommend sets verdict_detail='needs_one_charge_stop' only when 1 full charge stop covers required_km."""
        n_evs = db.query(EVModel).count()
        # With ml_p90=165 Wh/km:
        #   Comet (16.44 kWh)   -> p10 = 99.6 km  (needs >1 stop for 275 km) -> None
        #   Nexon (42.75 kWh)   -> p10 = 259.1 km (< 275, 2*259.1 >= 275)   -> needs_one_charge_stop
        #   Harrier (71.25 kWh) -> p10 = 431.8 km (>= 275)                  -> None
        route_250 = {**MOCK_ROUTE_INFO, "distance_km": 250.0}  # required_km = 275.0 (10% reserve)
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=route_250)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "reserve_pct": 10.0,
            })
        assert resp.status_code == 200
        by_name = {r["model_name"]: r for r in resp.json()["recommendations"]}
        assert by_name["MG Comet EV"]["verdict"] == "Not suitable"
        assert by_name["MG Comet EV"]["verdict_detail"] is None
        assert by_name["Tata Nexon EV 45 kWh"]["verdict"] in ("Marginal", "Not suitable")
        assert by_name["Tata Nexon EV 45 kWh"]["verdict_detail"] == "needs_one_charge_stop"
        assert by_name["Tata Harrier EV AWD"]["verdict"] == "Suitable"
        assert by_name["Tata Harrier EV AWD"]["verdict_detail"] is None

    def test_recommend_excludes_cars_with_fewer_seats_than_num_passengers(self, client, db):
        """num_passengers (including driver) must exclude cars with fewer seats."""
        n_fit = db.query(EVModel).filter(EVModel.seats >= 5).count()
        assert n_fit == 2  # Nexon (5) and Harrier (5); Comet has 4 seats
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(n_fit)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "num_passengers": 5,
            })
        assert resp.status_code == 200
        data = resp.json()
        names = [r["model_name"] for r in data["recommendations"]]
        assert "MG Comet EV" not in names
        assert set(names) == {"Tata Nexon EV 45 kWh", "Tata Harrier EV AWD"}
        assert any("seats" in w.lower() and "driver" in w.lower() for w in data["fallback_warnings"])

    def test_recommend_shows_clear_message_when_no_car_has_enough_seats(self, client, db):
        """When num_passengers exceeds every EV's seat count, return empty list + clear seat message."""
        with patch("app.api.routes.get_full_route",
                   new=AsyncMock(return_value=MOCK_ROUTE_INFO)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=_ml_stub(0)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "num_passengers": 7,
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["recommendations"] == []
        assert data["feasible_count"] == 0
        assert any("7" in w and "seat" in w.lower() and "driver" in w.lower() for w in data["fallback_warnings"])

    def test_predict_excludes_car_with_fewer_seats_and_warns(self, client, db):
        """POST /api/predict excludes requested EVs with fewer seats than num_passengers and warns."""
        comet = db.query(EVModel).filter(EVModel.model_name == "MG Comet EV").first()
        with patch("app.services.recommend_service._get_predictor") as mp:
            mp.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            resp = client.post("/api/predict", json={
                "ev_model_ids": [comet.id],
                "daily_distance_km": 100.0,
                "num_passengers": 5,
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["predictions"] == []
        assert any("seat" in w.lower() and "driver" in w.lower() for w in data["api_warnings"])

    def test_round_trip_helper_swaps_elevation_reverses_slopes_and_flips_headwind(self):
        """Return leg swaps gain/loss, reverses & negates slopes, and recalculates headwind."""
        from app.services.recommend_service import _build_return_route_and_segments

        segs = [
            SegmentData(gradient=0.04, length_m=5000.0, speed_kmh=40.0),
            SegmentData(gradient=0.02, length_m=10000.0, speed_kmh=80.0),
        ]
        route_info = {
            **MOCK_ROUTE_INFO,
            "elevation_gain_m": 400.0,
            "elevation_loss_m": 50.0,
            "start_elevation_m": 100.0,
            "end_elevation_m": 450.0,
            "route_bearing_deg": 90.0,      # heading East
            "wind_speed_mps": 6.0,
            "wind_direction_deg": 90.0,     # blowing FROM East -> +6 m/s headwind outward
            "headwind_mps": 6.0,
            "segment_speeds_kmh": [40.0, 80.0],
        }

        class _Req:
            wind_speed_mps = None
            wind_direction_deg = None

        ret_route, ret_segs = _build_return_route_and_segments(route_info, segs, _Req())

        assert ret_route["elevation_gain_m"] == 50.0
        assert ret_route["elevation_loss_m"] == 400.0
        assert ret_route["start_elevation_m"] == 450.0
        assert ret_route["end_elevation_m"] == 100.0
        assert ret_route["route_bearing_deg"] == pytest.approx(270.0)
        assert ret_route["headwind_mps"] == pytest.approx(-6.0, abs=0.01)
        assert [(s.gradient, s.length_m, s.speed_kmh) for s in ret_segs] == [
            (-0.02, 10000.0, 80.0),
            (-0.04, 5000.0, 40.0),
        ]

    def test_round_trip_energy_cost_and_range_match_separate_legs(self, db):
        """Round trip must NOT just double outward leg; energy/cost/carbon match outward + return."""
        ev_row = db.query(EVModel).filter(EVModel.model_name == "Tata Nexon EV 45 kWh").first()
        segs = [SegmentData(gradient=0.05, length_m=5000.0, speed_kmh=60.0)] * 10  # 50 km uphill
        route_info = {
            **MOCK_ROUTE_INFO,
            "distance_km": 50.0,
            "avg_speed_kmh": 60.0,
            "elevation_gain_m": 2500.0,
            "elevation_loss_m": 0.0,
            "start_elevation_m": 100.0,
            "end_elevation_m": 2600.0,
            "route_bearing_deg": 0.0,
            "wind_speed_mps": 8.0,
            "wind_direction_deg": 0.0,
            "headwind_mps": 8.0,
        }

        class _OneWay:
            driving_style = "normal"
            num_passengers = 2
            ac_on = True
            round_trip = False
            luggage_kg = 0.0
            wind_speed_mps = None
            wind_direction_deg = None

        class _RoundTrip(_OneWay):
            round_trip = True

        from app.services.recommend_service import _build_return_route_and_segments

        ret_route, ret_segs = _build_return_route_and_segments(route_info, segs, _OneWay())

        with patch("app.services.recommend_service._get_predictor") as mock_pred:
            # Make ML depend on headwind & gain so outward != return in predicted range too
            def _leg_pred(**kw):
                base = 140.0 + kw.get("elevation_gain_per_km", 0.0) * 1.2 + kw.get("headwind_mps", 0.0) * 2.0
                base = max(base, 50.0)
                return MagicMock(p10_wh_per_km=base - 15.0, p50_wh_per_km=base, p90_wh_per_km=base + 15.0, warnings=[])

            mock_pred.return_value = MagicMock(predict=lambda **kw: _leg_pred(**kw))
            r_out = _evaluate_ev(ev_row, segs, route_info, _OneWay(), required_km=55.0, trip_distance_km=50.0, warnings_out=[])
            r_ret = _evaluate_ev(ev_row, ret_segs, ret_route, _OneWay(), required_km=55.0, trip_distance_km=50.0, warnings_out=[])
            r_rt = _evaluate_ev(ev_row, segs, route_info, _RoundTrip(), required_km=110.0, trip_distance_km=100.0, warnings_out=[])

        # Must differ dramatically from simply doubling the uphill headwind outward leg
        assert r_rt.trip_energy_kwh < 0.85 * (2.0 * r_out.trip_energy_kwh)
        assert r_rt.trip_energy_kwh == pytest.approx(r_out.trip_energy_kwh + r_ret.trip_energy_kwh, abs=0.05)
        assert r_rt.trip_cost_inr == pytest.approx(r_rt.trip_energy_kwh * ELECTRICITY_PRICE_INR_PER_KWH, abs=0.05)
        assert r_rt.carbon.trip_energy_kwh == pytest.approx(r_rt.trip_energy_kwh, abs=0.01)
        assert r_rt.energy_wh_per_km == pytest.approx(0.5 * (r_out.energy_wh_per_km + r_ret.energy_wh_per_km), abs=0.2)
        # Round-trip range must reflect averaged outward + return Wh/km, not outward alone
        assert r_rt.predicted_range.p50 > r_out.predicted_range.p50

    def test_recommend_round_trip_calls_ml_for_both_legs_with_reversed_conditions(self, client, db):
        """POST /api/recommend with round_trip=True must predict outward and return legs separately."""
        n_evs = db.query(EVModel).count()
        seen_calls: list[dict] = []

        def _capture_vec(evs, route_info, req, segments=None):
            seen_calls.append({
                "gain": route_info["elevation_gain_m"],
                "loss": route_info["elevation_loss_m"],
                "headwind": route_info.get("headwind_mps"),
                "first_grad": segments[0].gradient if segments else None,
            })
            if len(seen_calls) == 1:
                return ([150.0] * len(evs), [180.0] * len(evs), [210.0] * len(evs), True, [])
            return ([90.0] * len(evs), [110.0] * len(evs), [130.0] * len(evs), True, [])

        asym_route = {
            **MOCK_ROUTE_INFO,
            "distance_km": 100.0,
            "elevation_gain_m": 600.0,
            "elevation_loss_m": 100.0,
            "start_elevation_m": 50.0,
            "end_elevation_m": 550.0,
            "route_bearing_deg": 90.0,
            "wind_speed_mps": 5.0,
            "wind_direction_deg": 90.0,
            "headwind_mps": 5.0,
            "gradient_segments": [(0.02, 50000.0), (0.01, 50000.0)],
        }
        with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=asym_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised", side_effect=_capture_vec):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
                "round_trip": True,
            })

        assert resp.status_code == 200
        assert len(seen_calls) == 2
        assert seen_calls[0]["gain"] == 600.0 and seen_calls[0]["loss"] == 100.0
        assert seen_calls[1]["gain"] == 100.0 and seen_calls[1]["loss"] == 600.0
        assert seen_calls[0]["headwind"] == pytest.approx(5.0, abs=0.01)
        assert seen_calls[1]["headwind"] == pytest.approx(-5.0, abs=0.01)
        assert seen_calls[1]["first_grad"] == pytest.approx(-0.01)
        assert len(resp.json()["recommendations"]) == n_evs
        # Averaged p50 Wh/km = (180 + 110) / 2 = 145 Wh/km; Nexon usable = 42.75 kWh -> ~294.8 km
        nexon = next(r for r in resp.json()["recommendations"] if r["model_name"] == "Tata Nexon EV 45 kWh")
        assert nexon["predicted_range"]["p50"] == pytest.approx(42.75 * 1000.0 / 145.0, abs=0.5)

    @pytest.mark.parametrize("fallback_field", ["route_fallback", "elevation_fallback"])
    def test_recommend_returns_estimate_only_never_suitable_on_fallback(self, client, db, fallback_field):
        """When route or elevation falls back, API returns 'Estimate only' and never plain 'Suitable'."""
        n_evs = db.query(EVModel).count()
        short_fallback_route = {
            **MOCK_ROUTE_INFO,
            "distance_km": 40.0,  # short enough that all EVs would otherwise be Suitable
            fallback_field: True,
            "fallback_warnings": [f"{fallback_field} active"],
        }
        with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=short_fallback_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised", return_value=_ml_stub(n_evs)):
            resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5204, "start_lon": 73.8567, "end_lat": 19.0760, "end_lon": 72.8777},
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["feasible_count"] == 0
        assert all(r["verdict"] == "Estimate only" for r in data["recommendations"])
        assert all(r["verdict"] != "Suitable" for r in data["recommendations"])
        assert any("estimate only" in w.lower() for w in data["fallback_warnings"])

    def test_predict_returns_estimate_only_on_route_or_elevation_fallback(self, client, db):
        """POST /api/predict returns 'Estimate only' (never 'Suitable') when route/elevation is fallback."""
        harrier = db.query(EVModel).filter(EVModel.model_name == "Tata Harrier EV AWD").first()
        with patch("app.services.recommend_service._get_predictor") as mp:
            mp.return_value = MagicMock(predict=lambda **kw: _mock_ml_pred())
            resp = client.post("/api/predict", json={
                "ev_model_ids": [harrier.id],
                "daily_distance_km": 40.0,
            })
        assert resp.status_code == 200
        pred = resp.json()["predictions"][0]
        assert pred["verdict"] == "Estimate only"
