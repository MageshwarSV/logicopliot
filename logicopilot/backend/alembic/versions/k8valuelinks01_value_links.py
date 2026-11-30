"""Add field_marks.value_links and custom_fields.value_links - when a field is saved on the job
screen, set another field on the same product line (e.g. Scheme Code 99 -> NFEI Category FTS).

Additive, nullable - every existing field has no links and behaves exactly as before.

Revision ID: k8valuelinks01
Revises: k7docketformat01
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "k8valuelinks01"
down_revision = "k7docketformat01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("field_marks", "custom_fields"):
        op.add_column(table, sa.Column("value_links", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in ("field_marks", "custom_fields"):
        op.drop_column(table, "value_links")
