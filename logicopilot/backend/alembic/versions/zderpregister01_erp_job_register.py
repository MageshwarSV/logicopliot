"""ERP job register: every Live IMPEX job (from its Pending / Completed Jobs reports), and the
Cargora job that created it - for "jobs in the ERP vs Cargora, and the gap".

Revision ID: zderpregister01
Revises: zcsalesfocus01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "zderpregister01"
down_revision = "zcsalesfocus01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "erp_job_register",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("erp_job_no", sa.String(100), nullable=False),
        sa.Column("job_date", sa.Date(), nullable=True),
        sa.Column("branch", sa.String(20), nullable=False, server_default=""),
        sa.Column("job_type", sa.String(20), nullable=False, server_default=""),
        sa.Column("trans_mode", sa.String(20), nullable=False, server_default=""),
        sa.Column("stream", sa.String(40), nullable=False, server_default=""),
        sa.Column("party_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("be_sb_no", sa.String(50), nullable=False, server_default=""),
        sa.Column("be_sb_date", sa.Date(), nullable=True),
        sa.Column("invoice_no", sa.String(255), nullable=False, server_default=""),
        sa.Column("load_port", sa.String(255), nullable=False, server_default=""),
        sa.Column("dest_port", sa.String(255), nullable=False, server_default=""),
        sa.Column("report", sa.String(20), nullable=False, server_default=""),
        sa.Column("source", sa.String(20), nullable=False, server_default="excel"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cargora_job_id", sa.String(36), nullable=True),
        sa.Column("matched_by", sa.String(20), nullable=False, server_default=""),
        sa.UniqueConstraint("tenant_id", "erp_job_no", name="uq_erp_job_register_job"),
    )
    for col in ("tenant_id", "job_date", "branch", "stream", "cargora_job_id"):
        op.create_index(f"ix_erp_job_register_{col}", "erp_job_register", [col])


def downgrade() -> None:
    op.drop_table("erp_job_register")
