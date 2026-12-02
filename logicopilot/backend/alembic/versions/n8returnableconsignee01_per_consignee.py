"""Returnable packaging rules: per consignee, not just per template.

One template is not one customer: on SIT the Sea import template's jobs carry 11 different
consignees and Air import 28. A rule set per template would put one customer's crate wording
on another customer's declaration.

consignee_key "" keeps the old meaning - every customer of that template - so the rules that
already exist go on working exactly as they did.

Revision ID: n8returnableconsignee01
Revises: n7returnableforce01
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "n8returnableconsignee01"
down_revision = "n7returnableforce01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("returnable_row_defaults",
                  sa.Column("consignee_key", sa.String(length=255), nullable=False,
                            server_default=""))
    op.drop_constraint("uq_returnable_row_defaults_field", "returnable_row_defaults",
                       type_="unique")
    op.create_unique_constraint("uq_returnable_row_defaults_field", "returnable_row_defaults",
                                ["group_id", "consignee_key", "label_name"])


def downgrade() -> None:
    op.drop_constraint("uq_returnable_row_defaults_field", "returnable_row_defaults",
                       type_="unique")
    op.create_unique_constraint("uq_returnable_row_defaults_field", "returnable_row_defaults",
                                ["group_id", "label_name"])
    op.drop_column("returnable_row_defaults", "consignee_key")
