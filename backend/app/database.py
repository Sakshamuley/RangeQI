


"""Database engine and session management — Phase 5: WAL + pool settings."""

import os
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.models import Base

# SQLite file lives under backend/data/
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'rangeiq.db'}")

# Phase 5: pool_size and max_overflow matter for concurrent requests.
# SQLite WAL + busy_timeout prevent "database is locked" at high concurrency.
# pool_pre_ping: discard stale connections before use.
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    pool_size=20,
    max_overflow=20,
    pool_timeout=10,
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(conn, _record) -> None:
    """Enable WAL mode and set busy_timeout for every new SQLite connection."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    """Create tables if they do not exist and apply additive SQLite column guards."""
    Base.metadata.create_all(bind=engine)
    if DATABASE_URL.startswith("sqlite"):
        with engine.begin() as conn:
            ev_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(ev_models)"))}
            if ev_cols and "verified" not in ev_cols:
                conn.execute(text("ALTER TABLE ev_models ADD COLUMN verified BOOLEAN NOT NULL DEFAULT 0"))
            scan_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(prediction_scans)"))}
            if scan_cols and "model_version" not in scan_cols:
                conn.execute(text("ALTER TABLE prediction_scans ADD COLUMN model_version VARCHAR(120)"))
            if scan_cols and "calibrated_params_json" not in scan_cols:
                conn.execute(text("ALTER TABLE prediction_scans ADD COLUMN calibrated_params_json TEXT"))
            if scan_cols and "session_id" not in scan_cols:
                conn.execute(text("ALTER TABLE prediction_scans ADD COLUMN session_id VARCHAR(64)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_prediction_scans_session_id ON prediction_scans(session_id)"))


def get_db():
    """FastAPI dependency yielding a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
