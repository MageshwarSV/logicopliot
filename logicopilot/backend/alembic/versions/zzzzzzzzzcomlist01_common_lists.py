"""Common lists: port, customs house, unit, currency ... codes once for the whole platform.

Two new tables only; nothing existing is touched.

Revision ID: zzzzzzzzzcomlist01
Revises: zzzzzzzzzsalesonb01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzcomlist01"
down_revision = "zzzzzzzzzsalesonb01"
branch_labels = None
depends_on = None


def _base() -> list:
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("list_key", sa.String(40), nullable=False, index=True),
    ]


def upgrade() -> None:
    op.create_table(
        "common_list_items", *_base(),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=False, server_default=""),
        sa.Column("extra", sa.String(255), nullable=False, server_default=""),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.Column("source", sa.String(255), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("list_key", "code", "name", "extra", "note", name="uq_common_list_items_row"),
    )
    op.create_table(
        "common_list_changes", *_base(),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("changed_by", sa.String(255), nullable=True),
        *[sa.Column(c, sa.Integer(), nullable=False, server_default="0")
          for c in ("total", "added", "changed", "deactivated", "reactivated", "skipped")],
    )


def downgrade() -> None:
    op.drop_table("common_list_changes")
    op.drop_table("common_list_items")
