"""Live dashboard TV screen links (only the token's hash is kept).

Revision ID: zflivescreens01
Revises: zderpregister01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "zflivescreens01"
down_revision = "zderpregister01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_screens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(100), nullable=False, server_default=""),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_dashboard_screens_tenant_id", "dashboard_screens", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("dashboard_screens")
