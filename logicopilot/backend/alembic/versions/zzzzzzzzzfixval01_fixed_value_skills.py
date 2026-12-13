"""fixed_value_skills (+ changes, uses): "for these jobs, this field is always this value"

Set by a Tenant Admin or Manager in Master Data > Fixed value skills, live once approved, then given
the final approval by the SaaS Admin. Applied to a job's field after extraction and when its ERP Excel
is built, or to an Excel-only column (app/core/fixed_value_skills.py).

Revision ID: zzzzzzzzzfixval01
Revises: zzzzzzzzzchklat01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzfixval01"
down_revision = "zzzzzzexbatt01"  # production: follows production head (main: zzzzzzzzzchklat01)
branch_labels = None
depends_on = None


def _base():
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "fixed_value_skills", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("direction", sa.String(10), nullable=False, server_default=""),
        sa.Column("group_id", sa.String(36), nullable=True),
        sa.Column("branch", sa.String(100), nullable=False, server_default=""),
        sa.Column("client", sa.String(255), nullable=False, server_default=""),
        sa.Column("client_key", sa.String(255), nullable=False, server_default=""),
        sa.Column("target", sa.String(10), nullable=False, server_default="field"),
        sa.Column("field", sa.String(150), nullable=False, server_default=""),
        sa.Column("field_display", sa.String(255), nullable=False, server_default=""),
        sa.Column("excel_sheet", sa.String(100), nullable=False, server_default=""),
        sa.Column("excel_column", sa.String(150), nullable=False, server_default=""),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
        sa.Column("mode", sa.String(10), nullable=False, server_default="always"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(10), nullable=False, server_default="draft"),
        sa.Column("review", sa.String(10), nullable=False, server_default=""),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("approved_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    for col in ("tenant_id", "group_id", "client_key", "status"):
        op.create_index(f"ix_fixed_value_skills_{col}", "fixed_value_skills", [col])
    op.create_table(
        "fixed_value_skill_changes", *_base(),
        sa.Column("skill_id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        sa.Column("by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("by_role", sa.String(30), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("ix_fixed_value_skill_changes_skill_id", "fixed_value_skill_changes", ["skill_id"])
    op.create_index("ix_fixed_value_skill_changes_tenant_id", "fixed_value_skill_changes", ["tenant_id"])
    op.create_table(
        "fixed_value_skill_uses", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("skill_id", sa.String(36), nullable=False),
        sa.Column("target", sa.String(10), nullable=False, server_default="field"),
        sa.Column("field", sa.String(150), nullable=False, server_default=""),
        sa.Column("before_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
    )
    for col in ("tenant_id", "job_id", "skill_id"):
        op.create_index(f"ix_fixed_value_skill_uses_{col}", "fixed_value_skill_uses", [col])


def downgrade() -> None:
    op.drop_table("fixed_value_skill_uses")
    op.drop_table("fixed_value_skill_changes")
    op.drop_table("fixed_value_skills")
