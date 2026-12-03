"""Skill Studio: each skill has its own Active / Off switch. Off = the skill is neither applied nor
checked on jobs, whatever its status and the customer's switches. Starts Active (as before).

Revision ID: x1skillon01
Revises: w1learnsched01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "x1skillon01"
down_revision = "w1learnsched01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("skill_rules", "active")
