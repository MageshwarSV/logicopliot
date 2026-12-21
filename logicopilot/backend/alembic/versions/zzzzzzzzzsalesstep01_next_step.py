"""Sales next step: lead next_step_type / last_contact_at / no_answer_count, follow-up step (2026-12-22).

Backfill (safe on production data, read from what is there): last_contact_at = the lead's latest call /
WhatsApp / email / meeting / demo activity; next_step_type = its earliest open follow-up's kind
(call -> call, meeting -> meeting, WhatsApp / email -> send_details). no_answer_count starts at 0.

Revision ID: zzzzzzzzzsalesstep01
Revises: zzzzzzzzzsaleserp01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalesstep01"
down_revision = "zzzzzzzzzsaleserp01"
branch_labels = None
depends_on = None

KIND_STEP = {"call": "call", "meeting": "meeting", "whatsapp": "send_details", "email": "send_details"}


def upgrade() -> None:
    op.add_column("sales_leads", sa.Column("next_step_type", sa.String(20), nullable=False, server_default=""))
    op.add_column("sales_leads", sa.Column("last_contact_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sales_leads", sa.Column("no_answer_count", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_sales_leads_last_contact_at", "sales_leads", ["last_contact_at"])
    op.add_column("sales_followups", sa.Column("step", sa.String(20), nullable=False, server_default=""))

    bind = op.get_bind()
    last = bind.execute(sa.text(
        "SELECT lead_id, MAX(created_at) FROM sales_activities "
        "WHERE kind IN ('call', 'whatsapp', 'email', 'meeting', 'demo') GROUP BY lead_id")).fetchall()
    for lead_id, at in last:
        bind.execute(sa.text("UPDATE sales_leads SET last_contact_at = :at WHERE id = :id"), {"at": at, "id": lead_id})
    seen = set()
    for lead_id, kind in bind.execute(sa.text(
            "SELECT lead_id, kind FROM sales_followups WHERE status = 'open' ORDER BY due_at")).fetchall():
        if lead_id in seen:
            continue
        seen.add(lead_id)
        bind.execute(sa.text("UPDATE sales_leads SET next_step_type = :t WHERE id = :id"),
                     {"t": KIND_STEP.get(kind, "call"), "id": lead_id})


def downgrade() -> None:
    op.drop_column("sales_followups", "step")
    op.drop_index("ix_sales_leads_last_contact_at", table_name="sales_leads")
    op.drop_column("sales_leads", "no_answer_count")
    op.drop_column("sales_leads", "last_contact_at")
    op.drop_column("sales_leads", "next_step_type")
