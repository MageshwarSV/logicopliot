"""merge: zsmerge03 (main) and ztchkap01 (checklist for approval)

ztchkap01 revises zrowner01 so production can take it on its own; on main that left two heads. Nothing to
do - this only joins them. A branch that carries only one of the two must not carry this file.

Revision ID: zumerge04
Revises: zsmerge03, ztchkap01
"""

revision = "zumerge04"
down_revision = ("zsmerge03", "ztchkap01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
