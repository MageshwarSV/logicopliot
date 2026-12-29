"""igm_containers: the IGM and the container numbers of a DSR job, found on ICEGATE by its MBL.

Revision ID: zzzzzzzzzzzzigmcntr01
Revises: zzzzzzzzzzzcntrplace01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzigmcntr01"
down_revision = "zzzzzzzzzzzcntrplace01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "igm_containers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("mbl_no", sa.String(40), nullable=False),
        sa.Column("hbl_no", sa.String(40), nullable=False, server_default=""),
        sa.Column("containers", sa.JSON(), nullable=False),
        sa.Column("igm_no", sa.String(20), nullable=False, server_default=""),
        sa.Column("igm_date", sa.Date(), nullable=True),
        sa.Column("inward_date", sa.Date(), nullable=True),
        sa.Column("looked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("tries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "mbl_no", "hbl_no", name="uq_igm_container"),
    )
    op.create_index("ix_igm_containers_tenant_id", "igm_containers", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("igm_containers")
