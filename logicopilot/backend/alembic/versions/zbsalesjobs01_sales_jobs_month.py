"""Sales leads: one total of jobs a month (the streams become yes / no).

Revision ID: zbsalesjobs01
Revises: zasalespush01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "zbsalesjobs01"
down_revision = "zasalespush01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_leads", sa.Column("jobs_month", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_leads", "jobs_month")
