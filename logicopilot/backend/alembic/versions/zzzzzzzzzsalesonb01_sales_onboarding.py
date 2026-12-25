"""Sales > Onboarding: one row per customer being set up.

Revision ID: zzzzzzzzzsalesonb01
Revises: zzzzzzzzzwaremind01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalesonb01"
down_revision = "zzzzzzzzzwaremind01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_onboardings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("company", sa.String(255), nullable=False),
        sa.Column("erp", sa.String(100), nullable=False, server_default=""),
        sa.Column("streams", sa.JSON(), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("nda_signed_on", sa.Date(), nullable=True),
        sa.Column("erp_url", sa.String(1000), nullable=False, server_default=""),
        sa.Column("erp_username", sa.String(255), nullable=False, server_default=""),
        sa.Column("erp_password_encrypted", sa.Text(), nullable=True),
        sa.Column("confirmed", sa.JSON(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("sales_onboardings")
