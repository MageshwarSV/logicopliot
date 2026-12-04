"""Sales portal collecting agent: the sales_collect_runs table (one row per run).

Revision ID: z8salescollect01
Revises: z7sales01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z8salescollect01"
down_revision = "z7sales01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_collect_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("started_by_id", sa.String(36), nullable=True),
        sa.Column("started_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("areas", sa.JSON(), nullable=False),
        sa.Column("terms", sa.JSON(), nullable=False),
        sa.Column("max_searches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("searches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("websites_checked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("log", sa.JSON(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_sales_collect_runs_status", "sales_collect_runs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_sales_collect_runs_status", table_name="sales_collect_runs")
    op.drop_table("sales_collect_runs")
