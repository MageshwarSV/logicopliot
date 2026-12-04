"""Skill Studio: fields that are never a skill ("Not for skills") - e.g. IGM Date / IGM No, filled
later from tracking. Learning never suggests a skill for such a field again, whatever the value.

Revision ID: y1skipfield01
Revises: x1skillon01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "y1skipfield01"
down_revision = "x1skillon01"
branch_labels = None
depends_on = None


def _s(name: str, length: int, **kw) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default="", **kw)


def upgrade() -> None:
    op.create_table(
        "erp_skip_fields",
        sa.Column("id", sa.String(36), primary_key=True),
        _s("tenant_id", 36, index=True), _s("template_id", 36), _s("job_field", 255), _s("standard_field", 100),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        _s("set_by_name", 255),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("erp_skip_fields")
