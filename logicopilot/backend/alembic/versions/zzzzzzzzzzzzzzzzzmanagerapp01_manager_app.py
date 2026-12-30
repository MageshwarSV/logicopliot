"""Tenant: manager_app, user: manager_view (2026-12-30) - the managers' screens of the Cargora AI phone app (on, days before a
stage is late) and what each manager looks after. NULL for every existing row = off, nothing changes.
Safe on prod.

Revision ID: zzzzzzzzzzzzzzzzzmanagerapp01
Revises: zzzzzzzzzzzzzzzzcustremind01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzmanagerapp01"
down_revision = "zzzzzzzzzzzzzzzzcustremind01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("manager_app", sa.JSON(), nullable=True))
    op.add_column("users", sa.Column("manager_view", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "manager_view")
    op.drop_column("tenants", "manager_app")
