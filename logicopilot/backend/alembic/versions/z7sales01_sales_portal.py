"""Sales portal: the `sales` role (no tenant, like support) and the sales_leads /
sales_activities / sales_appointments tables.

Revision ID: z7sales01
Revises: z5skilltext01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z7sales01"
down_revision = "z5skilltext01"
branch_labels = None
depends_on = None

# Spelled out, not imported: a migration describes the schema as it was at this point.
OLD_ROLES = ("super_admin", "tenant_admin", "operator", "admin", "gk2", "manager", "saas_finance", "app_manager", "support")
NEW_ROLES = OLD_ROLES + ("sales",)
OLD_CROSS = ("super_admin", "admin", "saas_finance", "support")
NEW_CROSS = OLD_CROSS + ("sales",)


def _swap(roles: tuple[str, ...], cross: tuple[str, ...]) -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("ck_users_role_valid", type_="check")
        batch.create_check_constraint("ck_users_role_valid", sa.text(f"role IN {roles}"))
        batch.drop_constraint("ck_users_tenant_scope", type_="check")
        batch.create_check_constraint(
            "ck_users_tenant_scope",
            sa.text(f"(role IN {cross} AND tenant_id IS NULL) OR "
                    f"(role NOT IN {cross} AND tenant_id IS NOT NULL)"),
        )


def _ts():
    return [sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    _swap(NEW_ROLES, NEW_CROSS)
    op.create_table(
        "sales_leads", *_ts(),
        sa.Column("company", sa.String(255), nullable=False),
        sa.Column("company_key", sa.String(255), nullable=False, server_default=""),
        sa.Column("cb_license", sa.String(100), nullable=False, server_default=""),
        sa.Column("city", sa.String(100), nullable=False, server_default="Chennai"),
        sa.Column("area", sa.String(255), nullable=False, server_default=""),
        sa.Column("address", sa.Text(), nullable=False, server_default=""),
        sa.Column("phone", sa.String(50), nullable=False, server_default=""),
        sa.Column("phone_key", sa.String(20), nullable=False, server_default=""),
        sa.Column("alt_phone", sa.String(50), nullable=False, server_default=""),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("website", sa.String(255), nullable=False, server_default=""),
        sa.Column("contact_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("contact_role", sa.String(100), nullable=False, server_default=""),
        sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("source_ref", sa.String(500), nullable=False, server_default=""),
        sa.Column("stage", sa.String(20), nullable=False, server_default="new"),
        sa.Column("owner_id", sa.String(36), nullable=True),
        sa.Column("owner_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("streams", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("erp", sa.String(100), nullable=False, server_default=""),
        sa.Column("data_entry_staff", sa.Integer(), nullable=True),
        sa.Column("decision_maker", sa.String(255), nullable=False, server_default=""),
        sa.Column("interest", sa.String(10), nullable=False, server_default=""),
        sa.Column("next_action_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_action_note", sa.String(500), nullable=False, server_default=""),
        sa.Column("lost_reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("do_not_call", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
    )
    for c in ("company_key", "phone_key", "stage", "owner_id", "next_action_at"):
        op.create_index(f"ix_sales_leads_{c}", "sales_leads", [c])
    op.create_table(
        "sales_activities", *_ts(),
        sa.Column("lead_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("by_id", sa.String(36), nullable=True),
        sa.Column("by_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_sales_activities_lead_id", "sales_activities", ["lead_id"])
    op.create_index("ix_sales_activities_by_id", "sales_activities", ["by_id"])
    op.create_table(
        "sales_appointments", *_ts(),
        sa.Column("lead_id", sa.String(36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("place", sa.String(500), nullable=False, server_default=""),
        sa.Column("with_id", sa.String(36), nullable=True),
        sa.Column("with_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("booked_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("outcome_note", sa.Text(), nullable=False, server_default=""),
    )
    for c in ("lead_id", "at", "with_id"):
        op.create_index(f"ix_sales_appointments_{c}", "sales_appointments", [c])


def downgrade() -> None:
    op.drop_table("sales_appointments")
    op.drop_table("sales_activities")
    op.drop_table("sales_leads")
    op.execute("DELETE FROM users WHERE role = 'sales'")       # owns nothing outside the sales tables
    _swap(OLD_ROLES, OLD_CROSS)
