"""Cargora Brain: two new tables (job checks, per-customer settings). Nothing existing changes.

Revision ID: zzzzzzzzzzbrain01
Revises: zzzzzzzzzzawbcharges02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzbrain01"
down_revision = "zzzzzzzzzzawbcharges02"
branch_labels = None
depends_on = None


def _stamps():
    return (sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def upgrade() -> None:
    op.create_table(
        "brain_job_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("job_id", sa.String(36), nullable=False, unique=True),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("stream", sa.String(40), nullable=False, server_default=""),
        sa.Column("branch", sa.String(20), nullable=False, server_default=""),
        sa.Column("importer", sa.String(255), nullable=False, server_default=""),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("final_file", sa.String(255), nullable=False, server_default=""),
        sa.Column("lines_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lines_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fields", sa.JSON(), nullable=False), *_stamps())
    op.create_table(
        "brain_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, unique=True),
        sa.Column("erp_own", sa.JSON(), nullable=False),
        sa.Column("show_erp", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("changed_by", sa.String(255), nullable=False, server_default=""), *_stamps())


def downgrade() -> None:
    op.drop_table("brain_settings")
    op.drop_table("brain_job_checks")
