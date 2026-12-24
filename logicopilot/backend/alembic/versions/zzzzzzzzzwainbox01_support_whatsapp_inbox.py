"""Support WhatsApp inbox: chosen WhatsApp groups' messages become tickets. New tables only.

Revision ID: zzzzzzzzzwainbox01
Revises: zzzzzzzzzpartysug01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzwainbox01"
down_revision = "zzzzzzzzzpartysug01"
branch_labels = None
depends_on = None


def _stamps() -> list:
    return [sa.Column(c, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
            for c in ("created_at", "updated_at")]


def _s(name: str, n: int, default: str = "") -> sa.Column:
    return sa.Column(name, sa.String(n), nullable=False, server_default=default)


def _t(name: str) -> sa.Column:
    return sa.Column(name, sa.Text(), nullable=False, server_default="")


def upgrade() -> None:
    op.create_table(
        "support_wa_channel",
        sa.Column("id", sa.String(36), primary_key=True),
        _s("status", 20, "off"), _s("phone", 32), _s("display_name", 255),
        sa.Column("session_enc", sa.Text(), nullable=True),
        sa.Column("team", sa.JSON(), nullable=True),
        sa.Column("last_connected_at", sa.DateTime(timezone=True), nullable=True),
        _t("last_error"),
        sa.Column("down_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("down_told", sa.Boolean(), nullable=False, server_default=sa.false()),
        *_stamps())
    op.create_table(
        "support_wa_groups",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("jid", sa.String(128), nullable=False, unique=True),
        _s("name", 255),
        sa.Column("watching", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("watch_since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        _s("module", 100), _s("mode", 10, "auto"),
        *_stamps())
    op.create_table(
        "support_wa_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("wa_id", sa.String(128), nullable=False, unique=True),
        sa.Column("group_id", sa.String(36), nullable=False),
        _s("sender_id", 128), _s("sender_name", 255),
        sa.Column("from_me", sa.Boolean(), nullable=False, server_default=sa.false()),
        _t("text"), _s("quoted_wa_id", 128), _t("quoted_text"), _s("photo_path", 500), _s("photo_type", 100),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        _s("status", 10, "waiting"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_try_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps())
    op.create_index("ix_support_wa_messages_group_id", "support_wa_messages", ["group_id"])
    op.create_index("ix_support_wa_messages_status", "support_wa_messages", ["status"])
    op.create_table(
        "support_wa_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("group_id", sa.String(36), nullable=False),
        _s("sender_id", 128), _s("sender_name", 255),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        _t("text"),
        sa.Column("message_ids", sa.JSON(), nullable=True),
        _s("result", 10, "ignored"), _t("reason"),
        sa.Column("item_id", sa.String(36), nullable=True),
        sa.Column("draft", sa.JSON(), nullable=True),
        *_stamps())
    op.create_index("ix_support_wa_reports_group_id", "support_wa_reports", ["group_id"])
    op.create_index("ix_support_wa_reports_item_id", "support_wa_reports", ["item_id"])


def downgrade() -> None:
    for t in ("support_wa_reports", "support_wa_messages", "support_wa_groups", "support_wa_channel"):
        op.drop_table(t)
