"""sales_customers.setup: the implementation's steps with their dates (Sales Dashboard > Implementation).

Revision ID: zzzzzzzzzzzzzzsalessetup01
Revises: zzzzzzzzzzzzzjobmail01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzsalessetup01"
down_revision = "zzzzzzzzzzzzzjobmail01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_customers", sa.Column("setup", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("sales_customers", "setup")
