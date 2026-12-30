"""system_settings.sales_config (the team's one meeting link) and sales_appointments.booked_by_id (who else
gets the demo reminders).

Revision ID: zzzzzzzzzzzzzzzsalesmeet01
Revises: zzzzzzzzzzzzzzsalessetup01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzsalesmeet01"
down_revision = "zzzzzzzzzzzzzzsalessetup01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_settings", sa.Column("sales_config", sa.JSON(), nullable=True))
    op.add_column("sales_appointments", sa.Column("booked_by_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_appointments", "booked_by_id")
    op.drop_column("system_settings", "sales_config")
