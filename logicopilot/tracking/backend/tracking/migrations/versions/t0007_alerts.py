"""tracking: alerts (T11 phone alerts - each once per customer + key)

Revision ID: t0007
Revises: t0006
"""
import sqlalchemy as sa
from alembic import op

revision = "t0007"
down_revision = "t0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("key", sa.String(160), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("shipment_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("erp_job_no", sa.String(60), nullable=False, server_default=""),
        sa.Column("cargora_job_id", sa.String(36), nullable=True),
        sa.Column("title", sa.String(120), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending", index=True),
        sa.Column("owner_id", sa.String(36), nullable=True, index=True),
        sa.Column("sent_to", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_alert_key"),
    )


def downgrade() -> None:
    op.drop_table("alerts")
