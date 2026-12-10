"""merge: zymerge06 (main) and zzmintst01 (Mail intake start date and time)

zzmintst01 revises zymintsw01 so production can take it on its own; on main that left two heads. Nothing to
do - this only joins them. A branch that carries only one of the two must not carry this file.

Revision ID: zzmerge07
Revises: zymerge06, zzmintst01
"""

revision = "zzmerge07"
down_revision = ("zymerge06", "zzmintst01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
