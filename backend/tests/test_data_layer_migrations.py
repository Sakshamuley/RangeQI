"""
Phase 2 data-layer tests:
  2.1 Cached CSV spec loader (single source of truth for validation, data_gen, train)
  2.2 CSV upsert -> /api/ev-models acceptance test
  2.3 scripts/add_ev.py validation, duplicate rejection, upsert, and next steps
  2.4 Alembic baseline migration (upgrade head / downgrade base)
  2.5 Provenance columns (spec_source_url, price_source_url, price_date, verified) in API
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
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
from app.database import get_db
from app.models import Base
from app.seed import SEED_CSV, load_ev_specs, seed_ev_models


@pytest.fixture()
def mem_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    yield s
    s.close()


@pytest.fixture()
def api_client(mem_db):
    app = FastAPI()
    app.include_router(api_router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: mem_db
    with TestClient(app) as c:
        yield c


def _sample_new_row(**overrides) -> dict[str, str]:
    base = {
        "model_name": "Test Photon EV",
        "variant": "Long Range",
        "body_type": "compact_suv",
        "seats": "5",
        "ex_showroom_price_lakh": "18.50",
        "price_date": "2026-11",
        "price_source_url": "https://example.com/photon-price",
        "price_assumed": "false",
        "claimed_range_km": "460",
        "claimed_cycle": "MIDC",
        "spec_source_url": "https://example.com/photon-specs",
        "battery_capacity_kwh": "52.0",
        "usable_battery_kwh": "49.4",
        "usable_battery_assumed": "false",
        "kerb_weight_kg": "1620",
        "drag_coefficient": "0.30",
        "drag_coefficient_assumed": "false",
        "frontal_area_m2": "2.42",
        "frontal_area_assumed": "true",
        "motor_power_kw": "150",
        "drivetrain_eff_assumed": "true",
        "regen_eff_assumed": "true",
        "verified": "true",
    }
    base.update(overrides)
    return base


# ── 2.1 Cached CSV spec loader ────────────────────────────────────────────────

class TestSingleSourceCSV:
    def test_load_ev_specs_matches_seed_csv_count(self):
        import csv

        with open(SEED_CSV, newline="", encoding="utf-8") as f:
            expected_count = sum(1 for _ in csv.DictReader(f))
        specs = load_ev_specs()
        assert len(specs) == expected_count
        assert expected_count >= 16
        assert "MG Comet EV" in specs
        assert specs["MG Comet EV"]["kerb_weight_kg"] == pytest.approx(1045.0)
        assert specs["Tata Harrier EV AWD"]["battery_capacity_kwh"] == pytest.approx(75.0)

    def test_load_ev_specs_is_cached(self):
        load_ev_specs.cache_clear()
        first = load_ev_specs()
        info_after_first = load_ev_specs.cache_info()
        second = load_ev_specs()
        info_after_second = load_ev_specs.cache_info()
        assert first == second
        assert info_after_second.hits == info_after_first.hits + 1


# ── 2.2 + 2.5 CSV row upsert -> /api/ev-models + provenance ───────────────────

class TestUpsertAndProvenance:
    def test_adding_row_to_csv_and_upserting_appears_in_api(self, tmp_path, mem_db, api_client):
        """Acceptance test: add a row to CSV, run upsert, verify it appears in /api/ev-models."""
        csv_copy = tmp_path / "ev_models_seed.csv"
        shutil.copy2(SEED_CSV, csv_copy)

        # Initial upsert loads the baseline EVs from the seed CSV
        baseline_count = len(load_ev_specs(csv_copy))
        counts1 = seed_ev_models(mem_db, csv_path=csv_copy)
        assert counts1["inserted"] == baseline_count
        assert len(api_client.get("/api/ev-models").json()) == baseline_count

        # Add one more EV row to the temporary CSV and re-run upsert
        from scripts.add_ev import add_ev_row
        res = add_ev_row(_sample_new_row(), csv_path=csv_copy, db=mem_db, upsert_db=True)
        assert res["upsert"] == {"inserted": 1, "updated": 0, "unchanged": baseline_count, "rejected": 0}

        models = api_client.get("/api/ev-models").json()
        assert len(models) == baseline_count + 1
        added = next(m for m in models if m["model_name"] == "Test Photon EV")
        assert added["spec_source_url"] == "https://example.com/photon-specs"
        assert added["price_source_url"] == "https://example.com/photon-price"
        assert added["price_date"] == "2026-11"
        assert added["price_assumed"] is False
        assert added["verified"] is True

    def test_provenance_columns_returned_by_recommend(self, tmp_path, mem_db, api_client):
        csv_copy = tmp_path / "ev_models_seed.csv"
        shutil.copy2(SEED_CSV, csv_copy)
        from scripts.add_ev import add_ev_row
        add_ev_row(_sample_new_row(), csv_path=csv_copy, db=mem_db, upsert_db=True)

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
        n_models = len(api_client.get("/api/ev-models").json())
        with patch("app.api.routes.get_full_route", new=AsyncMock(return_value=mock_route)), \
             patch("app.services.recommend_service._predict_all_evs_vectorised",
                   return_value=([110.0]*n_models, [135.0]*n_models, [165.0]*n_models, True, [])):
            resp = api_client.post("/api/recommend", json={
                "route": {"start_lat": 18.5, "start_lon": 73.8, "end_lat": 19.0, "end_lon": 72.9},
            })
        assert resp.status_code == 200
        rec = next(r for r in resp.json()["recommendations"] if r["model_name"] == "Test Photon EV")
        assert rec["spec_source_url"] == "https://example.com/photon-specs"
        assert rec["price_source_url"] == "https://example.com/photon-price"
        assert rec["price_date"] == "2026-11"
        assert rec["verified"] is True


# ── 2.3 scripts/add_ev.py validation & duplicate rejection ────────────────────

class TestAddEvScript:
    def test_rejects_invalid_row(self, tmp_path, mem_db):
        csv_copy = tmp_path / "ev_models_seed.csv"
        shutil.copy2(SEED_CSV, csv_copy)
        from scripts.add_ev import add_ev_row
        with pytest.raises(ValueError, match="Validation failed"):
            add_ev_row(_sample_new_row(kerb_weight_kg="100"), csv_path=csv_copy, db=mem_db)

    def test_rejects_duplicate_model_name(self, tmp_path, mem_db):
        csv_copy = tmp_path / "ev_models_seed.csv"
        shutil.copy2(SEED_CSV, csv_copy)
        from scripts.add_ev import add_ev_row
        with pytest.raises(ValueError, match="Duplicate model_name"):
            add_ev_row(_sample_new_row(model_name="MG Comet EV"), csv_path=csv_copy, db=mem_db)

    def test_prints_next_steps(self, tmp_path, mem_db):
        csv_copy = tmp_path / "ev_models_seed.csv"
        shutil.copy2(SEED_CSV, csv_copy)
        from scripts.add_ev import add_ev_row
        res = add_ev_row(_sample_new_row(), csv_path=csv_copy, db=mem_db)
        steps_text = "\n".join(res["next_steps"]).lower()
        assert "train" in steps_text
        assert "validation_cases.csv" in steps_text


# ── 2.4 Alembic baseline migration ────────────────────────────────────────────

class TestAlembicMigration:
    def test_alembic_upgrade_and_downgrade_sqlite(self, tmp_path):
        db_file = tmp_path / "alembic_test.db"
        env = dict(os.environ, DATABASE_URL=f"sqlite:///{db_file.as_posix()}")

        up = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        assert up.returncode == 0, up.stderr

        con = sqlite3.connect(str(db_file))
        try:
            tables = {
                row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            assert {"ev_models", "api_cache", "prediction_scans", "alembic_version"} <= tables
            ev_cols = {row[1] for row in con.execute("PRAGMA table_info(ev_models)")}
            assert {"spec_source_url", "price_source_url", "price_date", "verified"} <= ev_cols
        finally:
            con.close()

        down = subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "base"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        assert down.returncode == 0, down.stderr

        con = sqlite3.connect(str(db_file))
        try:
            tables_after = {
                row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            assert "ev_models" not in tables_after
            assert "prediction_scans" not in tables_after
        finally:
            con.close()
