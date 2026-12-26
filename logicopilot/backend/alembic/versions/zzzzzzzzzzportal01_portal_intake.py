"""Portal intake: pre-alerts a customer puts on its own web portal (portal_sources, portal_shipments).

Revision ID: zzzzzzzzzzportal01
Revises: zzzzzzzzzzbrain03
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzportal01"
down_revision = "zzzzzzzzzzbrain03"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _base() -> list:
    return [sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False)]


def _text(name: str, size: int, default: str | None = "") -> sa.Column:
    return sa.Column(name, sa.String(size), nullable=False, server_default=default)


def upgrade() -> None:
    op.create_table(
        "portal_sources", *_base(),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        _text("name", 255, None), _text("kind", 20, "foxconn"), _text("url", 500, None), _text("username", 255, None),
        sa.Column("password_encrypted", sa.Text, nullable=False),
        _text("custom_house", 20, None), _text("transport", 2, "S"),
        sa.Column("destination_mailbox_id", sa.String(36), sa.ForeignKey("connected_mailboxes.id", ondelete="CASCADE"), nullable=False),
        _text("mode", 10, "watch"),
        sa.Column("check_every_minutes", sa.Integer, nullable=False, server_default="5"),
        sa.Column("start_from", TS, nullable=False),
        _text("status", 20, "login_needed"), _text("status_note", 500),
        sa.Column("live_since", TS), _text("login_step", 10), sa.Column("login_step_at", TS),
        sa.Column("captcha_png", sa.Text), sa.Column("answer_encrypted", sa.Text), sa.Column("session_encrypted", sa.Text),
        sa.Column("last_check_at", TS), sa.Column("last_error", sa.Text))
    op.create_index("ix_portal_sources_tenant_id", "portal_sources", ["tenant_id"])
    op.create_table(
        "portal_shipments", *_base(),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("portal_sources.id", ondelete="CASCADE"), nullable=False),
        _text("request_no", 100, None), sa.Column("applied_at", TS), _text("house_bill", 100), _text("supplier", 300),
        _text("subject", 500), sa.Column("files", sa.JSON, nullable=False, server_default="[]"),
        _text("decision", 12, None), _text("note", 1000),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"), sa.Column("sent_at", TS),
        sa.UniqueConstraint("source_id", "request_no", name="uq_portal_shipments_source_request"))
    for col in ("tenant_id", "source_id", "decision"):
        op.create_index(f"ix_portal_shipments_{col}", "portal_shipments", [col])


def downgrade() -> None:
    op.drop_table("portal_shipments")
    op.drop_table("portal_sources")
