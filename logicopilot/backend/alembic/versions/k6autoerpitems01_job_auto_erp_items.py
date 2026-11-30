"""Jobs: auto_erp_items - the Auto ERP submission checklist shown on the job screen.

Revision ID: k6autoerpitems01
Revises: k5tenanthq01
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "k6autoerpitems01"
down_revision = "k5tenanthq01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("auto_erp_items", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "auto_erp_items")
