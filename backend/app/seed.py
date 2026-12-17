"""
Database seeding / upserting for ev_models table from ev_models_seed.csv.

Pure CSV parsing, validation, and cached physics lookup live in `app.core.ev_catalog`.
This module handles SQLAlchemy ORM persistence (`seed_ev_models` / `upsert_ev_models`)
and re-exports CSV validation helpers for backward compatibility.
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.ev_catalog import (  # noqa: F401
    BODY_TYPES,
    CLAIMED_CYCLES,
    SEED_CSV,
    load_ev_specs,
    load_seed_rows,
    validate_row,
)
from app.models import EVModel

logger = logging.getLogger(__name__)


def seed_ev_models(db: Session, csv_path: Path | None = None) -> dict[str, int]:
    """Upsert EV model seed data into the database keyed by `model_name`."""
    target = csv_path or SEED_CSV
    if not target.exists():
        logger.error("Seed CSV not found: %s", target)
        return {"inserted": 0, "updated": 0, "unchanged": 0, "rejected": 0}

    rows, rejected = load_seed_rows(target)
    existing_by_name = {m.model_name: m for m in db.query(EVModel).all()}

    inserted = 0
    updated = 0
    unchanged = 0

    for cleaned in rows:
        name = cleaned["model_name"]
        existing = existing_by_name.get(name)
        if existing is None:
            obj = EVModel(**cleaned)
            db.add(obj)
            existing_by_name[name] = obj
            inserted += 1
        else:
            changed = False
            for key, new_val in cleaned.items():
                if key == "model_name":
                    continue
                if getattr(existing, key) != new_val:
                    setattr(existing, key, new_val)
                    changed = True
            if changed:
                updated += 1
            else:
                unchanged += 1

    db.commit()
    logger.info(
        "Upserted EV models from %s: inserted=%d, updated=%d, unchanged=%d, rejected=%d",
        target, inserted, updated, unchanged, rejected,
    )
    if rejected:
        logger.warning(
            "%d seed row(s) were rejected due to validation errors — check logs above for details.",
            rejected,
        )
    return {
        "inserted": inserted,
        "updated": updated,
        "unchanged": unchanged,
        "rejected": rejected,
    }


upsert_ev_models = seed_ev_models
