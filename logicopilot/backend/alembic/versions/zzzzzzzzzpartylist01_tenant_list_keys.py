"""Shared party list: room for list keys and for one template's own answer.

Two things a per-template list could hold that the tenant list's one-answer-per-key index refused:
  * ERP Quotation Branch (party_kind "q_branch") is a LIST: one row per branch of a quotation name,
    all under the same key (4S: 17 names with 2-19 branches). Unique now on key + answer.
  * Erp Entry Name (party_kind "q_name") can mean a different customer per Shipment Type (4S:
    EXPEDITORS HONG KONG -> Flextronics on Air Import, Expeditors India on Sea Import). A tenant
    row may now name one template (scope_group_id): that template reads it before the shared row.
Every other kind keeps exactly one answer per key (shared), plus at most one per template.

Only tenant-owned rows (owner_tenant_id) are covered by these indexes; per-template rows are
untouched. Partial indexes over a few thousand rows: seconds.

Revision ID: zzzzzzzzzpartylist01
Revises: zzzzzzzzzincome01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzpartylist01"
down_revision = "zzzzzzzzzincome01"
branch_labels = None
depends_on = None

T = "custom_field_reference_values"
KEY = ["owner_tenant_id", "party_kind", "match_value_1", "match_value_2", "match_value_3", "match_value_4"]


def upgrade() -> None:
    op.add_column(T, sa.Column("scope_group_id", sa.String(36),
                               sa.ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=True))
    op.drop_index("uq_custom_field_reference_values_tenant_key", table_name=T)
    op.create_index(
        "uq_custom_field_reference_values_tenant_key", T, KEY, unique=True,
        postgresql_where=sa.text("owner_tenant_id IS NOT NULL AND scope_group_id IS NULL AND party_kind <> 'q_branch'"),
    )
    op.create_index(
        "uq_custom_field_reference_values_tenant_scoped_key", T, KEY + ["scope_group_id"], unique=True,
        postgresql_where=sa.text("owner_tenant_id IS NOT NULL AND scope_group_id IS NOT NULL AND party_kind <> 'q_branch'"),
    )
    op.create_index(
        "uq_custom_field_reference_values_tenant_list_key", T, KEY + ["resolved_value"], unique=True,
        postgresql_where=sa.text("owner_tenant_id IS NOT NULL AND party_kind = 'q_branch'"),
    )


def downgrade() -> None:
    # Fails if a tenant list already holds a second branch or a template's own answer - remove
    # those rows first (they did not exist before this revision).
    op.drop_index("uq_custom_field_reference_values_tenant_list_key", table_name=T)
    op.drop_index("uq_custom_field_reference_values_tenant_scoped_key", table_name=T)
    op.drop_index("uq_custom_field_reference_values_tenant_key", table_name=T)
    op.create_index("uq_custom_field_reference_values_tenant_key", T, KEY, unique=True,
                    postgresql_where=sa.text("owner_tenant_id IS NOT NULL"))
    op.drop_column(T, "scope_group_id")
