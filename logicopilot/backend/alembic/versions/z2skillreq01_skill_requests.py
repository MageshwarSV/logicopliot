"""Skill requests: a customer's skill approval, apply on / off, stop, resume and "never a skill"
requests, decided by the SaaS Admin (Skill Studio > Requests).

Revision ID: z2skillreq01
Revises: z1myskills01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z2skillreq01"
down_revision = "z1myskills01"
branch_labels = None
depends_on = None


def _s(name: str, length: int, **kw) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default="", **kw)


def upgrade() -> None:
    op.create_table(
        "skill_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("rule_id", sa.String(36), nullable=True, index=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        _s("stage", 20), sa.Column("status", sa.String(20), nullable=False, server_default="pending", index=True),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("requested_by_id", sa.String(36), nullable=True),
        _s("requested_by_name", 255), _s("requested_role", 30), _s("company_by_name", 255),
        sa.Column("company_at", sa.DateTime(timezone=True), nullable=True),
        _s("decided_by_name", 255),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answer", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("skill_requests")
