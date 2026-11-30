"""Templates: docket_format - which paper docket a template's jobs print (None = no docket).

Revision ID: k7docketformat01
Revises: k6autoerpitems01
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "k7docketformat01"
down_revision = "k6autoerpitems01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("docket_format", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("template_groups", "docket_format")
