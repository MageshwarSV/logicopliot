"""Bond profile: the section the TRANSFER is REQUESTED under, separately from the footer's.

The real packs carry two different sections on the same sheet: the Hindi request line reads
"धारा 67" on Flextronics and Yuzhan while the English footer on the very same page reads
"u/s 65". Section 67 is the transfer between warehouses, 65 is manufacture in a warehouse -
both legitimately appear, and printing one where the paper says the other is wrong on a
customs form. Foxconn's two packs use 65 in both places, which the default preserves.

Revision ID: p3bondsec01
Revises: p2bond01
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "p3bondsec01"
down_revision = "p2bond01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bond_profiles",
                  sa.Column("request_section", sa.String(length=10), nullable=False,
                            server_default="65"))


def downgrade() -> None:
    op.drop_column("bond_profiles", "request_section")
