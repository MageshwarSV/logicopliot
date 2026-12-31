"""mail_intake_sources: from when each check works, and "a reply makes a job only with an invoice"

shipment_check_from / ai_check_from: the moment a check was switched on for (now, or a chosen date and time);
NULL = every mail read, as before. reply_needs_invoice is off for every existing mailbox, so nothing changes.

Revision ID: zzzzzzzzzzzzzzzzzzzzzzzintakefrom01
Revises: zzzzzzzzzzzzzzzzzzzzzzexcmail01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzzzzzzintakefrom01"
down_revision = "zzzzzzzzzzzzzzzzzzzzzzexcmail01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("shipment_check_from", sa.DateTime(timezone=True), nullable=True))
    op.add_column("mail_intake_sources", sa.Column("ai_check_from", sa.DateTime(timezone=True), nullable=True))
    op.add_column("mail_intake_sources",
                  sa.Column("reply_needs_invoice", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    for c in ("reply_needs_invoice", "ai_check_from", "shipment_check_from"):
        op.drop_column("mail_intake_sources", c)
