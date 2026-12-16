"""OOC Copy Forwarding: the mail footer on the OOC mailbox (16 Dec 2026) - on by default, empty text = the
standard line "Delivered by Cargora AI for {company} - ...".

Revision ID: zzzzzzzzzoocfoot01
Revises: zzzzzzzzzooclog01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzoocfoot01"
down_revision = "zzzzzzzzzooclog01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_mailboxes", sa.Column("footer_on", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("ooc_mailboxes", sa.Column("footer_text", sa.String(500), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("ooc_mailboxes", "footer_text")
    op.drop_column("ooc_mailboxes", "footer_on")
