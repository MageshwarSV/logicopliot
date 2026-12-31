"""auto_number_series + auto_number_issues: a field gets the customer's own next number (off until switched on)

Two new tables; nothing existing is touched.

Revision ID: zzzzzzzzzzzzzzzzzzzzzzzzautono01
Revises: zzzzzzzzzzzzzzzzzzzzzzzintfrom01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzzzzzzzautono01"
down_revision = "zzzzzzzzzzzzzzzzzzzzzzzintfrom01"
branch_labels = None
depends_on = None


def _stamps() -> list[sa.Column]:
    return [sa.Column(c, sa.DateTime(timezone=True), nullable=False) for c in ("created_at", "updated_at")]


def upgrade() -> None:
    op.create_table(
        "auto_number_series",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("group_id", sa.String(36), sa.ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_label", sa.String(100), nullable=False),
        sa.Column("by_label", sa.String(100), nullable=False, server_default=""),
        sa.Column("by_value", sa.String(150), nullable=False, server_default=""),
        sa.Column("prefix", sa.String(20), nullable=False, server_default=""),
        sa.Column("pad_width", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("only_when_empty", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        *_stamps(),
    )
    op.create_index("ix_auto_number_series_tenant_id", "auto_number_series", ["tenant_id"])
    op.create_index("ix_auto_number_series_group_id", "auto_number_series", ["group_id"])
    op.create_table(
        "auto_number_issues",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("series_id", sa.String(36), sa.ForeignKey("auto_number_series.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(60), nullable=False, server_default=""),
        *_stamps(),
        sa.UniqueConstraint("series_id", "job_id", name="uq_auto_number_job"),
        sa.UniqueConstraint("series_id", "number", name="uq_auto_number_no"),
    )
    op.create_index("ix_auto_number_issues_series_id", "auto_number_issues", ["series_id"])
    op.create_index("ix_auto_number_issues_job_id", "auto_number_issues", ["job_id"])


def downgrade() -> None:
    op.drop_table("auto_number_issues")
    op.drop_table("auto_number_series")
