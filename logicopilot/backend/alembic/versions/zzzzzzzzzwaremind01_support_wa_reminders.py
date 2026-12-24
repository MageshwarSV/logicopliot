"""Late ticket reminders to our own WhatsApp group: one settings column on the inbox link.

Revision ID: zzzzzzzzzwaremind01
Revises: zzzzzzzzzwainbox01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzwaremind01"
down_revision = "zzzzzzzzzwainbox01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("support_wa_channel", sa.Column("reminders", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("support_wa_channel", "reminders")
