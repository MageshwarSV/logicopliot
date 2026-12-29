"""LEO copies (export) beside OOC copies: copy_kind ("ooc" / "leo") on the mailboxes, customer emails, copies and
sent log. Every existing row is "ooc". One address may be an OOC mailbox and a LEO mailbox.

Revision ID: zzzzzzzzzzleocopy01
Revises: zzzzzzzzzzboefirst01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzleocopy01"
down_revision = "zzzzzzzzzzboefirst01"
branch_labels = None
depends_on = None

TABLES = ("ooc_mailboxes", "ooc_quotation_emails", "ooc_copies", "ooc_send_logs")


def upgrade() -> None:
    for t in TABLES:
        op.add_column(t, sa.Column("copy_kind", sa.String(5), nullable=False, server_default="ooc"))
    op.drop_constraint("ooc_mailboxes_email_key", "ooc_mailboxes", type_="unique")
    op.create_unique_constraint("uq_ooc_mailbox_email_kind", "ooc_mailboxes", ["email", "copy_kind"])
    op.drop_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", type_="unique")
    op.create_unique_constraint("uq_ooc_quotation_email", "ooc_quotation_emails",
                                ["tenant_id", "copy_kind", "quotation_key", "branch_key"])


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DELETE FROM {t} WHERE copy_kind <> 'ooc'")
    op.drop_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", type_="unique")
    op.create_unique_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", ["tenant_id", "quotation_key", "branch_key"])
    op.drop_constraint("uq_ooc_mailbox_email_kind", "ooc_mailboxes", type_="unique")
    op.create_unique_constraint("ooc_mailboxes_email_key", "ooc_mailboxes", ["email"])
    for t in TABLES:
        op.drop_column(t, "copy_kind")
