"""Customer tickets (Cargora AI app, step 1): a ticket raised by a customer's own login is marked
from_customer, and a comment our team writes on it is either a reply the customer sees
(to_customer) or an internal note (the default).

Revision ID: zzzzzzzzzcustk01
Revises: zzzzzzzzzreqdef01
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzcustk01"
down_revision = "zzzzzzzzzreqdef01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("support_items", sa.Column("from_customer", sa.Boolean(), nullable=False,
                                             server_default=sa.false()))
    op.create_index("ix_support_items_from_customer_tenant", "support_items", ["from_customer", "tenant_id"])
    op.add_column("support_item_notes", sa.Column("to_customer", sa.Boolean(), nullable=False,
                                                  server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("support_item_notes", "to_customer")
    op.drop_index("ix_support_items_from_customer_tenant", table_name="support_items")
    op.drop_column("support_items", "from_customer")
