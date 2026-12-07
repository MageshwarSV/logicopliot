"""tracking: BE status from the ERP (T12) - be_events, shipments.be_status / be_status_at / erp_status,
tenant_settings.be_reader

Revision ID: t0008
Revises: t0007
"""
import sqlalchemy as sa
from alembic import op

revision = "t0008"
down_revision = "t0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shipments", sa.Column("be_status", sa.String(20), nullable=False, server_default=""))
    op.add_column("shipments", sa.Column("be_status_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("shipments", sa.Column("erp_status", sa.String(40), nullable=False, server_default=""))
    op.add_column("tenant_settings", sa.Column("be_reader", sa.JSON(), nullable=True))
    op.create_table(
        "be_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("shipment_id", sa.String(36), nullable=False, index=True),
        sa.Column("erp_job_no", sa.String(60), nullable=False, server_default=""),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transaction", sa.String(60), nullable=False, server_default=""),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("error_code", sa.String(20), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(250), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("be_events")
    op.drop_column("tenant_settings", "be_reader")
    op.drop_column("shipments", "erp_status")
    op.drop_column("shipments", "be_status_at")
    op.drop_column("shipments", "be_status")
