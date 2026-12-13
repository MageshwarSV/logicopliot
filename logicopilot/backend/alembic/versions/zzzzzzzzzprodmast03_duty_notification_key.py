"""product master, phase 4: product_duty_treatments.notification_key (one spelling of the
notification number, to find every product on a notification - e.g. for "replace X with Y").

Additive: one new column on a phase 1 table nothing reads yet.

Revision ID: zzzzzzzzzprodmast03
Revises: zzzzzzzzzprodmast02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodmast03"
down_revision = "zzzzzzzzzprodmast02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_duty_treatments",
                  sa.Column("notification_key", sa.String(40), nullable=False, server_default=""))
    op.create_index("ix_product_duty_treatments_notification_key", "product_duty_treatments", ["notification_key"])


def downgrade() -> None:
    op.drop_index("ix_product_duty_treatments_notification_key", "product_duty_treatments")
    op.drop_column("product_duty_treatments", "notification_key")
