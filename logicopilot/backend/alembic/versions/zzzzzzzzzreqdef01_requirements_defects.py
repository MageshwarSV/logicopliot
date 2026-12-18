"""Requirements & Defects in Production Support: the `developer` role (no tenant, like sales)
and the support_items / support_item_notes / support_item_files tables.

Revision ID: zzzzzzzzzreqdef01
Revises: zzzzzzzzzdupbill01
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzreqdef01"
down_revision = "zzzzzzzzzdupbill01"
branch_labels = None
depends_on = None

# Spelled out, not imported: a migration describes the schema as it was at this point.
OLD_ROLES = ("super_admin", "tenant_admin", "operator", "admin", "gk2", "manager", "saas_finance", "app_manager",
             "support", "sales")
NEW_ROLES = OLD_ROLES + ("developer",)
OLD_CROSS = ("super_admin", "admin", "saas_finance", "support", "sales")
NEW_CROSS = OLD_CROSS + ("developer",)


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


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    _swap(NEW_ROLES, NEW_CROSS)
    op.create_table(
        "support_items", *_ts(),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="defect"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("details", sa.Text(), nullable=False, server_default=""),
        sa.Column("product", sa.String(100), nullable=False, server_default="Cargora"),
        sa.Column("module", sa.String(100), nullable=False, server_default=""),
        sa.Column("priority", sa.String(20), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("job_ref", sa.String(255), nullable=False, server_default=""),
        _user_fk("assigned_to_id"),
        _user_fk("raised_by_id"),
        sa.Column("raised_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("source", sa.String(20), nullable=False, server_default="form"),
        sa.Column("original_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("fixed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_support_items_number", "support_items", ["number"], unique=True)
    op.create_index("ix_support_items_status", "support_items", ["status"])
    op.create_index("ix_support_items_tenant_id", "support_items", ["tenant_id"])
    op.create_index("ix_support_items_assigned_to_id", "support_items", ["assigned_to_id"])
    op.create_table(
        "support_item_notes", *_ts(),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("support_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="comment"),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        _user_fk("user_id"),
        sa.Column("user_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_support_item_notes_item_id", "support_item_notes", ["item_id"])
    op.create_table(
        "support_item_files", *_ts(),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("support_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False, server_default=""),
        sa.Column("size", sa.Integer(), nullable=False, server_default="0"),
        _user_fk("user_id"),
        sa.Column("user_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_support_item_files_item_id", "support_item_files", ["item_id"])


def downgrade() -> None:
    op.drop_table("support_item_files")
    op.drop_table("support_item_notes")
    op.drop_table("support_items")
    op.execute("DELETE FROM users WHERE role = 'developer'")
    _swap(OLD_ROLES, OLD_CROSS)
