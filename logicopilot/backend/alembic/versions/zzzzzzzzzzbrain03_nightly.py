"""Cargora Brain: the nightly download's switch and hours, per customer (2026-12-26).

Revision ID: zzzzzzzzzzbrain03
Revises: zzzzzzzzzzsalesmap01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzbrain03"
down_revision = "zzzzzzzzzzsalesmap01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("brain_settings", sa.Column("nightly", sa.JSON))


def downgrade() -> None:
    op.drop_column("brain_settings", "nightly")
