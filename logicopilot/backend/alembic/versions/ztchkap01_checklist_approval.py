"""checklist for approval: the company's mail settings, approval contacts, and each checklist mail sent

Revises zrowner01 (production's head) so production can take it without zmengine01; main joins it in
zumerge04.

Revision ID: ztchkap01
Revises: zrowner01
"""
import sqlalchemy as sa
from alembic import op

revision = "ztchkap01"
down_revision = "zrowner01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "checklist_mail_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("from_email", sa.String(255), nullable=False, server_default=""),
        sa.Column("from_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("smtp_host", sa.String(255), nullable=False, server_default=""),
        sa.Column("smtp_port", sa.Integer(), nullable=False, server_default="465"),
        sa.Column("imap_host", sa.String(255), nullable=False, server_default=""),
        sa.Column("imap_port", sa.Integer(), nullable=False, server_default="993"),
        sa.Column("username", sa.String(255), nullable=False, server_default=""),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("cc_default", sa.JSON(), nullable=True),
        sa.Column("cc_by_branch", sa.JSON(), nullable=True),
        sa.Column("subject_template", sa.Text(), nullable=False, server_default=""),
        sa.Column("body_template", sa.Text(), nullable=False, server_default=""),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_result", sa.Text(), nullable=False, server_default=""),
        *_stamps(),
    )
    op.create_table(
        "approval_contacts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client", sa.String(255), nullable=False, server_default=""),
        sa.Column("branch", sa.String(100), nullable=False, server_default=""),
        sa.Column("stream", sa.String(100), nullable=False, server_default=""),
        sa.Column("to_emails", sa.JSON(), nullable=False),
        sa.Column("cc_emails", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="admin"),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_stamps(),
    )
    op.create_index("ix_approval_contacts_tenant_id", "approval_contacts", ["tenant_id"])
    op.create_table(
        "checklist_sends",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("client", sa.String(255), nullable=False, server_default=""),
        sa.Column("branch", sa.String(100), nullable=False, server_default=""),
        sa.Column("stream", sa.String(100), nullable=False, server_default=""),
        sa.Column("to_emails", sa.JSON(), nullable=False),
        sa.Column("cc_emails", sa.JSON(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False, server_default=""),
        sa.Column("message_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("pdf_path", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="sent"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("sent_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reply_status", sa.String(20), nullable=False, server_default=""),
        sa.Column("reply_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("reply_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
    )
    for col in ("tenant_id", "job_id", "erp_job_no", "message_id", "sent_at"):
        op.create_index(f"ix_checklist_sends_{col}", "checklist_sends", [col])


def downgrade() -> None:
    op.drop_table("checklist_sends")
    op.drop_index("ix_approval_contacts_tenant_id", table_name="approval_contacts")
    op.drop_table("approval_contacts")
    op.drop_table("checklist_mail_settings")
