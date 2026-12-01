"""Skill rules: the last test run - tested_at and test_result (summary plus one line per job).
Additive, nullable.

Revision ID: n5skilltest01
Revises: n4skilltarget01
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "n5skilltest01"
down_revision = "n4skilltarget01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("tested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("skill_rules", sa.Column("test_result", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("skill_rules", "test_result")
    op.drop_column("skill_rules", "tested_at")
