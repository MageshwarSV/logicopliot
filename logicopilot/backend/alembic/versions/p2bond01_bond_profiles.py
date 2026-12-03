"""Bond document pack: per-customer-and-warehouse profiles, and the per-job typed values.

A warehoused import moves to the importer's private bonded warehouse on three forms whose
constants never change per shipment (bond no, warehouse code and licence, IEC, insurance).
Those live in bond_profiles, keyed on customer AND warehouse because one customer has several.

jobs.bond_state holds the three values that exist nowhere in Cargora - the warehouse Bill of
Entry number and date, the assessable value and the duty - typed once per job, exactly the way
jobs.edocket_state already holds the docket's own choices.

Additive: new table, one nullable column. Nothing existing is touched.

Revision ID: p2bond01
Revises: p1refdoc01
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "p2bond01"
down_revision = "p1refdoc01"
branch_labels = None
depends_on = None

_TEXT = [
    "warehouse_address", "insurance_policy", "space_cert_to", "letterhead_footer",
]
_STR = [
    ("warehouse_code", 60), ("branch_label", 120), ("importer_name", 255),
    ("licence_no", 120), ("licence_date", 40), ("iec_no", 40),
    ("bond_no", 60), ("bond_date", 40), ("bond_section", 20), ("transfer_section", 10),
    ("bond_year", 20), ("cfs_name", 120), ("insurance_valid_to", 40),
    ("space_cert_style", 10), ("cha_name", 255),
]


def upgrade() -> None:
    cols = [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("consignee_key", sa.String(length=255), nullable=False),
    ]
    cols += [sa.Column(n, sa.String(length=ln), nullable=False, server_default="")
             for n, ln in _STR]
    cols += [sa.Column(n, sa.Text(), nullable=False, server_default="") for n in _TEXT]
    cols += [
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "consignee_key", "warehouse_code",
                            name="uq_bond_profiles_customer_warehouse"),
    ]
    op.create_table("bond_profiles", *cols)
    op.create_index("ix_bond_profiles_tenant_id", "bond_profiles", ["tenant_id"])
    op.create_index("ix_bond_profiles_consignee_key", "bond_profiles", ["consignee_key"])
    op.add_column("jobs", sa.Column("bond_state", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "bond_state")
    op.drop_index("ix_bond_profiles_consignee_key", table_name="bond_profiles")
    op.drop_index("ix_bond_profiles_tenant_id", table_name="bond_profiles")
    op.drop_table("bond_profiles")
