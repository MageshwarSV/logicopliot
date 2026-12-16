"""OOC Copy Forwarding: "Live from" on the OOC mailbox (16 Dec 2026) - while On, copies received since this
time go to their customer once the quotation name + branch is active, whatever mode they arrived in.

Revision ID: zzzzzzzzzooclive01
Revises: zzzzzzzzzoocact01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzooclive01"
down_revision = "zzzzzzzzzoocact01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_mailboxes", sa.Column("live_from", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("ooc_mailboxes", "live_from")
