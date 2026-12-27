"""
Phase 3 tests: startup decoupling, CLI, model metadata/staleness, GET /api/health,
and scan provenance snapshots.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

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
from app.core.simulator import EVSpecs
from app.database import get_db
from app.models import Base, EVModel
from app.seed import seed_ev_models

TINY_EV = EVSpecs(
    battery_capacity_kwh=45.0,
    usable_battery_kwh=42.75,
    kerb_weight_kg=1410,
    drag_coefficient=0.32,
    frontal_area_m2=2.35,
    motor_power_kw=130,
)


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
    app.include_router(api_router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c


def _train_temp_models(tmp_path):
    import app.core.ml.train as train_mod
    from app.core.ml.data_gen import generate

    csv_path = tmp_path / "td.csv"
    generate(n_trips=3, n_mc=4, seed=7, output_path=csv_path)
    models_dir = tmp_path / "models"
    results_path = tmp_path / "br.json"

    orig_tm, orig_res = train_mod.MODELS_DIR, train_mod.RESULTS_PATH
    train_mod.MODELS_DIR = models_dir
    train_mod.RESULTS_PATH = results_path
    try:
        res = train_mod.train(data_path=csv_path, target="ratio", evaluate_road_tests=False)
    finally:
        train_mod.MODELS_DIR = orig_tm
        train_mod.RESULTS_PATH = orig_res
    return res, models_dir


# ── 3.1 Startup speed & no training/validation on lifespan ────────────────────

class TestFastStartup:
    def test_lifespan_starts_fast_without_training_or_validation(self, tmp_path):
        """Server lifespan must start in well under 10 s and never call train() or run_validation()."""
        import app.database as db_mod
        import app.main as main_mod
        import app.services.recommend_service as rec_mod
        from sqlalchemy import create_engine as sa_create_engine
        from sqlalchemy.orm import sessionmaker as sa_sessionmaker

        test_db = tmp_path / "startup.db"
        test_engine = sa_create_engine(
            f"sqlite:///{test_db.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        TestSession = sa_sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

        orig_engine = db_mod.engine
        orig_session = db_mod.SessionLocal
        orig_main_session = main_mod.SessionLocal
        orig_pred = rec_mod._predictor
        try:
            db_mod.engine = test_engine
            db_mod.SessionLocal = TestSession
            main_mod.SessionLocal = TestSession
            rec_mod._predictor = None

            with patch("app.ml.train.train", side_effect=AssertionError("train() called on startup")), \
                 patch("app.validation.run_validation", side_effect=AssertionError("run_validation() called on startup")):
                t0 = time.monotonic()
                with TestClient(main_mod.app) as c:
                    r = c.get("/")
                elapsed = time.monotonic() - t0
            assert r.status_code == 200
            assert elapsed < 10.0, f"Startup took {elapsed:.2f}s (expected < 10s)"
        finally:
            db_mod.engine = orig_engine
            db_mod.SessionLocal = orig_session
            main_mod.SessionLocal = orig_main_session
            rec_mod._predictor = orig_pred
            test_engine.dispose()


# ── 3.2 Metadata, missing & stale artifact fallback ───────────────────────────

class TestArtifactMetadataAndStaleness:
    def test_trained_artifact_saves_full_metadata(self, tmp_path):
        res, models_dir = _train_temp_models(tmp_path)
        meta_path = models_dir / "model_metadata.json"
        assert meta_path.exists()
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for key in (
            "version", "created_at", "git_commit",
            "ev_specs_hash", "calibrated_params_hash", "training_row_count", "ml_target",
        ):
            assert key in meta, f"Missing metadata key: {key}"
        assert meta["training_row_count"] > 0
        assert res["model_metadata"]["version"] == meta["version"]

    def test_missing_artifacts_use_physics_fallback(self, caplog):
        import app.core.ml.predict as pred_mod
        orig = pred_mod.MODELS_DIR
        pred_mod.MODELS_DIR = Path("/nonexistent/phase3/models")
        try:
            with caplog.at_level("WARNING"):
                p = pred_mod.QuantilePredictor()
                assert not p.is_loaded
                assert not p.is_ready
                out = p.predict(
                    ev=TINY_EV, distance_km=80, mean_gradient_mpkm=0.0,
                    elevation_gain_per_km=0.0, elevation_loss_per_km=0.0,
                    avg_speed_kmh=60.0, highway_fraction=0.5,
                    temperature_c=28.0, num_passengers=2, ac_on=True,
                )
        finally:
            pred_mod.MODELS_DIR = orig

        assert out.source == "physics_fallback"
        assert len(out.warnings) > 0
        assert "not found" in caplog.text.lower() or "python -m app.cli train" in caplog.text

    def test_stale_ev_specs_hash_triggers_warning_and_physics_fallback(self, tmp_path, caplog):
        _, models_dir = _train_temp_models(tmp_path)
        meta_path = models_dir / "model_metadata.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["ev_specs_hash"] = "0" * 64
        meta_path.write_text(json.dumps(meta), encoding="utf-8")

        import app.core.ml.predict as pred_mod
        orig = pred_mod.MODELS_DIR
        pred_mod.MODELS_DIR = models_dir
        try:
            with caplog.at_level("WARNING"):
                p = pred_mod.QuantilePredictor()
                assert p.is_loaded
                assert p.is_stale
                assert not p.is_ready
                assert any("ev" in r.lower() for r in p.stale_reasons)
                out = p.predict(
                    ev=TINY_EV, distance_km=80, mean_gradient_mpkm=0.0,
                    elevation_gain_per_km=0.0, elevation_loss_per_km=0.0,
                    avg_speed_kmh=60.0, highway_fraction=0.5,
                    temperature_c=28.0, num_passengers=2, ac_on=True,
                )
        finally:
            pred_mod.MODELS_DIR = orig

        assert out.source == "physics_fallback"
        assert any("stale" in w.lower() for w in out.warnings)
        assert "stale" in caplog.text.lower()

    def test_stale_calibrated_params_hash_triggers_fallback(self, tmp_path):
        _, models_dir = _train_temp_models(tmp_path)
        meta_path = models_dir / "model_metadata.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["calibrated_params_hash"] = "f" * 64
        meta_path.write_text(json.dumps(meta), encoding="utf-8")

        import app.core.ml.predict as pred_mod
        orig = pred_mod.MODELS_DIR
        pred_mod.MODELS_DIR = models_dir
        try:
            p = pred_mod.QuantilePredictor()
            assert p.is_loaded
            assert p.is_stale
            assert not p.is_ready
        finally:
            pred_mod.MODELS_DIR = orig


# ── 3.3 GET /api/health ───────────────────────────────────────────────────────

class TestHealthEndpoint:
    def test_health_reports_db_model_and_passive_services(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["database_ok"] is True
        from app.core.ev_catalog import load_ev_specs

        assert data["ev_model_count"] == len(load_ev_specs())
        assert "model_loaded" in data
        assert "model_version" in data
        assert "model_stale" in data
        assert "services" in data
        assert set(data["services"].keys()) == {"osrm", "elevation", "weather"}

    def test_health_reflects_stale_model_without_blocking(self, client, tmp_path):
        _, models_dir = _train_temp_models(tmp_path)
        meta_path = models_dir / "model_metadata.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["ev_specs_hash"] = "badhash"
        meta_path.write_text(json.dumps(meta), encoding="utf-8")

        import app.core.ml.predict as pred_mod
        import app.services.recommend_service as rec_mod
        orig_dir = pred_mod.MODELS_DIR
        orig_pred = rec_mod._predictor
        pred_mod.MODELS_DIR = models_dir
        try:
            rec_mod._predictor = pred_mod.QuantilePredictor()
            resp = client.get("/api/health")
            assert resp.status_code == 200
            data = resp.json()
            assert data["model_loaded"] is True
            assert data["model_stale"] is True
            assert data["model_ready"] is False
            assert data["status"] == "degraded"
            assert data["model_version"] == meta["version"]
        finally:
            pred_mod.MODELS_DIR = orig_dir
            rec_mod._predictor = orig_pred


# ── 3.4 Scan provenance snapshot ──────────────────────────────────────────────

class TestScanProvenance:
    def test_recommend_and_predict_store_model_version_and_calib_snapshot(self, client, db):
        mock_route = {
            "distance_km": 100.0,
            "duration_s": 5400.0,
            "avg_speed_kmh": 66.7,
            "elevation_gain_m": 100.0,
            "elevation_loss_m": 100.0,
            "start_elevation_m": 100.0,
            "end_elevation_m": 100.0,
            "temperature_c": 28.0,
            "waypoints": [{"lat": 18.5, "lon": 73.8}, {"lat": 19.0, "lon": 72.9}],
            "profile": [],
            "gradient_segments": [(0.0, 10000.0)],
            "fallback_warnings": [],
            "route_fallback": False,
            "elevation_fallback": False,
            "weather_fallback": False,
        }
        with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=mock_route)):
            rec_resp = client.post("/api/recommend", json={
                "route": {"start_lat": 18.5, "start_lon": 73.8, "end_lat": 19.0, "end_lon": 72.9},
            })
        assert rec_resp.status_code == 200
        scan_id = rec_resp.json()["scan_id"]

        scan_resp = client.get(f"/api/scan/{scan_id}")
        assert scan_resp.status_code == 200
        scan_data = scan_resp.json()
        assert scan_data["model_version"] is not None
        assert "p_aux_kw" in scan_data["calibrated_params"]
        assert "eta_regen" in scan_data["calibrated_params"]

        ev = db.query(EVModel).first()
        pred_resp = client.post("/api/predict", json={
            "ev_model_ids": [ev.id],
            "daily_distance_km": 120.0,
        })
        assert pred_resp.status_code == 200
        pred_scan_id = pred_resp.json()["scan_id"]
        hist = client.get("/api/history").json()
        matched = next(h for h in hist if h["id"] == pred_scan_id)
        assert matched["model_version"] is not None
        assert "p_aux_kw" in matched["calibrated_params"]


# ── 3.1 CLI commands ──────────────────────────────────────────────────────────

class TestCLI:
    def test_cli_subcommands_dispatch(self):
        from app import cli

        with patch.object(cli, "cmd_seed", return_value={"inserted": 0, "updated": 0, "unchanged": 16, "rejected": 0}) as m:
            assert cli.main(["seed"]) == 0
            m.assert_called_once()

        with patch.object(cli, "cmd_generate_data", return_value=Path("td.csv")) as m:
            assert cli.main(["generate-data", "--n-trips", "2", "--n-mc", "3"]) == 0
            m.assert_called_once_with(n_trips=2, n_mc=3, seed=None)

        with patch.object(cli, "cmd_train", return_value={"ml_target": "ratio"}) as m:
            assert cli.main(["train", "--target", "ratio"]) == 0
            m.assert_called_once_with(target="ratio")

        with patch.object(cli, "cmd_validate", return_value={}) as m:
            assert cli.main(["validate"]) == 0
            m.assert_called_once()

        with patch.object(cli, "cmd_all", return_value={}) as m:
            assert cli.main(["all"]) == 0
            m.assert_called_once()

    def test_cmd_all_runs_generate_train_validate_in_order(self):
        from app import cli

        order: list[str] = []
        with patch.object(cli, "cmd_seed", side_effect=lambda: order.append("seed") or {}), \
             patch.object(cli, "cmd_generate_data", side_effect=lambda: order.append("generate-data") or Path("td.csv")), \
             patch.object(cli, "cmd_train", side_effect=lambda: order.append("train") or {}), \
             patch.object(cli, "cmd_validate", side_effect=lambda: order.append("validate") or {}):
            cli.cmd_all()

        assert order == ["seed", "generate-data", "train", "validate"]

    def test_validation_results_has_no_stale_ml_band_entries(self):
        from app.core.validation import VALIDATION_JSON, _load_validation_cases

        data = json.loads(VALIDATION_JSON.read_text(encoding="utf-8"))
        bc = data["band_coverage"]
        expected_n = len(_load_validation_cases())
        assert bc["ml_all_cases"]["ml_available"] is True
        assert bc["ml_all_cases"]["n"] == expected_n
        assert bc["ml_calib_cases"]["n"] > 0
        assert bc["ml_test_cases"]["n"] > 0
        assert bc["ml_calib_cases"]["n"] + bc["ml_test_cases"]["n"] == expected_n
