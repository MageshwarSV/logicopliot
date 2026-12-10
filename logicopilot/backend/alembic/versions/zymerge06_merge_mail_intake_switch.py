"""merge: zxjobact01 (main) and zymintsw01 (Mail intake master switch)

zymintsw01 revises zwcdbr01 so production can take it on its own; on main that left two heads. Nothing to
do - this only joins them. A branch that carries only one of the two must not carry this file.

Revision ID: zymerge06
Revises: zxjobact01, zymintsw01
"""

revision = "zymerge06"
down_revision = ("zxjobact01", "zymintsw01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
