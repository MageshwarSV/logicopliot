"""Tenant-level importer / exporter master: tenants.party_master_scope + a tenant owner on
custom_field_reference_values (owner_tenant_id, party_kind).

Existing rows are not touched: every one keeps its custom_field_id / mark_id owner, and every
tenant starts on "template" (today's behaviour). Only a tenant switched to "tenant" reads and
writes the new tenant-owned rows (app/core/party_master.py).

Revision ID: zzzzzzzzzparty01
Revises: zzzzzzzzzexpense01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzparty01"
down_revision = "zzzzzzzzzexpense01"
branch_labels = None
depends_on = None

T = "custom_field_reference_values"


def upgrade() -> None:
    op.add_column("tenants", sa.Column("party_master_scope", sa.String(10), nullable=False,
                                       server_default="template"))
    op.add_column(T, sa.Column("owner_tenant_id", sa.String(36),
                               sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True))
    op.add_column(T, sa.Column("party_kind", sa.String(10), nullable=True))
    op.create_index("ix_custom_field_reference_values_owner_tenant_id", T, ["owner_tenant_id"])
    # About a million rows on production. The check is a plain column test (seconds), but it runs
    # inside this migration's transaction, so the table is locked for those seconds: deploy at a
    # quiet time.
    op.drop_constraint("ck_custom_field_reference_values_one_owner", T, type_="check")
    op.execute(
        f"ALTER TABLE {T} ADD CONSTRAINT ck_custom_field_reference_values_one_owner CHECK ("
        "(custom_field_id IS NOT NULL AND mark_id IS NULL AND owner_tenant_id IS NULL) OR "
        "(custom_field_id IS NULL AND mark_id IS NOT NULL AND owner_tenant_id IS NULL) OR "
        "(custom_field_id IS NULL AND mark_id IS NULL AND owner_tenant_id IS NOT NULL AND party_kind IS NOT NULL)"
        ") NOT VALID"
    )
    op.execute(f"ALTER TABLE {T} VALIDATE CONSTRAINT ck_custom_field_reference_values_one_owner")
    op.create_index(
        "uq_custom_field_reference_values_tenant_key", T,
        ["owner_tenant_id", "party_kind", "match_value_1", "match_value_2", "match_value_3", "match_value_4"],
        unique=True, postgresql_where=sa.text("owner_tenant_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_custom_field_reference_values_tenant_key", table_name=T)
    op.execute(f"DELETE FROM {T} WHERE owner_tenant_id IS NOT NULL")
    op.drop_constraint("ck_custom_field_reference_values_one_owner", T, type_="check")
    op.create_check_constraint(
        "ck_custom_field_reference_values_one_owner", T,
        "(custom_field_id IS NOT NULL AND mark_id IS NULL) OR (custom_field_id IS NULL AND mark_id IS NOT NULL)",
    )
    op.drop_index("ix_custom_field_reference_values_owner_tenant_id", table_name=T)
    op.drop_column(T, "party_kind")
    op.drop_column(T, "owner_tenant_id")
    op.drop_column("tenants", "party_master_scope")
