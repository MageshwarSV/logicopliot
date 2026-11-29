"""Tenants: head office city (shown with the state under the name on the Super Admin Tenants screen).

Revision ID: k5tenanthq01
Revises: k4autoprint01
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "k5tenanthq01"
down_revision = "k4autoprint01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("hq_city", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "hq_city")
