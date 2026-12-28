"""Freight certificate rule: importers that keep the carrier document's freight (a template list, empty).

Revision ID: zzzzzzzzzzawbcharges03
Revises: zzzzzzzzzzfvscond01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzawbcharges03"
down_revision = "zzzzzzzzzzfvscond01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("charges_certificate_exempt_importers", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("template_groups", "charges_certificate_exempt_importers")
