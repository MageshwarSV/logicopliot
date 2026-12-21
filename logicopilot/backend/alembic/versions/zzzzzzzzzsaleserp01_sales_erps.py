"""Sales ERP list (sales_erps) + each lead's erp_id / erp_fit - app/core/sales_erp.py.

Seeds Live IMPEX (ready; also called Logi-Sys / Logi-Sys Pro / LiveImpex / Softlink, reference 4S) and
eRoyal Impex (coming, reference 5WAY), then files every lead's typed ERP under the list by name or alias.
A match tidies the text to the ERP's name; no match keeps the text as typed (fit "other"); blank =
"unknown". Safe to run again: the seed rows are added only when missing.

Revision ID: zzzzzzzzzsaleserp01
Revises: zzzzzzzzzpartystd01
"""
import json
import re
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsaleserp01"
down_revision = "zzzzzzzzzpartystd01"
branch_labels = None
depends_on = None

SEED = [
    {"name": "Live IMPEX", "aliases": ["Logi-Sys", "Logi-Sys Pro", "LiveImpex", "Softlink", "Live Impex Softlink"],
     "fit": "ready", "reference_customer": "4S Logistic Solutions", "golive_days": 7, "sort_order": 1,
     "pitch": "We already file into Live IMPEX for 4S Logistic Solutions - no change to your ERP.\n"
              "Live in about 1 week after we get your documents.\n"
              "Invoice, packing list and BL become the ERP job, checked by your team before it is saved."},
    {"name": "eRoyal Impex", "aliases": ["eRoyal", "E-Royal", "E Royal Impex"],
     "fit": "coming", "reference_customer": "5WAY Logistics", "golive_days": 25, "sort_order": 2,
     "pitch": "5WAY is going live on eRoyal Impex now.\nLive in about 3-4 weeks after we get your documents."},
]


def _key(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def _keys(t):
    out = [_key(t)]
    m = re.match(r"^(.*?)\((.*)\)\s*$", t or "")
    if m:
        out += [_key(m.group(1)), _key(m.group(2))]
    return [k for k in out if k]


def upgrade() -> None:
    op.create_table(
        "sales_erps",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("fit", sa.String(10), nullable=False, server_default="other"),
        sa.Column("pitch", sa.Text(), nullable=False, server_default=""),
        sa.Column("reference_customer", sa.String(255), nullable=False, server_default=""),
        sa.Column("golive_days", sa.Integer(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("sales_leads", sa.Column("erp_id", sa.String(36), nullable=True))
    op.add_column("sales_leads", sa.Column("erp_fit", sa.String(10), nullable=False, server_default="unknown"))
    op.create_index("ix_sales_leads_erp_id", "sales_leads", ["erp_id"])
    op.create_index("ix_sales_leads_erp_fit", "sales_leads", ["erp_fit"])

    bind = op.get_bind()
    now = datetime.now(timezone.utc)
    have = {r[0] for r in bind.execute(sa.text("SELECT name FROM sales_erps"))}
    for s in SEED:
        if s["name"] in have:
            continue
        bind.execute(sa.text(
            "INSERT INTO sales_erps (id, name, aliases, fit, pitch, reference_customer, golive_days, sort_order, "
            "updated_by_name, created_at, updated_at) VALUES (:id, :name, :aliases, :fit, :pitch, :ref, :days, :sort, "
            "'Cargora', :now, :now)"),
            {"id": str(uuid.uuid4()), "name": s["name"], "aliases": json.dumps(s["aliases"]), "fit": s["fit"],
             "pitch": s["pitch"], "ref": s["reference_customer"], "days": s["golive_days"], "sort": s["sort_order"], "now": now})

    erps = []
    for eid, name, aliases, fit in bind.execute(sa.text("SELECT id, name, aliases, fit FROM sales_erps ORDER BY sort_order, name")):
        al = aliases if isinstance(aliases, list) else json.loads(aliases or "[]")
        erps.append((eid, name, fit, {_key(name), *(_key(a) for a in al)}))
    for lid, erp in bind.execute(sa.text("SELECT id, erp FROM sales_leads")).fetchall():
        text = (erp or "").strip()
        if not text:
            bind.execute(sa.text("UPDATE sales_leads SET erp_id = NULL, erp_fit = 'unknown' WHERE id = :id"), {"id": lid})
            continue
        hit = next((e for e in erps if any(k in e[3] for k in _keys(text))), None)
        if hit is None:
            bind.execute(sa.text("UPDATE sales_leads SET erp_id = NULL, erp_fit = 'other' WHERE id = :id"), {"id": lid})
        else:
            bind.execute(sa.text("UPDATE sales_leads SET erp = :name, erp_id = :eid, erp_fit = :fit WHERE id = :id"),
                         {"name": hit[1], "eid": hit[0], "fit": hit[2], "id": lid})


def downgrade() -> None:
    op.drop_index("ix_sales_leads_erp_fit", table_name="sales_leads")
    op.drop_index("ix_sales_leads_erp_id", table_name="sales_leads")
    op.drop_column("sales_leads", "erp_fit")
    op.drop_column("sales_leads", "erp_id")
    op.drop_table("sales_erps")
