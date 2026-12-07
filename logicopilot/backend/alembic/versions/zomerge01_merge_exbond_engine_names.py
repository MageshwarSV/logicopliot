"""merge: znexbond01 (Ex-Bond subjects) and znregbl01 (register MBL/HBL)

znexbond01 revises zlerpext01; znregbl01 sits on zmengine01, which also revises zlerpext01. Nothing to do - this only joins the two so `alembic upgrade head`
has one head. A branch that carries only one of the two must not carry this file.

Revision ID: zomerge01
Revises: znregbl01, znexbond01
"""

revision = "zomerge01"
down_revision = ("znregbl01", "znexbond01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
