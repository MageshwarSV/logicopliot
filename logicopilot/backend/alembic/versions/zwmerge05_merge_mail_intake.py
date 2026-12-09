"""merge: zvtblrun01 (main, mail table runs) and zvmint01 (mail intake)

zvmint01 revises ztchkap01 (production's head) so production can take Mail intake on its own; on main that
left two heads. Nothing to do - this only joins them. A branch that carries only one of the two must not
carry this file.

Revision ID: zwmerge05
Revises: zvtblrun01, zvmint01
"""

revision = "zwmerge05"
down_revision = ("zvtblrun01", "zvmint01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
