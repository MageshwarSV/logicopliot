"""merge: znexbond01 (Ex-Bond subjects) and zmengine01 (extraction engine names)

Both revise zlerpext01. Nothing to do - this only joins the two so `alembic upgrade head`
has one head. A branch that carries only one of the two must not carry this file.

Revision ID: zomerge01
Revises: zmengine01, znexbond01
"""

revision = "zomerge01"
down_revision = ("zmengine01", "znexbond01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
