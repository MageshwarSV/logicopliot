"""OOC Copy Automation: the sent log - every OOC copy mail sent or tried, live or test (16 Dec 2026).

Revision ID: zzzzzzzzzooclog01
Revises: zzzzzzzzzooccopy04
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzooclog01"
down_revision = "zzzzzzzzzooccopy04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ooc_send_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("mailbox_id", sa.String(36), nullable=False),
        sa.Column("ooc_copy_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("from_email", sa.String(320), nullable=False, server_default=""),
        sa.Column("to_emails", sa.Text(), nullable=False, server_default=""),
        sa.Column("would_go_to", sa.Text(), nullable=False, server_default=""),
        sa.Column("subject", sa.String(500), nullable=False, server_default=""),
        sa.Column("attachments", sa.Text(), nullable=False, server_default=""),
        sa.Column("be_no", sa.String(20), nullable=False, server_default=""),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("quotation", sa.String(255), nullable=False, server_default=""),
        sa.Column("quotation_branch", sa.String(255), nullable=False, server_default=""),
        sa.Column("message_id", sa.String(998), nullable=False, server_default=""),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ooc_send_logs_tenant_id", "ooc_send_logs", ["tenant_id"])
    op.create_index("ix_ooc_send_logs_mailbox_id", "ooc_send_logs", ["mailbox_id"])
    op.create_index("ix_ooc_send_logs_ooc_copy_id", "ooc_send_logs", ["ooc_copy_id"])
    op.create_index("ix_ooc_send_logs_sent_at", "ooc_send_logs", ["sent_at"])


def downgrade() -> None:
    op.drop_table("ooc_send_logs")
