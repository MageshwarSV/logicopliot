"""Sales leads: the exact place a salesperson pinned on the map (2026-12-26).

Revision ID: zzzzzzzzzzsalesmap01
Revises: zzzzzzzzzzportal03
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzsalesmap01"
down_revision = "zzzzzzzzzzportal03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_leads", sa.Column("pin_lat", sa.Float))
    op.add_column("sales_leads", sa.Column("pin_lng", sa.Float))


def downgrade() -> None:
    op.drop_column("sales_leads", "pin_lng")
    op.drop_column("sales_leads", "pin_lat")
