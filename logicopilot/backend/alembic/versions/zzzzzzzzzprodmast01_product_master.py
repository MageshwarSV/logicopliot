"""product master, phase 1: new tables only (duty types, notifications, products, duty treatments,
extra fields, output mappings, the per-Shipment-Type switch, change history).

Additive: no existing table is altered. Nothing on a job reads these until a Shipment Type is switched
On (app/models/product_master.py).

Revision ID: zzzzzzzzzprodmast01
Revises: zzzzzzzzzcombdesc01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodmast01"
down_revision = "zzzzzzzzzcombdesc01"
branch_labels = None
depends_on = None


def _base():
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _s(name, n=255, default=""):
    return sa.Column(name, sa.String(n), nullable=False, server_default=default)


def _t(name):
    return sa.Column(name, sa.Text(), nullable=False, server_default="")


def upgrade() -> None:
    op.create_table(
        "duty_types", *_base(),
        sa.Column("code", sa.String(40), nullable=False),
        _s("name", 150), _t("description"),
        sa.Column("parts", sa.JSON(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_duty_types_code", "duty_types", ["code"], unique=True)

    op.create_table(
        "duty_notifications", *_base(),
        sa.Column("number", sa.String(40), nullable=False),
        sa.Column("number_key", sa.String(40), nullable=False),
        _s("issued_by", 100), _t("title"),
        sa.Column("duty_types", sa.JSON(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("replaced_by_id", sa.String(36), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        _t("note"),
    )
    op.create_index("ix_duty_notifications_number", "duty_notifications", ["number"])
    op.create_index("ix_duty_notifications_number_key", "duty_notifications", ["number_key"])

    op.create_table(
        "products", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        _s("part_code"), _s("part_key"), _t("description"), _t("description_key"),
        _s("cth", 8), _t("general_description"), _t("end_use"),
        _s("importer"), _s("importer_key"),
        sa.Column("extra", sa.JSON(), nullable=False),
        _s("status", 10, "active"),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        _s("source", 20), _s("source_ref"), _s("created_by_name"), _s("updated_by_name"),
    )
    for col in ("tenant_id", "part_key", "cth", "importer_key"):
        op.create_index(f"ix_products_{col}", "products", [col])

    op.create_table(
        "product_duty_treatments", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("product_id", sa.String(36), nullable=False),
        sa.Column("duty_type", sa.String(40), nullable=False),
        _s("notification", 40), _s("serial", 40), _s("flag", 40), _s("treatment_type", 40),
        _s("importer_key"), _s("origin_country", 60),
        sa.Column("group_id", sa.String(36), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        _s("status", 10, "active"),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        _s("source", 20), _s("source_ref"), _s("created_by_name"), _s("updated_by_name"),
    )
    for col in ("tenant_id", "product_id", "duty_type"):
        op.create_index(f"ix_product_duty_treatments_{col}", "product_duty_treatments", [col])

    op.create_table(
        "product_extra_fields", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        _s("label", 150), _s("field_type", 20, "text"),
        sa.Column("check", sa.JSON(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("tenant_id", "key", name="uq_product_extra_fields_tenant_key"),
    )
    op.create_index("ix_product_extra_fields_tenant_id", "product_extra_fields", ["tenant_id"])

    op.create_table(
        "product_output_mappings", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("duty_type", sa.String(40), nullable=False),
        sa.Column("part", sa.String(20), nullable=False),
        _s("excel_sheet", 100),
        sa.Column("excel_column", sa.String(150), nullable=False),
        sa.UniqueConstraint("group_id", "duty_type", "part", name="uq_product_output_mappings_slot"),
    )
    op.create_index("ix_product_output_mappings_tenant_id", "product_output_mappings", ["tenant_id"])
    op.create_index("ix_product_output_mappings_group_id", "product_output_mappings", ["group_id"])

    op.create_table(
        "product_master_switches", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=False),
        _s("mode", 10, "off"), _s("changed_by_name"),
        sa.UniqueConstraint("tenant_id", "group_id", name="uq_product_master_switches_group"),
    )
    op.create_index("ix_product_master_switches_tenant_id", "product_master_switches", ["tenant_id"])
    op.create_index("ix_product_master_switches_group_id", "product_master_switches", ["group_id"])

    op.create_table(
        "product_master_changes", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("entity", sa.String(20), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        _s("review", 10),
        sa.Column("job_id", sa.String(36), nullable=True),
        _s("by_name"), _s("by_role", 30), _s("reviewed_by_name"), _t("note"),
    )
    for col in ("tenant_id", "entity_id", "review"):
        op.create_index(f"ix_product_master_changes_{col}", "product_master_changes", [col])


def downgrade() -> None:
    for table in ("product_master_changes", "product_master_switches", "product_output_mappings",
                  "product_extra_fields", "product_duty_treatments", "products",
                  "duty_notifications", "duty_types"):
        op.drop_table(table)
