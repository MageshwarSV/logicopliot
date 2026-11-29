"""Office printing (P4): when automatic printing was switched on, so the backlog never prints.

Revision ID: k4autoprint01
Revises: k3printprofiles01
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "k4autoprint01"
down_revision = "k3printprofiles01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("auto_print_enabled_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "auto_print_enabled_at")
