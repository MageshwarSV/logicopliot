"""combined descriptions: who saved each format last (the Settings > Combined Descriptions list)

Revision ID: zzzzzzzzzcombdesc01
Revises: zzzzzzzzzfixval02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzcombdesc01"
down_revision = "zzzzzzzzzfixval02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("composite_field_consignee_defaults",
                  sa.Column("updated_by_name", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("composite_field_consignee_defaults", "updated_by_name")
