"""Combined Description formats saved per ERP branch too ("" = all branches)

Revision ID: zwcdbr01
Revises: zvtblrun01 (production: mail table runs)
"""
import sqlalchemy as sa
from alembic import op

revision = "zwcdbr01"
down_revision = "zvtblrun01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Every format saved so far gets "" = All branches, so it keeps applying exactly as before.
    op.add_column("composite_field_consignee_defaults",
                  sa.Column("branch_key", sa.String(255), nullable=False, server_default=""))
    op.drop_constraint("uq_composite_consignee_default", "composite_field_consignee_defaults", type_="unique")
    op.create_unique_constraint("uq_composite_consignee_default", "composite_field_consignee_defaults",
                                ["custom_field_id", "consignee_key", "branch_key"])


def downgrade() -> None:
    op.execute("DELETE FROM composite_field_consignee_defaults WHERE branch_key <> ''")
    op.drop_constraint("uq_composite_consignee_default", "composite_field_consignee_defaults", type_="unique")
    op.create_unique_constraint("uq_composite_consignee_default", "composite_field_consignee_defaults",
                                ["custom_field_id", "consignee_key"])
    op.drop_column("composite_field_consignee_defaults", "branch_key")
