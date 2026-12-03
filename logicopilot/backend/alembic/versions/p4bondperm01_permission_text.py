"""Bond profile: the warehouse's own permission sentence, as the Space Certificate prints it.

Flextronics's certificate names the authority and the file it was granted under:

  "...have been accorded permission by the Principal Commissioner of Customs, Trichy for in
   Bond Manufacture under Section 65 of Customs Act, 1962 vide C.No CUS/BDWH/W58/202/2023-POL
   dt. 15.09.2023."

That is specific to the warehouse and cannot be derived from anything, so it is kept as the
sentence itself rather than split into parts no two customers would fill the same way.

Revision ID: p4bondperm01
Revises: p3bondsec01
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "p4bondperm01"
down_revision = "p3bondsec01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bond_profiles",
                  sa.Column("permission_text", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("bond_profiles", "permission_text")
