"""Add field_marks.show_if and custom_fields.show_if - a field shown on the job screen only when
another field holds one of the listed values ({"field": "Scheme Code", "in": ["19", "21", "RD"]}).

Additive, nullable - every existing field keeps showing exactly as before.

Revision ID: m1showif01
Revises: l1invoiceemail01
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "m1showif01"
down_revision = "l1invoiceemail01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("field_marks", "custom_fields"):
        op.add_column(table, sa.Column("show_if", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in ("field_marks", "custom_fields"):
        op.drop_column(table, "show_if")
