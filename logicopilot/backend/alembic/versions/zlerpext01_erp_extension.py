"""Cargora ERP extension X0+X1: ext_settings, ext_devices, erp_observations. New tables only.

Revision ID: zlerpext01
Revises: zkbisnap01
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "zlerpext01"
down_revision = "zkbisnap01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    op.create_table("ext_settings", sa.Column("tenant_id", sa.String(36), primary_key=True), *_stamps(),
                    sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "ext_devices", sa.Column("id", sa.String(36), primary_key=True), *_stamps(),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("user_id", sa.String(36), nullable=False, index=True),
        sa.Column("user_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("label", sa.String(120), nullable=False, server_default=""),
        sa.Column("version", sa.String(20), nullable=False, server_default=""),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "erp_observations", sa.Column("id", sa.String(36), primary_key=True), *_stamps(),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("device_id", sa.String(36), nullable=False, index=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("event", sa.String(20), nullable=False, server_default="save"),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default="", index=True),
        sa.Column("job_id", sa.String(36), nullable=True, index=True),
        sa.Column("page", sa.String(300), nullable=False, server_default=""),
        sa.Column("fields", sa.JSON(), nullable=True),
        sa.Column("mapped", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    for t in ("erp_observations", "ext_devices", "ext_settings"):
        op.drop_table(t)
