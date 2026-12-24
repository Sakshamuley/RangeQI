"""Add model_version and calibrated_params_json to prediction_scans (Phase 3).

Revision ID: 0002_phase3_scan_provenance
Revises: 0001_baseline
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_phase3_scan_provenance"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("prediction_scans") as batch_op:
        batch_op.add_column(sa.Column("model_version", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("calibrated_params_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("prediction_scans") as batch_op:
        batch_op.drop_column("calibrated_params_json")
        batch_op.drop_column("model_version")
