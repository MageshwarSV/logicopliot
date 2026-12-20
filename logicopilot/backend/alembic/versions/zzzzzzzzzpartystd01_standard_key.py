"""Party standard: what a template field means (standard_key) - app/core/party_standard.py.

Revision ID: zzzzzzzzzpartystd01
Revises: zzzzzzzzzannounce01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzpartystd01"
down_revision = "zzzzzzzzzannounce01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("custom_fields", sa.Column("standard_key", sa.String(40), nullable=True))
    op.add_column("field_marks", sa.Column("standard_key", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("field_marks", "standard_key")
    op.drop_column("custom_fields", "standard_key")
