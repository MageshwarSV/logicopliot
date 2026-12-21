"""merge: zmengine01 (extraction engine names) and zpopdev01 (operator phones)

znregbl01 now revises zlerpext01 (so the register MBL/HBL and the operator phones can go to production on
their own), which left zmengine01 as a second head on main. Nothing to do - this only joins the two so
`alembic upgrade head` has one head. A branch that carries only one of the two must not carry this file.

A database that was at zpopdev01 before (SIT): alembic now runs zmengine01 again - a rename of setting values
that finds nothing left to rename - then this.

Revision ID: zqmerge02
Revises: zmengine01, zpopdev01
"""

revision = "zqmerge02"
down_revision = ("zmengine01", "zpopdev01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
