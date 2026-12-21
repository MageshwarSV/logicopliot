"""Sales lead people + Pitch links (2026-12-22): sales_contacts, sales_leads.branches, sales_erps.demo_url /
brochure_url.

Backfill (safe on production data, nothing changed on the lead): each lead's main contact (contact_name, with
its designation, mobile and email) becomes its first person; a decision_maker with another name becomes a
second person marked decision maker (the main one is marked when the names match).

Revision ID: zzzzzzzzzsalescontact01
Revises: zzzzzzzzzsalesstep01
"""
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalescontact01"
down_revision = "zzzzzzzzzsalesstep01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_contacts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("lead_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("role", sa.String(100), nullable=False, server_default=""),
        sa.Column("phone", sa.String(50), nullable=False, server_default=""),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("is_decision_maker", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("added_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sales_contacts_lead_id", "sales_contacts", ["lead_id"])
    op.add_column("sales_leads", sa.Column("branches", sa.Integer(), nullable=True))
    op.add_column("sales_erps", sa.Column("demo_url", sa.String(500), nullable=False, server_default=""))
    op.add_column("sales_erps", sa.Column("brochure_url", sa.String(500), nullable=False, server_default=""))

    bind = op.get_bind()
    contacts = sa.table("sales_contacts", *(sa.column(c) for c in (
        "id", "lead_id", "name", "role", "phone", "email", "is_decision_maker", "added_by_name", "created_at", "updated_at")))
    now = datetime.now(timezone.utc)
    rows = []
    for lead_id, name, role, phone, email, dm in bind.execute(sa.text(
            "SELECT id, contact_name, contact_role, phone, email, decision_maker FROM sales_leads")).fetchall():
        name, dm = (name or "").strip(), (dm or "").strip()
        if name:
            rows.append({"id": str(uuid.uuid4()), "lead_id": lead_id, "name": name[:255], "role": (role or "")[:100],
                         "phone": (phone or "")[:50], "email": (email or "")[:255],
                         "is_decision_maker": bool(dm) and dm.lower() == name.lower(), "added_by_name": "",
                         "created_at": now, "updated_at": now})
        if dm and dm.lower() != name.lower():
            rows.append({"id": str(uuid.uuid4()), "lead_id": lead_id, "name": dm[:255], "role": "", "phone": "", "email": "",
                         "is_decision_maker": True, "added_by_name": "", "created_at": now, "updated_at": now})
    if rows:
        op.bulk_insert(contacts, rows)


def downgrade() -> None:
    op.drop_column("sales_erps", "brochure_url")
    op.drop_column("sales_erps", "demo_url")
    op.drop_column("sales_leads", "branches")
    op.drop_index("ix_sales_contacts_lead_id", table_name="sales_contacts")
    op.drop_table("sales_contacts")
