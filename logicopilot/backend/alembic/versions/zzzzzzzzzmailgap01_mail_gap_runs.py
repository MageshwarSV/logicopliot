"""mail intake: Gap check runs (ERP jobs vs Cargora jobs, and why each missing one's mail was not forwarded).

Revision ID: zzzzzzzzzmailgap01
Revises: zzzzzzzzzintkrule01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzmailgap01"
down_revision = "zzzzzzzzzintkrule01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mail_gap_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shipment_type", sa.String(40), nullable=False),
        sa.Column("branch", sa.String(20), nullable=False, server_default=""),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("source_ids", sa.JSON(), nullable=False),
        sa.Column("run_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("totals", sa.JSON(), nullable=False),
        sa.Column("rows", sa.JSON(), nullable=False),
    )
    op.create_index("ix_mail_gap_runs_tenant_id", "mail_gap_runs", ["tenant_id"])
    op.create_index("ix_mail_gap_runs_created_at", "mail_gap_runs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_mail_gap_runs_created_at", table_name="mail_gap_runs")
    op.drop_index("ix_mail_gap_runs_tenant_id", table_name="mail_gap_runs")
    op.drop_table("mail_gap_runs")
