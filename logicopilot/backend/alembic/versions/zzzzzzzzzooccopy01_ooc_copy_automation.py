"""OOC Copy Automation: settings per ICEGATE mailbox, customer emails per ERP quotation, one row per OOC
mail handled; the ERP job register keeps the job's quotation. Additive.

Revision ID: zzzzzzzzzooccopy01
Revises: zzzzzzzzzwacloud01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzooccopy01"
down_revision = "zzzzzzzzzwacloud01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.add_column("erp_job_register", sa.Column("quotation", sa.String(255), nullable=False, server_default=""))
    op.create_table(
        "ooc_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False, unique=True),
        sa.Column("mode", sa.String(10), nullable=False, server_default="off"),
        sa.Column("start_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_every_minutes", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("last_uid", sa.Integer(), nullable=True),
        sa.Column("uid_validity", sa.String(40), nullable=True),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("changed_by", sa.String(255), nullable=False, server_default=""),
        *_stamps(),
    )
    op.create_index("ix_ooc_settings_tenant_id", "ooc_settings", ["tenant_id"])
    op.create_table(
        "ooc_quotation_emails",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("quotation", sa.String(255), nullable=False),
        sa.Column("quotation_key", sa.String(255), nullable=False),
        sa.Column("emails", sa.Text(), nullable=False, server_default=""),
        sa.Column("note", sa.String(255), nullable=False, server_default=""),
        *_stamps(),
        sa.UniqueConstraint("tenant_id", "quotation_key", name="uq_ooc_quotation_email"),
    )
    op.create_index("ix_ooc_quotation_emails_tenant_id", "ooc_quotation_emails", ["tenant_id"])
    op.create_table(
        "ooc_copies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("message_id", sa.String(998), nullable=False),
        sa.Column("uid", sa.Integer(), nullable=True),
        sa.Column("subject", sa.String(500), nullable=False, server_default=""),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("be_no", sa.String(20), nullable=False, server_default=""),
        sa.Column("be_date", sa.String(10), nullable=False, server_default=""),
        sa.Column("port_code", sa.String(10), nullable=False, server_default=""),
        sa.Column("mode", sa.String(10), nullable=False, server_default=""),
        sa.Column("mawb", sa.String(60), nullable=False, server_default=""),
        sa.Column("hawb", sa.String(60), nullable=False, server_default=""),
        sa.Column("pdf_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("party_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("quotation", sa.String(255), nullable=False, server_default=""),
        sa.Column("emails", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
        sa.UniqueConstraint("source_id", "message_id", name="uq_ooc_copy_source_msg"),
    )
    op.create_index("ix_ooc_copies_tenant_id", "ooc_copies", ["tenant_id"])
    op.create_index("ix_ooc_copies_source_id", "ooc_copies", ["source_id"])
    op.create_index("ix_ooc_copies_be_no", "ooc_copies", ["be_no"])
    op.create_index("ix_ooc_copies_status", "ooc_copies", ["status"])


def downgrade() -> None:
    op.drop_table("ooc_copies")
    op.drop_table("ooc_quotation_emails")
    op.drop_table("ooc_settings")
    op.drop_column("erp_job_register", "quotation")
