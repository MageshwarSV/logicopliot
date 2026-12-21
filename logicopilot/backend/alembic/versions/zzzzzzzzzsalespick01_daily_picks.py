"""Sales: the phone's daily New-leads batch (2026-12-22).

sales_targets: per salesperson, how many never-called New leads Today hands them a day (daily_new, default 10).
sales_daily_picks: one lead handed to one person on one India date; a partial unique index lets only one
open / called pick hold a lead per day (a skipped one goes back to the pool). New tables only - safe on prod.

Revision ID: zzzzzzzzzsalespick01
Revises: zzzzzzzzzmailignore01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalespick01"
down_revision = "zzzzzzzzzmailignore01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_targets",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("daily_new", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "sales_daily_picks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sales_daily_picks_day", "sales_daily_picks", ["day"])
    op.create_index("ix_sales_daily_picks_user_id", "sales_daily_picks", ["user_id"])
    op.create_index("ix_sales_daily_picks_lead_id", "sales_daily_picks", ["lead_id"])
    op.create_index("uq_sales_daily_pick_live", "sales_daily_picks", ["day", "lead_id"], unique=True,
                    postgresql_where=sa.text("status IN ('open', 'called')"))


def downgrade() -> None:
    op.drop_index("uq_sales_daily_pick_live", table_name="sales_daily_picks")
    op.drop_table("sales_daily_picks")
    op.drop_table("sales_targets")
