"""
Retention policy for persisted prediction scans (which contain route coordinates).

Default retention is 30 days, matching the anonymous browser session cookie lifetime.
Override via the `SCAN_RETENTION_DAYS` environment variable.
"""
from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import PredictionScan

logger = logging.getLogger(__name__)

DEFAULT_SCAN_RETENTION_DAYS = 30


def get_scan_retention_days() -> int:
    """Read `SCAN_RETENTION_DAYS` env var (minimum 1 day; defaults to 30)."""
    raw = os.getenv("SCAN_RETENTION_DAYS", "").strip()
    if not raw:
        return DEFAULT_SCAN_RETENTION_DAYS
    try:
        days = int(raw)
    except ValueError:
        logger.warning(
            "Invalid SCAN_RETENTION_DAYS=%r; defaulting to %d days",
            raw,
            DEFAULT_SCAN_RETENTION_DAYS,
        )
        return DEFAULT_SCAN_RETENTION_DAYS
    return max(days, 1)


def purge_expired_scans(db: Session, retention_days: int | None = None) -> int:
    """
    Delete `PredictionScan` rows older than `retention_days`.
    Returns the number of deleted rows.
    """
    days = get_scan_retention_days() if retention_days is None else max(int(retention_days), 1)
    # Match naive UTC timestamps stored by SQLAlchemy `default=datetime.utcnow`.
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
    deleted = (
        db.query(PredictionScan)
        .filter(PredictionScan.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    if deleted:
        logger.info("Purged %d expired prediction scan(s) older than %d days", deleted, days)
    return int(deleted)
