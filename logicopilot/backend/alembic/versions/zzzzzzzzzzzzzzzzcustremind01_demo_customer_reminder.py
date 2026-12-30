"""sales_appointments.remind: the customer's WhatsApp reminder an hour before the demo ({name, phone}; null = off).

Revision ID: zzzzzzzzzzzzzzzzcustremind01
Revises: zzzzzzzzzzzzzzzsalesmeet01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzcustremind01"
down_revision = "zzzzzzzzzzzzzzzsalesmeet01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_appointments", sa.Column("remind", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_appointments", "remind")
