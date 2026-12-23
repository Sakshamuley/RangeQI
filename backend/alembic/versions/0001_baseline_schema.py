"""Baseline schema for RangeIQ (ev_models, api_cache, prediction_scans).

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ev_models",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("variant", sa.String(length=80), nullable=True),
        sa.Column("body_type", sa.String(length=20), nullable=False),
        sa.Column("seats", sa.Integer(), nullable=False),
        sa.Column("ex_showroom_price_lakh", sa.Float(), nullable=True),
        sa.Column("price_date", sa.String(length=20), nullable=True),
        sa.Column("price_source_url", sa.String(length=512), nullable=True),
        sa.Column("price_assumed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("claimed_range_km", sa.Float(), nullable=False),
        sa.Column("claimed_cycle", sa.String(length=10), nullable=False),
        sa.Column("spec_source_url", sa.String(length=512), nullable=True),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("battery_capacity_kwh", sa.Float(), nullable=False),
        sa.Column("usable_battery_kwh", sa.Float(), nullable=True),
        sa.Column("usable_battery_assumed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("kerb_weight_kg", sa.Float(), nullable=False),
        sa.Column("drag_coefficient", sa.Float(), nullable=False),
        sa.Column("drag_coefficient_assumed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("frontal_area_m2", sa.Float(), nullable=False),
        sa.Column("frontal_area_assumed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("motor_power_kw", sa.Float(), nullable=False),
        sa.Column("drivetrain_eff_assumed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("regen_eff_assumed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("model_name"),
    )

    op.create_table(
        "api_cache",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(length=256), nullable=False),
        sa.Column("json_data", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("ttl_seconds", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_api_cache_key", "api_cache", ["key"], unique=True)

    op.create_table(
        "prediction_scans",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("ev_model_ids", sa.Text(), nullable=True),
        sa.Column("input_json", sa.Text(), nullable=False),
        sa.Column("output_json", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("prediction_scans")
    op.drop_index("ix_api_cache_key", table_name="api_cache")
    op.drop_table("api_cache")
    op.drop_table("ev_models")
