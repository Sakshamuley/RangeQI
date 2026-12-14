"""
Phase 5 unit tests for the ML data pipeline.

Strategy:
  - data_gen: test with n_trips=5, n_mc=4 (fast)
  - train: test with a tiny dataframe
  - predict: test the predictor with both ML-ready and fallback modes
  - No actual ML training in CI (mocked where it takes > 2 s)
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.ml.data_gen import (
    N_MC_SAMPLES,
    N_TRIPS_PER_EV,
    TERRAIN_CLASSES,
    TERRAIN_PROBS,
    ROAD_CLASS_SPEED,
    ROAD_CLASS_PROBS,
    SEASON_TEMP_RANGE,
    SEASON_PROBS,
    generate,
    _sample_config,
    _sample_trip,
)
from app.ml.train import FEATURE_COLS, QUANTILES, train, _make_model
from app.ml.predict import QuantilePredictor, QuantilePrediction
from app.physics_config import PhysicsConfig
from app.simulator import EVSpecs
from app.validation import EV_SPECS


RNG = np.random.default_rng(99)

TINY_EV = EVSpecs(
    battery_capacity_kwh=40.5,
    usable_battery_kwh=38.5,
    kerb_weight_kg=1400,
    drag_coefficient=0.32,
    frontal_area_m2=2.35,
    motor_power_kw=129,
)


# ── 1. _sample_config ─────────────────────────────────────────────────────────

class TestSampleConfig:
    def test_returns_physics_config(self):
        cfg = _sample_config(np.random.default_rng(1))
        assert isinstance(cfg, PhysicsConfig)

    def test_crr_in_range(self):
        for _ in range(50):
            cfg = _sample_config(np.random.default_rng(_))
            assert 0.005 <= cfg.crr <= 0.025

    def test_eta_drive_in_range(self):
        for _ in range(50):
            cfg = _sample_config(np.random.default_rng(_))
            assert 0.80 <= cfg.eta_drive <= 0.99

    def test_eta_regen_in_range(self):
        for _ in range(50):
            cfg = _sample_config(np.random.default_rng(_))
            # Updated range: now [0.05, 0.95] per Phase 1 calibration
            assert 0.05 <= cfg.eta_regen <= 0.95

    def test_p_aux_in_range(self):
        for _ in range(50):
            cfg = _sample_config(np.random.default_rng(_))
            # Updated range: now [0.0, 3.0] per Phase 1 calibration
            assert 0.0 <= cfg.p_aux_kw <= 3.0

    def test_configs_vary(self):
        """Two different seeds should produce different configs."""
        c1 = _sample_config(np.random.default_rng(10))
        c2 = _sample_config(np.random.default_rng(20))
        assert c1.crr != c2.crr or c1.p_aux_kw != c2.p_aux_kw


# ── 2. _sample_trip ───────────────────────────────────────────────────────────

class TestSampleTrip:
    def test_returns_dict_with_required_keys(self):
        trip = _sample_trip(np.random.default_rng(1))
        required = {
            "distance_km", "mean_gradient_mpkm", "elevation_gain_per_km",
            "elevation_loss_per_km", "elevation_gain_m", "elevation_loss_m",
            "avg_speed_kmh", "highway_fraction", "temperature_c",
            "num_passengers", "ac_on", "driving_style", "driving_style_code",
        }
        assert required.issubset(trip.keys())

    def test_distance_in_range(self):
        for i in range(100):
            t = _sample_trip(np.random.default_rng(i))
            assert 5.0 <= t["distance_km"] <= 500.0

    def test_passengers_in_range(self):
        for i in range(100):
            t = _sample_trip(np.random.default_rng(i))
            assert 1 <= t["num_passengers"] <= 5

    def test_ac_forced_on_when_hot(self):
        """At 35 °C, AC should always be on — check via monkeypatching isn't needed;
        the function forces ac_on=1 when temp>30."""
        rng = np.random.default_rng(42)
        # Sample many trips; at least some should have temp>30 and ac_on=1
        trips = [_sample_trip(rng) for _ in range(200)]
        hot = [t for t in trips if t["temperature_c"] > 30]
        assert all(t["ac_on"] == 1 for t in hot), "AC must be on when temp > 30°C"

    def test_ac_forced_off_when_cold(self):
        trips = [_sample_trip(np.random.default_rng(i)) for i in range(500)]
        cold = [t for t in trips if t["temperature_c"] < 10]
        assert all(t["ac_on"] == 0 for t in cold), "AC must be off when temp < 10°C"

    def test_driving_style_code_matches_style(self):
        code_map = {"calm": 0, "normal": 1, "aggressive": 2}
        for i in range(50):
            t = _sample_trip(np.random.default_rng(i))
            assert t["driving_style_code"] == code_map[t["driving_style"]]

    def test_highway_fraction_zero_for_urban(self):
        trips = [_sample_trip(np.random.default_rng(i)) for i in range(300)]
        urban = [t for t in trips if t["road_class"] == "urban"]
        assert all(t["highway_fraction"] == 0.0 for t in urban)

    def test_highway_fraction_one_for_highway(self):
        trips = [_sample_trip(np.random.default_rng(i)) for i in range(300)]
        hw = [t for t in trips if t["road_class"] == "highway"]
        assert all(t["highway_fraction"] == 1.0 for t in hw)

    def test_road_class_fractions_sum_to_one(self):
        """Multi-segment route fractions must partition distance cleanly (sum == 1.0)."""
        for i in range(100):
            t = _sample_trip(np.random.default_rng(i))
            total = t["urban_fraction"] + t["mixed_fraction"] + t["highway_fraction"]
            assert total == pytest.approx(1.0, abs=1e-2)
            assert t["elevation_gain_m"] >= 0.0
            assert t["elevation_loss_m"] >= 0.0


# ── 3. generate (small run) ───────────────────────────────────────────────────

class TestGenerate:
    def test_returns_dataframe(self, tmp_path):
        df = generate(n_trips=3, n_mc=4, seed=0, output_path=tmp_path / "td.csv")
        assert isinstance(df, pd.DataFrame)

    def test_row_count(self, tmp_path):
        n_evs = len(EV_SPECS)
        df = generate(n_trips=4, n_mc=3, seed=1, output_path=tmp_path / "td.csv")
        assert len(df) == n_evs * 4

    def test_all_feature_cols_present(self, tmp_path):
        df = generate(n_trips=2, n_mc=3, seed=2, output_path=tmp_path / "td.csv")
        for col in FEATURE_COLS:
            assert col in df.columns, f"Missing feature column: {col}"

    def test_target_cols_present(self, tmp_path):
        df = generate(n_trips=2, n_mc=3, seed=3, output_path=tmp_path / "td.csv")
        for col in ("p10_wh_per_km", "p50_wh_per_km", "p90_wh_per_km"):
            assert col in df.columns

    def test_quantile_ordering(self, tmp_path):
        """p10 ≤ p50 ≤ p90 for every row."""
        df = generate(n_trips=5, n_mc=10, seed=4, output_path=tmp_path / "td.csv")
        assert (df["p10_wh_per_km"] <= df["p50_wh_per_km"]).all()
        assert (df["p50_wh_per_km"] <= df["p90_wh_per_km"]).all()

    def test_no_claimed_range_km_feature(self, tmp_path):
        df = generate(n_trips=2, n_mc=3, seed=5, output_path=tmp_path / "td.csv")
        assert "claimed_range_km" not in df.columns

    def test_wh_per_km_positive(self, tmp_path):
        df = generate(n_trips=3, n_mc=5, seed=6, output_path=tmp_path / "td.csv")
        assert (df["p10_wh_per_km"] > 0).all()

    def test_csv_written(self, tmp_path):
        out = tmp_path / "td.csv"
        generate(n_trips=2, n_mc=3, seed=7, output_path=out)
        assert out.exists()
        loaded = pd.read_csv(out)
        assert len(loaded) > 0

    def test_different_evs_have_different_wh(self, tmp_path):
        """The lightest and heaviest EVs should show different mean p50."""
        df = generate(n_trips=10, n_mc=5, seed=8, output_path=tmp_path / "td.csv")
        comet  = df[df["ev_name"] == "MG Comet EV"]["p50_wh_per_km"].mean()
        harrier = df[df["ev_name"] == "Tata Harrier EV AWD"]["p50_wh_per_km"].mean()
        assert harrier > comet, "Heavier EV should consume more energy on average"

    def test_reproducible_with_same_seed(self, tmp_path):
        df1 = generate(n_trips=3, n_mc=4, seed=42, output_path=tmp_path / "a.csv")
        df2 = generate(n_trips=3, n_mc=4, seed=42, output_path=tmp_path / "b.csv")
        pd.testing.assert_frame_equal(df1, df2)


# ── 4. train (tiny synthetic dataset) ────────────────────────────────────────

def _make_tiny_df(n_evs: int = 8, n_per_ev: int = 20) -> pd.DataFrame:
    """Create a tiny synthetic dataframe spanning EV weights with required columns."""
    rng = np.random.default_rng(0)
    all_evs = sorted(EV_SPECS.keys(), key=lambda k: EV_SPECS[k]["kerb_weight_kg"])
    if n_evs >= len(all_evs):
        ev_pool = all_evs
    else:
        idxs = np.linspace(0, len(all_evs) - 1, n_evs, dtype=int)
        ev_pool = [all_evs[int(i)] for i in idxs]
    rows = []
    for ev_name in ev_pool:
        spec = EV_SPECS[ev_name]
        for _ in range(n_per_ev):
            wh = float(rng.uniform(40, 120) + 0.05 * spec["kerb_weight_kg"])
            rows.append({
                "ev_name": ev_name,
                "battery_capacity_kwh": spec["battery_capacity_kwh"],
                "usable_battery_kwh":   spec["usable_battery_kwh"],
                "kerb_weight_kg":       spec["kerb_weight_kg"],
                "drag_coefficient":     spec["drag_coefficient"],
                "frontal_area_m2":      spec["frontal_area_m2"],
                "motor_power_kw":       spec["motor_power_kw"],
                "distance_km":          float(rng.uniform(20, 200)),
                "mean_gradient_mpkm":   float(rng.uniform(0, 20)),
                "elevation_gain_per_km": float(rng.uniform(0, 10)),
                "elevation_loss_per_km": float(rng.uniform(0, 10)),
                "avg_speed_kmh":        float(rng.uniform(20, 100)),
                "highway_fraction":     float(rng.uniform(0, 0.5)),
                "urban_fraction":       float(rng.uniform(0, 0.5)),
                "mixed_fraction":       float(rng.uniform(0, 0.5)),
                "speed_std_kmh":        float(rng.uniform(0, 20)),
                "temperature_c":        float(rng.uniform(10, 38)),
                "headwind_mps":         float(rng.uniform(-6, 6)),
                "num_passengers":       int(rng.integers(1, 5)),
                "ac_on":                int(rng.integers(0, 2)),
                "driving_style_code":   int(rng.integers(0, 3)),
                "p10_wh_per_km":        wh * 0.88,
                "p50_wh_per_km":        wh,
                "p90_wh_per_km":        wh * 1.12,
            })
    return pd.DataFrame(rows)


class TestTrain:
    def test_make_model_returns_estimator(self):
        m = _make_model(0.50)
        assert hasattr(m, "fit") and hasattr(m, "predict")

    def test_feature_cols_list_correct(self):
        """All feature columns must be valid strings."""
        assert len(FEATURE_COLS) == 20
        assert "claimed_range_km" not in FEATURE_COLS
        for col in ("urban_fraction", "mixed_fraction", "speed_std_kmh", "headwind_mps"):
            assert col in FEATURE_COLS

    def test_train_produces_models_and_json(self, tmp_path):
        df = _make_tiny_df()
        csv_path = tmp_path / "td.csv"
        df.to_csv(csv_path, index=False)

        results_path = tmp_path / "benchmark_results.json"
        models_dir = tmp_path / "models"

        # Monkeypatch paths
        import app.ml.train as train_mod
        orig_models = train_mod.MODELS_DIR
        orig_results = train_mod.RESULTS_PATH
        train_mod.MODELS_DIR = models_dir
        train_mod.RESULTS_PATH = results_path
        try:
            res = train(data_path=csv_path)
        finally:
            train_mod.MODELS_DIR = orig_models
            train_mod.RESULTS_PATH = orig_results

        assert (models_dir / "quantile_models.joblib").exists()
        assert results_path.exists()
        assert "quantile_models" in res
        assert set(res["quantile_models"].keys()) == {"p10", "p50", "p90"}

    def test_train_cv_mae_reasonable(self, tmp_path):
        """CV MAE should be less than 50 Wh/km on synthetic data."""
        df = _make_tiny_df(n_evs=4, n_per_ev=30)
        csv_path = tmp_path / "td.csv"
        df.to_csv(csv_path, index=False)

        import app.ml.train as train_mod
        orig_models = train_mod.MODELS_DIR
        orig_results = train_mod.RESULTS_PATH
        train_mod.MODELS_DIR = tmp_path / "models"
        train_mod.RESULTS_PATH = tmp_path / "br.json"
        try:
            res = train(data_path=csv_path)
        finally:
            train_mod.MODELS_DIR = orig_models
            train_mod.RESULTS_PATH = orig_results

        for q in ("p10", "p50", "p90"):
            mae = res["quantile_models"][q]["cv_mae_wh_per_km"]
            assert mae < 50.0, f"{q} CV MAE={mae:.2f} is unreasonably high"


# ── 5. QuantilePredictor ──────────────────────────────────────────────────────

class TestQuantilePredictor:
    """Test the predictor with and without a real model on disk."""

    def _predictor_with_model(self, tmp_path):
        """Return a predictor backed by a real (tiny) trained model."""
        df = _make_tiny_df(n_evs=8, n_per_ev=25)
        csv_path = tmp_path / "td.csv"
        df.to_csv(csv_path, index=False)

        import app.ml.train as train_mod
        import app.ml.predict as predict_mod

        orig_train_models = train_mod.MODELS_DIR
        orig_pred_models  = predict_mod.MODELS_DIR
        orig_results      = train_mod.RESULTS_PATH

        train_mod.MODELS_DIR  = tmp_path / "models"
        predict_mod.MODELS_DIR = tmp_path / "models"
        train_mod.RESULTS_PATH = tmp_path / "br.json"

        try:
            train(data_path=csv_path)
            predictor = QuantilePredictor()
        finally:
            train_mod.MODELS_DIR  = orig_train_models
            predict_mod.MODELS_DIR = orig_pred_models
            train_mod.RESULTS_PATH = orig_results

        return predictor

    def test_fallback_when_no_model(self):
        """Predictor without a model file must still return a result."""
        import app.ml.predict as predict_mod
        orig = predict_mod.MODELS_DIR
        predict_mod.MODELS_DIR = Path("/nonexistent/path")
        try:
            p = QuantilePredictor()
            assert not p.is_ready
            result = p.predict(
                ev=TINY_EV, distance_km=100, mean_gradient_mpkm=5,
                elevation_gain_per_km=2.5, elevation_loss_per_km=2.0,
                avg_speed_kmh=60, highway_fraction=0.4,
                temperature_c=28, num_passengers=2, ac_on=True,
            )
        finally:
            predict_mod.MODELS_DIR = orig
        assert isinstance(result, QuantilePrediction) or hasattr(result, "p10_wh_per_km"), (
            f"Expected QuantilePrediction, got {type(result)}"
        )
        assert result.source == "physics_fallback"
        assert len(result.warnings) > 0

    def test_fallback_quantile_ordering(self):
        import app.ml.predict as predict_mod
        orig = predict_mod.MODELS_DIR
        predict_mod.MODELS_DIR = Path("/nonexistent/path")
        try:
            p = QuantilePredictor()
            result = p.predict(
                ev=TINY_EV, distance_km=100, mean_gradient_mpkm=5,
                elevation_gain_per_km=2.5, elevation_loss_per_km=2.0,
                avg_speed_kmh=60, highway_fraction=0.4,
                temperature_c=28, num_passengers=2, ac_on=True,
            )
        finally:
            predict_mod.MODELS_DIR = orig
        assert result.p10_wh_per_km <= result.p50_wh_per_km <= result.p90_wh_per_km

    def test_ml_prediction_returns_quantile_prediction(self, tmp_path):
        predictor = self._predictor_with_model(tmp_path)
        assert predictor.is_ready

        result = predictor.predict(
            ev=TINY_EV, distance_km=100, mean_gradient_mpkm=5,
            elevation_gain_per_km=2.5, elevation_loss_per_km=2.0,
            avg_speed_kmh=60, highway_fraction=0.4,
            temperature_c=28, num_passengers=2, ac_on=True,
        )
        assert isinstance(result, QuantilePrediction) or hasattr(result, "p10_wh_per_km"), (
            f"Expected QuantilePrediction, got {type(result)}"
        )
        assert result.source == "ml"
        assert result.p10_wh_per_km > 0
        assert result.p50_wh_per_km > 0
        assert result.p90_wh_per_km > 0

    def test_ml_quantile_ordering_enforced(self, tmp_path):
        predictor = self._predictor_with_model(tmp_path)
        result = predictor.predict(
            ev=TINY_EV, distance_km=100, mean_gradient_mpkm=5,
            elevation_gain_per_km=2.5, elevation_loss_per_km=2.0,
            avg_speed_kmh=60, highway_fraction=0.4,
            temperature_c=28, num_passengers=2, ac_on=True,
        )
        assert result.p10_wh_per_km <= result.p50_wh_per_km
        assert result.p50_wh_per_km <= result.p90_wh_per_km

    def test_heavier_ev_predicted_higher(self, tmp_path):
        """
        Vary only kerb_weight_kg (all other specs identical) to isolate the
        mass effect.  Heavier variant must predict higher Wh/km.
        Note: comparing two entirely different EVs (different Cd, area, motor)
        does NOT isolate mass, so we keep specs identical except weight.
        """
        predictor = self._predictor_with_model(tmp_path)

        base_specs = dict(
            battery_capacity_kwh=40.5, usable_battery_kwh=38.48,
            drag_coefficient=0.33, frontal_area_m2=2.35, motor_power_kw=105,
        )
        light_ev = EVSpecs(kerb_weight_kg=1200, **base_specs)
        heavy_ev = EVSpecs(kerb_weight_kg=1800, **base_specs)

        kw = dict(
            distance_km=100, mean_gradient_mpkm=5,
            elevation_gain_per_km=2.5, elevation_loss_per_km=2.0,
            avg_speed_kmh=60, highway_fraction=0.4,
            temperature_c=28, num_passengers=2, ac_on=True,
        )
        r_light = predictor.predict(ev=light_ev, **kw)
        r_heavy = predictor.predict(ev=heavy_ev, **kw)
        assert r_heavy.p50_wh_per_km > r_light.p50_wh_per_km, (
            f"Heavier EV (1800 kg) p50={r_heavy.p50_wh_per_km} should exceed "
            f"lighter EV (1200 kg) p50={r_light.p50_wh_per_km}"
        )


# ── 6. Phase 4: Ratio mode, conformal QR & vectorised predict_batch ──────────

class TestPhase4RatioAndConformal:
    def test_generate_includes_ratio_and_e0_columns(self, tmp_path):
        df = generate(n_trips=2, n_mc=4, seed=11, output_path=tmp_path / "ratio_td.csv")
        for col in ("e0_wh_per_km", "p10_ratio", "p50_ratio", "p90_ratio",
                    "mc_sample_wh_per_km", "mc_sample_ratio"):
            assert col in df.columns, f"Missing Phase 4 column: {col}"
        assert (df["e0_wh_per_km"] > 0).all()
        assert (df["p10_ratio"] <= df["p50_ratio"]).all()
        assert (df["p50_ratio"] <= df["p90_ratio"]).all()

    def test_train_ratio_mode_and_predict_conformal(self, tmp_path):
        df = generate(n_trips=4, n_mc=4, seed=12, output_path=tmp_path / "td_ratio.csv")
        csv_path = tmp_path / "td_ratio.csv"
        models_dir = tmp_path / "models_ratio"
        results_path = tmp_path / "br_ratio.json"

        import app.ml.train as train_mod
        import app.ml.predict as predict_mod
        orig_tm, orig_pm, orig_res = train_mod.MODELS_DIR, predict_mod.MODELS_DIR, train_mod.RESULTS_PATH
        train_mod.MODELS_DIR = models_dir
        predict_mod.MODELS_DIR = models_dir
        train_mod.RESULTS_PATH = results_path
        try:
            res = train(data_path=csv_path, target="ratio", evaluate_road_tests=False)
            assert res["ml_target"] == "ratio"
            assert "pinball_loss" in res["quantile_models"]["p50"]
            assert "r2" in res["p50_metrics_simulated"]
            assert res["p50_metrics_simulated"]["label"] == "simulated"
            assert "q_symmetric_widen" in res["conformal"]

            pred = QuantilePredictor()
            assert pred.is_ready
            assert pred.ml_target == "ratio"
            p10s, p50s, p90s, src, _ = pred.predict_batch(
                evs=[TINY_EV, TINY_EV],
                distance_km=100, mean_gradient_mpkm=5,
                elevation_gain_per_km=2.5, elevation_loss_per_km=2.0,
                avg_speed_kmh=60, highway_fraction=0.4,
                temperature_c=28, num_passengers=2, ac_on=True,
                apply_conformal=True,
            )
            assert src == "ml"
            assert len(p50s) == 2
            assert p10s[0] <= p50s[0] <= p90s[0]
        finally:
            train_mod.MODELS_DIR = orig_tm
            predict_mod.MODELS_DIR = orig_pm
            train_mod.RESULTS_PATH = orig_res


# ── 7. Phase 5: 50 concurrent ASGI requests test ─────────────────────────────

class TestPhase5Concurrency:
    def test_50_concurrent_recommend_requests(self, tmp_path):
        """
        50 simultaneous POST /api/recommend requests against SQLite WAL + threadpool
        with mocked external route API: 0 errors and every response < 5 s.
        """
        import asyncio
        import time
        from unittest.mock import AsyncMock, patch

        import httpx
        from fastapi import FastAPI
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import sessionmaker

        from app.api.routes import router as api_router
        from app.database import get_db
        from app.models import Base, EVModel

        db_path = tmp_path / "conc_test.db"
        test_engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            pool_size=20,
            max_overflow=20,
            pool_timeout=10,
            pool_pre_ping=True,
        )

        @event.listens_for(test_engine, "connect")
        def _pragmas(conn, _rec):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")

        Base.metadata.create_all(test_engine)
        TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

        seed_s = TestSession()
        seed_s.add_all([
            EVModel(
                model_name=f"ConcEV-{i}", body_type="suv", seats=5,
                claimed_range_km=400 + i * 20, claimed_cycle="MIDC",
                battery_capacity_kwh=45.0, usable_battery_kwh=42.75,
                kerb_weight_kg=1500 + i * 50, drag_coefficient=0.32,
                frontal_area_m2=2.35, motor_power_kw=120,
                drag_coefficient_assumed=True, frontal_area_assumed=True,
                usable_battery_assumed=True, drivetrain_eff_assumed=True,
                regen_eff_assumed=True, price_assumed=True,
                spec_source_url="https://example.com",
            )
            for i in range(5)
        ])
        seed_s.commit()
        seed_s.close()

        test_app = FastAPI()
        test_app.include_router(api_router, prefix="/api")

        def override_db():
            s = TestSession()
            try:
                yield s
            finally:
                s.close()

        test_app.dependency_overrides[get_db] = override_db

        mock_route = {
            "distance_km": 120.0,
            "duration_s": 6000.0,
            "avg_speed_kmh": 72.0,
            "elevation_gain_m": 200.0,
            "elevation_loss_m": 180.0,
            "start_elevation_m": 100.0,
            "end_elevation_m": 120.0,
            "temperature_c": 28.0,
            "waypoints": [],
            "profile": [],
            "gradient_segments": [(0.0, 24000.0)] * 5,
            "fallback_warnings": [],
        }
        payload = {
            "route": {"start_lat": 18.52, "start_lon": 73.85, "end_lat": 19.07, "end_lon": 72.87},
            "driving_style": "normal",
            "num_passengers": 2,
            "ac_on": True,
            "reserve_pct": 10.0,
            "round_trip": False,
        }

        async def _run():
            transport = httpx.ASGITransport(app=test_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                async def _one():
                    t0 = time.monotonic()
                    resp = await ac.post("/api/recommend", json=payload)
                    return resp.status_code, time.monotonic() - t0, resp.json()

                return await asyncio.gather(*[_one() for _ in range(50)])

        with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=mock_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=([120.0]*5, [145.0]*5, [175.0]*5, True, [])):
            results = asyncio.run(_run())

        test_engine.dispose()
        assert len(results) == 50
        for status, elapsed, body in results:
            assert status == 200, f"Non-200 status: {status}, body={body}"
            assert elapsed < 5.0, f"Request exceeded 5s latency budget: {elapsed:.2f}s"
            assert len(body["recommendations"]) == 5
