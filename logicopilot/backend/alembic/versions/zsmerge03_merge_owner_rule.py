"""merge: zqmerge02 (main) and zrowner01 (job owner rule / Checklist sent)

zrowner01 revises zpopdev01 so production can take it on its own; on main that left two heads. Nothing to
do - this only joins them. A branch that carries only one of the two must not carry this file.

Revision ID: zsmerge03
Revises: zqmerge02, zrowner01
"""

revision = "zsmerge03"
down_revision = ("zqmerge02", "zrowner01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
