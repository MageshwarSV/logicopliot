"""Sales > Onboarding: the branches the customer's ERP login may work in, and the last read of them.

Two new columns on sales_onboardings only.

Revision ID: zzzzzzzzzsalesonb02
Revises: zzzzzzzzzcomlist01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalesonb02"
down_revision = "zzzzzzzzzcomlist01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_onboardings", sa.Column("erp_branches", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("sales_onboardings", sa.Column("branch_read", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("sales_onboardings", "branch_read")
    op.drop_column("sales_onboardings", "erp_branches")
