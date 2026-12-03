"""Self-learning ERP phase 8: erp_work_paths - where in the ERP each screen-only task is done
(screen map screen, tab steps, column -> field links), suggested by Cargora, confirmed by a person.
Read only: nothing in the job flow or the ERP robot uses it.

Revision ID: t1workpath01
Revises: s1skilluse01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "t1workpath01"
down_revision = "s1skilluse01"
branch_labels = None
depends_on = None


def _s(name: str, length: int, **kw) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default="", **kw)


def upgrade() -> None:
    op.create_table(
        "erp_work_paths",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("map_id", sa.String(36), nullable=False, index=True),
        _s("erp_name", 100),
        sa.Column("task_key", sa.String(100), nullable=False),
        _s("task_title", 255), _s("screen_id", 36),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("jobs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="suggested"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        _s("set_by_name", 255),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("map_id", "task_key", name="uq_erp_work_path"),
    )


def downgrade() -> None:
    op.drop_table("erp_work_paths")
