"""product master, phase 3: product imports (dump copy / re-sync, uploads with column mapping),
saved column mappings, and products.sources (which files a row is in).

Additive: new tables + one new column on the phase 1 products table (nothing reads it yet).

Revision ID: zzzzzzzzzprodmast02
Revises: zzzzzzzzzprodmast01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodmast02"
down_revision = "zzzzzzzzzprodmast01"
branch_labels = None
depends_on = None


def _base():
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _s(name, n=255, default=""):
    return sa.Column(name, sa.String(n), nullable=False, server_default=default)


def upgrade() -> None:
    op.add_column("products", sa.Column("sources", sa.JSON(), nullable=False, server_default="[]"))
    op.create_table(
        "product_imports", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=True),
        _s("file_name"), _s("stored_path", 500), _s("dump_stamp", 100),
        sa.Column("headers", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("mapping", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("options", sa.JSON(), nullable=False, server_default="{}"),
        _s("status", 10, "reading"),
        sa.Column("counts", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("samples", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        _s("by_name"), _s("applied_by_name"),
    )
    for col in ("tenant_id", "group_id", "status"):
        op.create_index(f"ix_product_imports_{col}", "product_imports", [col])
    op.create_table(
        "product_column_mappings", *_base(),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("headers", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("mapping", sa.JSON(), nullable=False, server_default="{}"),
        _s("by_name"),
        sa.UniqueConstraint("tenant_id", "signature", name="uq_product_column_mappings_sig"),
    )
    op.create_index("ix_product_column_mappings_tenant_id", "product_column_mappings", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("product_column_mappings")
    op.drop_table("product_imports")
    op.drop_column("products", "sources")
