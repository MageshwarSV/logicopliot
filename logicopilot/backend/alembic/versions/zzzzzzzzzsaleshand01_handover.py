"""Sales: hand-over to Support at Implementation Pending (2026-12-22).

sales_customers gets the hand-over fields (handed_over_at, erp, jobs_month, setup_contact, setup_phone,
support_item_id). Data: every lead already at Implementation Pending without a customer record (5WAY,
Bhuvaneswari on prod) gets one - never a second for the same lead or the same company. "Same company" here is
looser than company_key (plural words and "India" ignored), because prod has "5 WAYS LOGISTICS SOLUTIONS" and an
imported "5 Way Logistics Solutions India" - the older lead keeps the record. The fee and price are left empty (0)
for the Sales admin to fill on the website; nothing is sent to Support for these.

Revision ID: zzzzzzzzzsaleshand01
Revises: zzzzzzzzzsalespick01
"""
import json
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsaleshand01"
down_revision = "zzzzzzzzzsalespick01"
branch_labels = None
depends_on = None

STREAMS = ("Air Import", "Air Export", "Sea Import", "Sea Export")


def _streams(raw) -> list:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            raw = {}
    if isinstance(raw, list):
        return [s for s in STREAMS if s in raw]
    return [s for s in STREAMS if (raw or {}).get(s)]


def _loose(key: str) -> str:
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in (key or "").split() if w not in ("india", "pvt", "ltd")]
    return " ".join(words)


def upgrade() -> None:
    op.add_column("sales_customers", sa.Column("handed_over_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sales_customers", sa.Column("erp", sa.String(100), nullable=False, server_default=""))
    op.add_column("sales_customers", sa.Column("jobs_month", sa.Integer(), nullable=True))
    op.add_column("sales_customers", sa.Column("setup_contact", sa.String(255), nullable=False, server_default=""))
    op.add_column("sales_customers", sa.Column("setup_phone", sa.String(50), nullable=False, server_default=""))
    op.add_column("sales_customers", sa.Column("support_item_id", sa.String(36), nullable=True))

    bind = op.get_bind()
    have_keys = {_loose(r[0]) for r in bind.execute(sa.text(
        "SELECT l.company_key FROM sales_customers c JOIN sales_leads l ON l.id = c.lead_id WHERE l.company_key <> ''"))}
    rows = bind.execute(sa.text(
        "SELECT l.id, l.company, l.company_key, l.contact_name, l.phone, l.city, l.streams, l.erp, l.jobs_month, "
        "l.owner_id, l.owner_name, l.stage_at, l.updated_at FROM sales_leads l "
        "WHERE l.stage = 'implementation_pending' "
        "AND NOT EXISTS (SELECT 1 FROM sales_customers c WHERE c.lead_id = l.id) ORDER BY l.created_at")).fetchall()
    now = datetime.now(timezone.utc)
    as_json = "CAST(:streams AS json)" if bind.dialect.name == "postgresql" else ":streams"
    for r in rows:
        if r.company_key and _loose(r.company_key) in have_keys:
            continue                                   # that company is already a customer (another lead)
        at = r.stage_at or r.updated_at or now
        bind.execute(sa.text(
            "INSERT INTO sales_customers (id, lead_id, company, contact_name, city, streams, plan, platform_fee, price_page, "
            "est_revenue, start_date, salesperson_id, salesperson_name, won_at, handover_notes, onboarding, tenant_id, "
            "created_by_name, handed_over_at, erp, jobs_month, setup_contact, setup_phone, created_at, updated_at) VALUES "
            f"(:id, :lead_id, :company, :contact, :city, {as_json}, '', 0, 0, 0, NULL, :sp_id, :sp_name, :at, :notes, "
            "'not_started', NULL, 'Hand-over added (22 Dec 2026)', :at, :erp, :jobs, :contact, :phone, :now, :now)"),
            {"id": str(uuid.uuid4()), "lead_id": r.id, "company": r.company, "contact": r.contact_name or "", "city": r.city or "",
             "streams": json.dumps(_streams(r.streams)), "sp_id": r.owner_id, "sp_name": r.owner_name or "", "at": at,
             "notes": "Was at Implementation Pending before the hand-over form existed - fill in the deal.",
             "erp": (r.erp or "")[:100], "jobs": r.jobs_month, "phone": (r.phone or "")[:50], "now": now})
        if r.company_key:
            have_keys.add(_loose(r.company_key))


def downgrade() -> None:
    for col in ("support_item_id", "setup_phone", "setup_contact", "jobs_month", "erp", "handed_over_at"):
        op.drop_column("sales_customers", col)
