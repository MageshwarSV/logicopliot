"""A paused skill's proposed fix (skill_rules.proposal) and the mailbox Skills notices are sent
from, set in Skill Studio (system_settings.notify_smtp + its encrypted password).

Revision ID: z4skillfix01
Revises: z3skillseen01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z4skillfix01"
down_revision = "z3skillseen01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("proposal", sa.JSON(), nullable=True))
    op.add_column("system_settings", sa.Column("notify_smtp", sa.JSON(), nullable=True))
    op.add_column("system_settings", sa.Column("notify_smtp_password_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "notify_smtp_password_encrypted")
    op.drop_column("system_settings", "notify_smtp")
    op.drop_column("skill_rules", "proposal")
