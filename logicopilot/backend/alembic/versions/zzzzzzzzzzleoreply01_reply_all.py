"""LEO copies as a reply-all in the shipment's mail conversation: ooc_mailboxes.send_how ("emails" as before, or
"reply" - what LEO mailboxes start with) and ooc_copies.reply (the conversation found, who gets it, and why).

Revision ID: zzzzzzzzzzleoreply01
Revises: zzzzzzzzzzleocopy01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzleoreply01"
down_revision = "zzzzzzzzzzleocopy01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_mailboxes", sa.Column("send_how", sa.String(10), nullable=False, server_default="emails"))
    op.add_column("ooc_copies", sa.Column("reply", sa.JSON(), nullable=True))
    op.execute("UPDATE ooc_mailboxes SET send_how = 'reply' WHERE copy_kind = 'leo'")


def downgrade() -> None:
    op.execute("UPDATE ooc_copies SET status = 'no_quotation' WHERE status IN ('no_chain', 'pick_chain')")
    op.drop_column("ooc_copies", "reply")
    op.drop_column("ooc_mailboxes", "send_how")
