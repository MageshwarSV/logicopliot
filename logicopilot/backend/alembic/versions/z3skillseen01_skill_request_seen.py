"""Skill requests: when the decision was seen (by whoever asked / by the company's Tenant Admins),
so the Skills menu can count decisions not seen yet.

Revision ID: z3skillseen01
Revises: z2skillreq01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z3skillseen01"
down_revision = "z2skillreq01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_requests", sa.Column("seen_by_requester_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("skill_requests", sa.Column("seen_by_company_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("skill_requests", "seen_by_company_at")
    op.drop_column("skill_requests", "seen_by_requester_at")
