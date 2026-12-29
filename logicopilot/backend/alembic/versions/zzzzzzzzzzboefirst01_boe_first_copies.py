"""BoE first copy -> Bond Documents: boe_first_copies (new table) and ooc_mailboxes.first_copy_mode (off by default).

Revision ID: zzzzzzzzzzboefirst01
Revises: zzzzzzzzzzwaquestion01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzboefirst01"
down_revision = "zzzzzzzzzzwaquestion01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_mailboxes", sa.Column("first_copy_mode", sa.String(10), nullable=False, server_default="off"))
    op.create_table(
        "boe_first_copies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("mailbox_id", sa.String(36), nullable=False, index=True),
        sa.Column("message_id", sa.String(998), nullable=False),
        sa.Column("uid", sa.Integer(), nullable=True),
        sa.Column("subject", sa.String(500), nullable=False, server_default=""),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("be_no", sa.String(20), nullable=False, server_default="", index=True),
        sa.Column("be_date", sa.String(10), nullable=False, server_default=""),
        sa.Column("be_type", sa.String(5), nullable=False, server_default=""),
        sa.Column("port_code", sa.String(10), nullable=False, server_default=""),
        sa.Column("pdf_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("importer_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("read", sa.JSON(), nullable=True),
        sa.Column("job_id", sa.String(36), nullable=True, index=True),
        sa.Column("job_reference", sa.String(255), nullable=False, server_default=""),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("matched_by", sa.String(20), nullable=False, server_default=""),
        sa.Column("warehouse_code", sa.String(60), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("filled", sa.JSON(), nullable=True),
        sa.Column("kept", sa.JSON(), nullable=True),
        sa.Column("mode", sa.String(10), nullable=False, server_default=""),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("mailbox_id", "message_id", name="uq_boe_first_copy_mail"),
    )


def downgrade() -> None:
    op.drop_table("boe_first_copies")
    op.drop_column("ooc_mailboxes", "first_copy_mode")
