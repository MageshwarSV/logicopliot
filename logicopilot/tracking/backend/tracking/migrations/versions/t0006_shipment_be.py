"""tracking: shipments.be_no + be_date (the Bill of Entry, read from the ERP)

Revision ID: t0006
Revises: t0005
"""
import sqlalchemy as sa
from alembic import op

revision = "t0006"
down_revision = "t0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shipments", sa.Column("be_no", sa.String(30), nullable=False, server_default=""))
    op.add_column("shipments", sa.Column("be_date", sa.String(10), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("shipments", "be_date")
    op.drop_column("shipments", "be_no")
