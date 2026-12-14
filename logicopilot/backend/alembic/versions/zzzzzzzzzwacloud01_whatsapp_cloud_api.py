"""WhatsApp Cloud API: template messages Cargora sends to individual people, and every status
webhook (once each) with Meta's pricing for per-tenant billing. Additive: two new tables.

Revision ID: zzzzzzzzzwacloud01
Revises: zzzzzzzzzintkname01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzwacloud01"
down_revision = "zzzzzzzzzintkname01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wa_cloud_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("to_phone", sa.String(32), nullable=False),
        sa.Column("template_name", sa.String(120), nullable=False),
        sa.Column("language", sa.String(20), nullable=False, server_default="en"),
        sa.Column("purpose", sa.String(60), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(200), nullable=True, unique=True),
        sa.Column("wamid", sa.String(200), nullable=True, unique=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("status_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(40), nullable=False, server_default=""),
        sa.Column("error_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("pricing_category", sa.String(40), nullable=False, server_default=""),
        sa.Column("pricing_model", sa.String(40), nullable=False, server_default=""),
        sa.Column("pricing_type", sa.String(40), nullable=False, server_default=""),
        sa.Column("billable", sa.Boolean(), nullable=True),
        sa.Column("conversation_id", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_wa_cloud_messages_tenant_id", "wa_cloud_messages", ["tenant_id"])
    op.create_table(
        "wa_cloud_status_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("event_key", sa.String(300), nullable=False, unique=True),
        sa.Column("wamid", sa.String(200), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pricing", sa.JSON(), nullable=True),
        sa.Column("errors", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_wa_cloud_status_events_wamid", "wa_cloud_status_events", ["wamid"])
    op.create_index("ix_wa_cloud_status_events_tenant_id", "wa_cloud_status_events", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("wa_cloud_status_events")
    op.drop_table("wa_cloud_messages")
