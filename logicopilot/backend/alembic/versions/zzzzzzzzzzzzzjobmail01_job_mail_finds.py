"""job_mail_finds + dsr_profiles.mail_search: MBL / containers of a DSR's jobs from the customer's mailboxes.

Revision ID: zzzzzzzzzzzzzjobmail01
Revises: zzzzzzzzzzzzigmcntr01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzjobmail01"
down_revision = "zzzzzzzzzzzzigmcntr01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dsr_profiles", sa.Column("mail_search", sa.String(10), nullable=False, server_default="off"))
    op.create_table(
        "job_mail_finds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("erp_job_no", sa.String(60), nullable=False),
        sa.Column("mbl", sa.String(40), nullable=False, server_default=""),
        sa.Column("sure", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("containers", sa.JSON(), nullable=False),
        sa.Column("how", sa.String(10), nullable=False, server_default=""),
        sa.Column("subject", sa.String(300), nullable=False, server_default=""),
        sa.Column("seen", sa.JSON(), nullable=False),
        sa.Column("with_ai", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ai_pages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("looked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "erp_job_no", name="uq_job_mail_find"),
    )
    op.create_index("ix_job_mail_finds_tenant_id", "job_mail_finds", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("job_mail_finds")
    op.drop_column("dsr_profiles", "mail_search")
