"""Skill rules: the template a rule is for, the job-screen page (template document or
Additional Details) of a Cargora rule, and the ERP screen of an ERP rule. Additive.

Revision ID: n4skilltarget01
Revises: n3skillexample01
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "n4skilltarget01"
down_revision = "n3skillexample01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("template_id", sa.String(36), nullable=True))
    op.add_column("skill_rules", sa.Column("page_key", sa.String(64), nullable=False, server_default=""))
    op.add_column("skill_rules", sa.Column("page_name", sa.String(255), nullable=False, server_default=""))
    op.add_column("skill_rules", sa.Column("erp_screen", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    for c in ("erp_screen", "page_name", "page_key", "template_id"):
        op.drop_column("skill_rules", c)
