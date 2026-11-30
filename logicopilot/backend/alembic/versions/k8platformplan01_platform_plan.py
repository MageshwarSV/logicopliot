"""Platform plans: monthly / quarterly / semi-annual / annual (30 Nov 2026).

tenant_billing_configs.platform_plan - which plan the customer is on. Every existing row is
"monthly", so a customer already priced (4S at 4,999 a month) is billed exactly as before.
invoices.platform_plan / platform_cycle_start / platform_cycle_end - the plan and the months a
platform fee on the invoice covers, so the printed invoice can say so.

Revision ID: k8platformplan01
Revises: k7docketformat01
"""
import sqlalchemy as sa
from alembic import op

revision = "k8platformplan01"
down_revision = "k7docketformat01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_billing_configs",
                  sa.Column("platform_plan", sa.String(20), nullable=False, server_default="monthly"))
    op.add_column("invoices", sa.Column("platform_plan", sa.String(20), nullable=True))
    op.add_column("invoices", sa.Column("platform_cycle_start", sa.String(10), nullable=True))
    op.add_column("invoices", sa.Column("platform_cycle_end", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "platform_cycle_end")
    op.drop_column("invoices", "platform_cycle_start")
    op.drop_column("invoices", "platform_plan")
    op.drop_column("tenant_billing_configs", "platform_plan")
