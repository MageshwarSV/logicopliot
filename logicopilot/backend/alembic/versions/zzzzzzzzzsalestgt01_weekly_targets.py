"""Sales: weekly targets per salesperson (2026-12-22) - calls, discussions, demos booked, moved to Decision,
handed over. New columns with defaults on sales_targets - safe on prod.

Revision ID: zzzzzzzzzsalestgt01
Revises: zzzzzzzzzsaleshand01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalestgt01"
down_revision = "zzzzzzzzzsaleshand01"
branch_labels = None
depends_on = None

COLS = {"calls": "50", "discussions": "10", "demos": "4", "decisions": "2", "handovers": "1"}


def upgrade() -> None:
    for name, default in COLS.items():
        op.add_column("sales_targets", sa.Column(name, sa.Integer(), nullable=False, server_default=default))


def downgrade() -> None:
    for name in COLS:
        op.drop_column("sales_targets", name)
