"""Portal menu colours (design system Step 3): system_settings.portal_themes.

Revision ID: zgportalthemes01
Revises: zflivescreens01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "zgportalthemes01"
down_revision = "zflivescreens01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_settings", sa.Column("portal_themes", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "portal_themes")
