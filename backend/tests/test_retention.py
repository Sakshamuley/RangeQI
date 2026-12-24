"""Step 9: Tests for PredictionScan retention policy (coordinate purge)."""
from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models import Base, PredictionScan
from app.services.retention import (
    DEFAULT_SCAN_RETENTION_DAYS,
    get_scan_retention_days,
    purge_expired_scans,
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
    yield s
    s.close()


def test_get_scan_retention_days_defaults_and_sanitizes(monkeypatch):
    monkeypatch.delenv("SCAN_RETENTION_DAYS", raising=False)
    assert get_scan_retention_days() == DEFAULT_SCAN_RETENTION_DAYS == 30

    monkeypatch.setenv("SCAN_RETENTION_DAYS", "14")
    assert get_scan_retention_days() == 14

    monkeypatch.setenv("SCAN_RETENTION_DAYS", "0")
    assert get_scan_retention_days() == 1

    monkeypatch.setenv("SCAN_RETENTION_DAYS", "not-a-number")
    assert get_scan_retention_days() == 30


def test_purge_expired_scans_removes_only_old_rows(db):
    now = datetime.now(UTC).replace(tzinfo=None)
    old_scan = PredictionScan(
        created_at=now - timedelta(days=31),
        session_id="old-session",
        input_json="{}",
        output_json="{}",
    )
    recent_scan = PredictionScan(
        created_at=now - timedelta(days=5),
        session_id="recent-session",
        input_json="{}",
        output_json="{}",
    )
    db.add_all([old_scan, recent_scan])
    db.commit()

    deleted = purge_expired_scans(db, retention_days=30)
    assert deleted == 1

    remaining = db.query(PredictionScan).all()
    assert len(remaining) == 1
    assert remaining[0].session_id == "recent-session"
