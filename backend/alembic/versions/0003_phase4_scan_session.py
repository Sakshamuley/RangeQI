"""Add anonymous session_id column + index to prediction_scans (Phase 4).

Revision ID: 0003_phase4_scan_session
Revises: 0002_phase3_scan_provenance
Create Date: 2026-12-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_phase4_scan_session"
down_revision = "0002_phase3_scan_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("prediction_scans") as batch_op:
        batch_op.add_column(sa.Column("session_id", sa.String(length=64), nullable=True))
    op.create_index("ix_prediction_scans_session_id", "prediction_scans", ["session_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_prediction_scans_session_id", table_name="prediction_scans")
    with op.batch_alter_table("prediction_scans") as batch_op:
        batch_op.drop_column("session_id")
