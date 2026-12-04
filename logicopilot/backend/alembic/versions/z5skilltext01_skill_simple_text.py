"""Plain wording for every skill, written by the AI (skill_rules.simple_text) - display only.

Revision ID: z5skilltext01
Revises: z4skillfix01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z5skilltext01"
down_revision = "z4skillfix01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("simple_text", sa.JSON(), nullable=True))
    op.add_column("system_settings", sa.Column("builtin_skill_text", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "builtin_skill_text")
    op.drop_column("skill_rules", "simple_text")
