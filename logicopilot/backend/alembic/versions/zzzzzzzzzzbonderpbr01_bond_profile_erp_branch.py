"""Bonded warehouse: the importer's ERP branch it is (bond_profiles.erp_branch, empty by default).

ICEGATE's first copy of a BE finds its ERP job by BE number in the ERP job register; that job's importer and its
ERP importer branch ("WH-7", "33", "ORAGADAM - BR-0") say which bonded warehouse's pack gets the BE's values.

Revision ID: zzzzzzzzzzbonderpbr01
Revises: zzzzzzzzzzleobranch01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzbonderpbr01"
down_revision = "zzzzzzzzzzleobranch01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bond_profiles", sa.Column("erp_branch", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("bond_profiles", "erp_branch")
