"""Bond profile: whether the importer's letterhead prints above the Space Certificate.

Flextronics's certificate carries its letterhead across the TOP of the page; Yuzhan's carries
the company block at the FOOT. Both are real, so it is asked rather than assumed - guessing it
from the certificate's layout would be the same mistake as a hardcoded "N.A".

Revision ID: p5bondhead01
Revises: p4bondperm01
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "p5bondhead01"
down_revision = "p4bondperm01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bond_profiles",
                  sa.Column("letterhead_at_top", sa.Boolean(), nullable=False,
                            server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("bond_profiles", "letterhead_at_top")
