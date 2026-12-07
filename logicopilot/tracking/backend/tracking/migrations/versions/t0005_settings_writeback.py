"""tracking: tenant_settings.writeback (which ERP box each found value goes into, ERP date format)

Revision ID: t0005
Revises: t0004
"""
import sqlalchemy as sa
from alembic import op

revision = "t0005"
down_revision = "t0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_settings", sa.Column("writeback", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenant_settings", "writeback")
