"""Sales CRM (2026-12-11): the new pipeline stages, demo details, follow-ups, proposals, customers
and sales levels. Existing leads move to the new stages; an open lead's planned next call becomes
its first follow-up, so nothing planned is lost.

Revision ID: zzzzzsalescrm01
Revises: zzzzchkcmp01
Create Date: 2026-12-11
"""
import uuid

import sqlalchemy as sa
from alembic import op

revision = "zzzzzsalescrm01"
down_revision = "zzzzchkcmp01"
branch_labels = None
depends_on = None

STAGE_MAP = {"called": "discussion", "qualified": "discussion", "appointment": "demo_scheduled",
             "demo": "decision_pending", "proposal": "decision_pending", "pilot": "implementation_pending"}
SOURCE_MAP = {"referral": "reference", "manual": "other"}


def _ts() -> list:
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    for name, col in (
        ("business_type", sa.Column("business_type", sa.String(30), nullable=False, server_default="")),
        ("pain_points", sa.Column("pain_points", sa.Text(), nullable=False, server_default="")),
        ("lost_competitor", sa.Column("lost_competitor", sa.String(255), nullable=False, server_default="")),
        ("lost_remarks", sa.Column("lost_remarks", sa.Text(), nullable=False, server_default="")),
        ("no_followup_reason", sa.Column("no_followup_reason", sa.String(500), nullable=False, server_default="")),
        ("created_by_id", sa.Column("created_by_id", sa.String(36), nullable=True)),
        ("updated_by_name", sa.Column("updated_by_name", sa.String(255), nullable=False, server_default="")),
    ):
        op.add_column("sales_leads", col)
    for name, col in (
        ("demo_type", sa.Column("demo_type", sa.String(20), nullable=False, server_default="in_person")),
        ("attendees", sa.Column("attendees", sa.String(500), nullable=False, server_default="")),
        ("streams", sa.Column("streams", sa.JSON(), nullable=True)),
        ("erp", sa.Column("erp", sa.String(100), nullable=False, server_default="")),
        ("manual_process", sa.Column("manual_process", sa.Text(), nullable=False, server_default="")),
        ("jobs_month", sa.Column("jobs_month", sa.Integer(), nullable=True)),
        ("pain_points", sa.Column("pain_points", sa.Text(), nullable=False, server_default="")),
        ("outcome", sa.Column("outcome", sa.String(30), nullable=False, server_default="")),
    ):
        op.add_column("sales_appointments", col)
    op.execute("UPDATE sales_appointments SET streams = '[]' WHERE streams IS NULL")
    op.execute("UPDATE sales_appointments SET outcome = 'no_show' WHERE status = 'no_show'")

    # "implementation_pending" is 22 characters: the old column held 20.
    op.alter_column("sales_leads", "stage", type_=sa.String(30), existing_type=sa.String(20), existing_nullable=False)
    for old, new in STAGE_MAP.items():
        op.execute(f"UPDATE sales_leads SET stage = '{new}' WHERE stage = '{old}'")
    for old, new in SOURCE_MAP.items():
        op.execute(f"UPDATE sales_leads SET source = '{new}' WHERE source = '{old}'")

    op.create_table(
        "sales_followups",
        sa.Column("id", sa.String(36), primary_key=True), *_ts(),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="call"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=True),
        sa.Column("owner_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("outcome", sa.Text(), nullable=False, server_default=""),
        sa.Column("next_action", sa.String(500), nullable=False, server_default=""),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
    )
    for c in ("lead_id", "due_at", "owner_id", "status"):
        op.create_index(f"ix_sales_followups_{c}", "sales_followups", [c])

    op.create_table(
        "sales_proposals",
        sa.Column("id", sa.String(36), primary_key=True), *_ts(),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("plan", sa.String(20), nullable=False, server_default="annual"),
        sa.Column("platform_fee", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("price_page", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("price_page_above", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("tier_pages", sa.Integer(), nullable=False, server_default="50000"),
        sa.Column("est_pages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("est_revenue", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("shared_at", sa.Date(), nullable=True),
        sa.Column("expected_close", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
        sa.UniqueConstraint("lead_id", "version", name="uq_sales_proposal_version"),
    )
    op.create_index("ix_sales_proposals_lead_id", "sales_proposals", ["lead_id"])

    op.create_table(
        "sales_customers",
        sa.Column("id", sa.String(36), primary_key=True), *_ts(),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("company", sa.String(255), nullable=False),
        sa.Column("contact_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("city", sa.String(100), nullable=False, server_default=""),
        sa.Column("streams", sa.JSON(), nullable=True),
        sa.Column("plan", sa.String(20), nullable=False, server_default=""),
        sa.Column("platform_fee", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("price_page", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("est_revenue", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("salesperson_id", sa.String(36), nullable=True),
        sa.Column("salesperson_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("won_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("handover_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("onboarding", sa.String(20), nullable=False, server_default="not_started"),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_sales_customers_salesperson_id", "sales_customers", ["salesperson_id"])

    op.create_table(
        "sales_members",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        *_ts(),
        sa.Column("level", sa.String(20), nullable=False, server_default="executive"),
    )

    # An open lead's planned next step becomes its first follow-up; a won lead gets its customer record.
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, next_action_at, next_action_note, owner_id, owner_name FROM sales_leads "
        "WHERE next_action_at IS NOT NULL AND stage NOT IN ('won', 'lost')")).fetchall()
    for r in rows:
        bind.execute(sa.text(
            "INSERT INTO sales_followups (id, lead_id, kind, due_at, owner_id, owner_name, note, status, created_by_name) "
            "VALUES (:id, :lead, 'call', :due, :owner, :owner_name, :note, 'open', 'Moved from the old next step')"),
            {"id": str(uuid.uuid4()), "lead": r[0], "due": r[1], "owner": r[3], "owner_name": r[4] or "", "note": r[2] or ""})
    won = bind.execute(sa.text(
        "SELECT id, company, contact_name, city, owner_id, owner_name, coalesce(won_at, updated_at) FROM sales_leads "
        "WHERE stage = 'won'")).fetchall()
    for r in won:
        bind.execute(sa.text(
            "INSERT INTO sales_customers (id, lead_id, company, contact_name, city, streams, salesperson_id, salesperson_name, "
            "won_at, created_by_name) VALUES (:id, :lead, :company, :contact, :city, '[]', :sp, :spn, :won, 'Moved from the old pipeline')"),
            {"id": str(uuid.uuid4()), "lead": r[0], "company": r[1], "contact": r[2] or "", "city": r[3] or "",
             "sp": r[4], "spn": r[5] or "", "won": r[6]})


def downgrade() -> None:
    op.drop_table("sales_members")
    op.drop_table("sales_customers")
    op.drop_table("sales_proposals")
    op.drop_table("sales_followups")
    for c in ("outcome", "pain_points", "jobs_month", "manual_process", "erp", "streams", "attendees", "demo_type"):
        op.drop_column("sales_appointments", c)
    for c in ("updated_by_name", "created_by_id", "no_followup_reason", "lost_remarks", "lost_competitor", "pain_points", "business_type"):
        op.drop_column("sales_leads", c)
    for old, new in SOURCE_MAP.items():
        op.execute(f"UPDATE sales_leads SET source = '{old}' WHERE source = '{new}'")
    back = {"discussion": "called", "on_hold": "qualified", "demo_scheduled": "appointment", "decision_pending": "demo",
            "implementation_pending": "pilot"}
    for new, old in back.items():
        op.execute(f"UPDATE sales_leads SET stage = '{old}' WHERE stage = '{new}'")
