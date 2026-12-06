"""WhatsApp BI Snapshots, Batch 1: bi_settings, bi_channels, bi_destinations, bi_renders, bi_sends.
New tables only - no existing table changes.

Revision ID: zjbiwhatsapp01
Revises: ziavaluefix01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "zjbiwhatsapp01"
down_revision = "ziavaluefix01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def _base():
    return [sa.Column("id", sa.String(36), primary_key=True), *_stamps()]


def upgrade() -> None:
    op.create_table(
        "bi_settings",
        sa.Column("tenant_id", sa.String(36), primary_key=True), *_stamps(),
        sa.Column("whatsapp_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("daily_cap", sa.Integer(), nullable=False, server_default="50"),
    )
    op.create_table(
        "bi_channels", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("kind", sa.String(20), nullable=False, server_default="whatsapp_web"),
        sa.Column("status", sa.String(20), nullable=False, server_default="off"),
        sa.Column("phone", sa.String(32), nullable=False, server_default=""),
        sa.Column("display_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("session_enc", sa.Text(), nullable=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.UniqueConstraint("tenant_id", "kind", name="uq_bi_channel_tenant_kind"),
    )
    op.create_table(
        "bi_destinations", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("channel_id", sa.String(36), nullable=False, index=True),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(255), nullable=False, server_default=""),
        sa.Column("participants", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ticked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("present", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("channel_id", "external_id", name="uq_bi_destination_channel_ext"),
    )
    op.create_table(
        "bi_renders", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("kind", sa.String(30), nullable=False, server_default="test"),
        sa.Column("period", sa.String(40), nullable=False, server_default=""),
        sa.Column("file_path", sa.String(500), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=True),
    )
    op.create_table(
        "bi_sends", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("destination_id", sa.String(36), nullable=False, index=True),
        sa.Column("render_id", sa.String(36), nullable=False),
        sa.Column("dedupe_key", sa.String(200), nullable=False, unique=True),
        sa.Column("caption", sa.Text(), nullable=False, server_default=""),
        sa.Column("kind", sa.String(30), nullable=False, server_default="test"),
        sa.Column("status", sa.String(12), nullable=False, server_default="queued"),
        sa.Column("message_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("requested_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    for t in ("bi_sends", "bi_renders", "bi_destinations", "bi_channels", "bi_settings"):
        op.drop_table(t)
