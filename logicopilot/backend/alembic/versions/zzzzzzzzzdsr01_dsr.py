"""DSR (Daily Status Report): one customer's DSR settings, and the values read from each ERP job's own screen.
Additive: two new tables, empty - nothing runs until a Tenant Admin sets up a DSR and switches it on.

Revision ID: zzzzzzzzzdsr01
Revises: zzzzzzzzzintknew01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzdsr01"
down_revision = "zzzzzzzzzintknew01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dsr_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("name", sa.String(100), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("run_time", sa.String(5), nullable=False, server_default="22:00"),
        sa.Column("customer", sa.String(255), nullable=False, server_default=""),
        sa.Column("stream", sa.String(40), nullable=False, server_default="Sea Import"),
        sa.Column("branches", sa.JSON(), nullable=False),
        sa.Column("jobs_from", sa.Date(), nullable=True),
        sa.Column("cleared_from", sa.Date(), nullable=True),
        sa.Column("sheets", sa.JSON(), nullable=False),
        sa.Column("cleared_sheet", sa.String(60), nullable=False, server_default="CLEARED"),
        sa.Column("changed_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "erp_job_details",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("erp_job_no", sa.String(60), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("tries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "erp_job_no", name="uq_erp_job_detail"),
    )


def downgrade() -> None:
    op.drop_table("erp_job_details")
    op.drop_table("dsr_profiles")
