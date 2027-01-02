"""Merge: auto number (main only so far) + one job per invoice. Changes nothing.

Revision ID: zzzzzinvmerge01
Revises: zzzzzfrtmerge01, zzzzzinvsplit01
"""
revision = "zzzzzinvmerge01"
down_revision = ("zzzzzfrtmerge01", "zzzzzinvsplit01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
