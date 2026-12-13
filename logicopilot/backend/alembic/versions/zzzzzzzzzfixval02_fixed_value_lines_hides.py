"""fixed value skills: item lines (each line's own value kept) and dismissed suggestions

fixed_value_skill_uses gets value_id (the JobFieldValue set - every item line has its own) and
row_index; fixed_value_skill_hides keeps the suggestions a customer said are not skills.

Revision ID: zzzzzzzzzfixval02
Revises: zzzzzzzzzfixval01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzfixval02"
down_revision = "zzzzzzzzzfixval01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fixed_value_skill_uses", sa.Column("value_id", sa.String(36), nullable=True))
    op.add_column("fixed_value_skill_uses", sa.Column("row_index", sa.Integer(), nullable=True))
    op.create_index("ix_fixed_value_skill_uses_value_id", "fixed_value_skill_uses", ["value_id"])
    op.create_table(
        "fixed_value_skill_hides",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("key", sa.String(600), nullable=False),
        sa.Column("by_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_fixed_value_skill_hides_tenant_id", "fixed_value_skill_hides", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_fixed_value_skill_hides_tenant_id", table_name="fixed_value_skill_hides")
    op.drop_table("fixed_value_skill_hides")
    op.drop_index("ix_fixed_value_skill_uses_value_id", table_name="fixed_value_skill_uses")
    op.drop_column("fixed_value_skill_uses", "row_index")
    op.drop_column("fixed_value_skill_uses", "value_id")
