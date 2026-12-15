"""OOC Copy Automation phase 1: the quotation read robot's fields on the ERP job register, Send from on the
OOC mailbox, the mode a copy arrived in, the OOC copy rate, the OOC charges, and OOC lines on invoices.

Revision ID: zzzzzzzzzooccopy04
Revises: zzzzzzzzzregcols01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzooccopy04"
down_revision = "zzzzzzzzzregcols01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_job_register", sa.Column("quotation_branch_sno", sa.String(20), nullable=False, server_default=""))
    op.add_column("erp_job_register", sa.Column("quotation_no", sa.String(50), nullable=False, server_default=""))
    op.add_column("erp_job_register", sa.Column("quotation_read_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("erp_job_register", sa.Column("quotation_tries", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("erp_job_register", sa.Column("quotation_error", sa.Text(), nullable=False, server_default=""))
    op.add_column("erp_job_register", sa.Column("quotation_next_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("ooc_mailboxes", sa.Column("send_from", sa.String(10), nullable=False, server_default="own"))
    op.add_column("ooc_mailboxes", sa.Column("reply_to", sa.String(320), nullable=False, server_default=""))
    op.add_column("ooc_copies", sa.Column("received_mode", sa.String(10), nullable=False, server_default=""))
    op.add_column("ooc_copies", sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenant_billing_configs", sa.Column("ooc_copy_rate", sa.Float(), nullable=False, server_default="1"))
    op.add_column("invoices", sa.Column("ooc_copies", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("invoices", sa.Column("ooc_rate", sa.Float(), nullable=False, server_default="0"))
    op.add_column("invoices", sa.Column("ooc_amount", sa.Float(), nullable=False, server_default="0"))
    op.create_table(
        "ooc_charges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("ooc_copy_id", sa.String(36), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("ooc_copy_id", name="uq_ooc_charge_copy"),
    )


def downgrade() -> None:
    op.drop_table("ooc_charges")
    for t, c in (("invoices", "ooc_amount"), ("invoices", "ooc_rate"), ("invoices", "ooc_copies"),
                 ("tenant_billing_configs", "ooc_copy_rate"), ("ooc_copies", "last_checked_at"),
                 ("ooc_copies", "received_mode"), ("ooc_mailboxes", "reply_to"), ("ooc_mailboxes", "send_from"),
                 ("erp_job_register", "quotation_next_at"), ("erp_job_register", "quotation_error"),
                 ("erp_job_register", "quotation_tries"), ("erp_job_register", "quotation_read_at"),
                 ("erp_job_register", "quotation_no"), ("erp_job_register", "quotation_branch_sno")):
        op.drop_column(t, c)
