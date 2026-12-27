"""OpenAI credit: the balance a person typed and the top-ups after it

Revision ID: zzzzzzzzzzaicredit01
Revises: zzzzzzzzzzbrain04
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzaicredit01"
down_revision = "zzzzzzzzzzbrain04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "openai_credits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("amount_usd", sa.Float(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("day_spent_usd", sa.Float(), nullable=False),
        sa.Column("by_name", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("openai_credits")
