"""Skill Studio > Learn & apply: applying skills is switched separately for the two kinds of skill -
tenants.skills_apply_enabled now means CREATED skills (taught by a person) and the new
tenants.skills_apply_learned_enabled means CARGORA-LEARNED skills (suggested from ERP corrections,
then approved). Both start OFF.

Revision ID: v1applykind01
Revises: u1learnsw01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "v1applykind01"
down_revision = "u1learnsw01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("skills_apply_learned_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tenants", "skills_apply_learned_enabled")
