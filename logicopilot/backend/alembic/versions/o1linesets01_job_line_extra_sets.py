"""Add jobs.line_extra_sets - a product-line group's "Add row" sets beyond the first (the DEEC
Details on Sea/Air Export): {group title: {"<set>|<row>": [{label: value}, ...]}}.

Additive, nullable - every existing job is unchanged.

Revision ID: o1linesets01
Revises: n8returnableconsignee01
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "o1linesets01"
down_revision = "n8returnableconsignee01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("line_extra_sets", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "line_extra_sets")
