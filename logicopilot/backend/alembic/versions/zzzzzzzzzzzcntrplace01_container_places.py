"""container_places: port in / out and the CFS of a DSR job's containers, from the LDB site.

Revision ID: zzzzzzzzzzzcntrplace01
Revises: zzzzzzzzzzdsrmany01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzcntrplace01"
down_revision = "zzzzzzzzzzdsrmany01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    when = lambda n: sa.Column(n, sa.DateTime(timezone=True), nullable=True)  # noqa: E731
    op.create_table(
        "container_places",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("container_no", sa.String(11), nullable=False),
        sa.Column("dpd", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cfs_name", sa.String(255), nullable=False, server_default=""),
        when("port_in_at"), when("port_out_at"), when("cfs_in_at"), when("looked_at"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("tries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "container_no", name="uq_container_place"),
    )
    op.create_index("ix_container_places_tenant_id", "container_places", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("container_places")
