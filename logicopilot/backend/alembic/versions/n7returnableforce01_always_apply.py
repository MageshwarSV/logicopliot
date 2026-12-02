"""Returnable packaging rules: "always use this value", per rule.

A rule filled only a field the invoice left empty. That premise turned out to be wrong in
practice: the crate table prints no country of origin, but the row reader - now that it can
see each crate's material number - copies the GOODS' origin onto the crate line. Nothing on
the page says it, yet the field is not empty, so the customer's own answer never got in.
Which fields a customer wants forced is the customer's call, so it is a per-rule switch.

Defaults to false: the old, cautious behaviour for every rule that already exists.

Revision ID: n7returnableforce01
Revises: n6returnable01
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "n7returnableforce01"
down_revision = "n6returnable01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("returnable_row_defaults",
                  sa.Column("always_apply", sa.Boolean(), nullable=False,
                            server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("returnable_row_defaults", "always_apply")
