"""Special price until (30 Nov 2026): a customer's negotiated price per month holds up to this
date (YYYY-MM-DD, its month included); from the month after, the plan's standard price is billed.
4S: 4,999 a month for three more months as our first customer, then the standard price.
plan_start_date: the month a plan's cycles count from when it began after go-live (a customer
moving from Monthly to Annually starts a new 12-month cycle that month).

Revision ID: k9specialprice01
Revises: k8platformplan01
"""
import sqlalchemy as sa
from alembic import op

revision = "k9specialprice01"
down_revision = "k8platformplan01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_billing_configs", sa.Column("special_price_until", sa.String(10), nullable=True))
    op.add_column("tenant_billing_configs", sa.Column("plan_start_date", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("tenant_billing_configs", "plan_start_date")
    op.drop_column("tenant_billing_configs", "special_price_until")
