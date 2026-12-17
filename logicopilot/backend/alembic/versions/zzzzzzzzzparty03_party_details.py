"""Party details on tenant-owned importer master rows: custom_field_reference_values.details.

The ERP-specific parts of a company branch that some ERPs want in separate columns (eRoyal
Impex: IEC, address lines 1-5, city, state, PIN). Nullable JSON, no default: a metadata-only
change, every existing row stays as it is. Only tenant-owned address rows ever get details.

Revision ID: zzzzzzzzzparty03
Revises: zzzzzzzzzparty02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzparty03"
down_revision = "zzzzzzzzzparty02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("custom_field_reference_values", sa.Column("details", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("custom_field_reference_values", "details")
