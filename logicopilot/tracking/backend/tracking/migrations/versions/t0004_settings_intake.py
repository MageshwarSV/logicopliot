"""tracking: tenant_settings.job_fields + intake_since (intake from jobs / ERP register / extension)

Revision ID: t0004
Revises: t0003
"""
import sqlalchemy as sa
from alembic import op

revision = "t0004"
down_revision = "t0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_settings", sa.Column("job_fields", sa.JSON(), nullable=True))
    op.add_column("tenant_settings", sa.Column("intake_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("tenant_settings", "intake_since")
    op.drop_column("tenant_settings", "job_fields")
