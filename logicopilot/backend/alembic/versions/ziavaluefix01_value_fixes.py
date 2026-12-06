"""Self-healing level 3: value_fixes + value_fix_watches.

Revision ID: ziavaluefix01
Revises: zhfailcode01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "ziavaluefix01"
down_revision = "zhfailcode01"
branch_labels = None
depends_on = None


def _base():
    return [sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    op.create_table(
        "value_fixes", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("field_label", sa.String(100), nullable=False),
        sa.Column("from_value", sa.String(255), nullable=False),
        sa.Column("from_norm", sa.String(255), nullable=False),
        sa.Column("to_value", sa.String(255), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="suggested"),
        sa.Column("source", sa.String(20), nullable=False, server_default="manual_fix"),
        sa.Column("seen_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("example_job_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_value_fixes_tenant_id", "value_fixes", ["tenant_id"])
    op.create_index("ix_value_fixes_group_id", "value_fixes", ["group_id"])
    op.create_index("ix_value_fixes_from_norm", "value_fixes", ["from_norm"])
    op.create_table(
        "value_fix_watches", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("field_value_id", sa.String(36), nullable=False),
        sa.Column("field_label", sa.String(100), nullable=False),
        sa.Column("rejected_value", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_value_fix_watches_tenant_id", "value_fix_watches", ["tenant_id"])
    op.create_index("ix_value_fix_watches_job_id", "value_fix_watches", ["job_id"])


def downgrade() -> None:
    op.drop_table("value_fix_watches")
    op.drop_table("value_fixes")
