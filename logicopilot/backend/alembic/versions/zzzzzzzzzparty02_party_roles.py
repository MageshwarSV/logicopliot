"""Party roles on tenant-owned importer master rows: custom_field_reference_values.party_roles.

Nullable, no default: every existing row stays as it is (None = no roles = read on every
template). Only tenant-owned rows (party_master_scope = "tenant") ever get roles.

Revision ID: zzzzzzzzzparty02
Revises: zzzzzzzzzparty01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzparty02"
down_revision = "zzzzzzzzzparty01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("custom_field_reference_values", sa.Column("party_roles", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("custom_field_reference_values", "party_roles")
