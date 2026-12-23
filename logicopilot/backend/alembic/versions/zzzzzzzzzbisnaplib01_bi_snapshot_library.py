"""Cargora BI Snapshots: people as recipients (bi_destinations.kind/role/consent) and the SaaS
Admin's Snapshot Library (bi_library). The existing ERP coverage snapshot is put in the library as
approved for every customer that may use it today, so nothing they have changes.

Revision ID: zzzzzzzzzbisnaplib01
Revises: zzzzzzzzzaddonbill01
"""
import json
import uuid

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzbisnaplib01"
down_revision = "zzzzzzzzzaddonbill01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bi_destinations", sa.Column("kind", sa.String(10), nullable=False, server_default="group"))
    op.add_column("bi_destinations", sa.Column("role", sa.String(60), nullable=False, server_default=""))
    op.add_column("bi_destinations", sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("bi_destinations", sa.Column("consent_by_name", sa.String(255), nullable=False, server_default=""))
    op.add_column("bi_settings", sa.Column("max_people", sa.Integer(), nullable=False, server_default="20"))
    op.create_table(
        "bi_library",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("template_key", sa.String(40), nullable=True, unique=True),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("request", sa.Text(), nullable=False, server_default=""),
        sa.Column("requested_tenant_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="requested"),
        sa.Column("tenant_ids", sa.JSON(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("approved_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT tenant_id, templates FROM bi_settings WHERE whatsapp_allowed")).fetchall()
    keep = []
    for tid, templates in rows:
        if isinstance(templates, str):
            try:
                templates = json.loads(templates)
            except ValueError:
                templates = None
        if not templates or "erp_coverage" in templates:
            keep.append(tid)
    conn.execute(sa.text(
        "INSERT INTO bi_library (id, template_key, name, description, status, tenant_ids, created_by_name, "
        "approved_by_name, approved_at) VALUES (:id, 'erp_coverage', 'ERP coverage', :d, 'approved', :t, "
        "'Cargora', 'Cargora', now())"),
        {"id": str(uuid.uuid4()), "t": json.dumps(keep),
         "d": "Jobs in the ERP: created by Cargora vs typed by hand, by branch and Shipment Type."})


def downgrade() -> None:
    op.drop_table("bi_library")
    op.drop_column("bi_settings", "max_people")
    for c in ("consent_by_name", "consent_at", "role", "kind"):
        op.drop_column("bi_destinations", c)
