"""Sales phone Focus: lead focus / referred_by / won_at, and the team goal (first goal: 10 customers,
7 Dec 2026 - 6 Jan 2027, changeable on the Goal page).

Revision ID: zcsalesfocus01
Revises: zbsalesjobs01
Create Date: 2026-12-05
"""
import uuid
from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "zcsalesfocus01"
down_revision = "zbsalesjobs01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_leads", sa.Column("focus", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("sales_leads", sa.Column("referred_by", sa.String(255), nullable=False, server_default=""))
    op.add_column("sales_leads", sa.Column("won_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_sales_leads_focus", "sales_leads", ["focus"])
    op.execute("UPDATE sales_leads SET focus = true WHERE interest = 'hot' AND stage NOT IN ('won', 'lost')")
    op.execute("UPDATE sales_leads SET won_at = updated_at WHERE stage = 'won'")
    goals = op.create_table(
        "sales_goals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("target", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("won_by", sa.JSON(), nullable=False),
    )
    op.bulk_insert(goals, [{"id": str(uuid.uuid4()), "target": 10, "start_date": date(2026, 12, 7),
                            "end_date": date(2027, 1, 6), "won_by": []}])


def downgrade() -> None:
    op.drop_table("sales_goals")
    op.drop_index("ix_sales_leads_focus", table_name="sales_leads")
    for c in ("won_at", "referred_by", "focus"):
        op.drop_column("sales_leads", c)
