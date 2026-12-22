"""Product Master Shadow mode: product_shadow_lines - per job line, the CTH the template's dump gave
(what the job used) and the CTH the Product Master would have given. Evidence only; no job reads it.

Revision ID: zzzzzzzzzprodshadow01
Revises: zzzzzzzzzpartylist01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodshadow01"
down_revision = "zzzzzzzzzpartylist01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_shadow_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("job_reference", sa.String(40), nullable=False, server_default=""),
        sa.Column("field_label", sa.String(150), nullable=False),
        sa.Column("line_key", sa.String(40), nullable=False),
        sa.Column("part", sa.String(255), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("dump_cth", sa.String(20), nullable=False, server_default=""),
        sa.Column("master_cth", sa.String(20), nullable=False, server_default=""),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("job_id", "field_label", "line_key", name="uq_product_shadow_lines_line"),
    )
    for col in ("tenant_id", "group_id", "job_id", "outcome"):
        op.create_index(f"ix_product_shadow_lines_{col}", "product_shadow_lines", [col])


def downgrade() -> None:
    op.drop_table("product_shadow_lines")
