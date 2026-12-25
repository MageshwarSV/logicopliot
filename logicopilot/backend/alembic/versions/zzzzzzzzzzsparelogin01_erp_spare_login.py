"""The spare read-only ERP login, set on the screen (SaaS Admin > ERP Script Management > Spare login).

Three new columns on system_settings only; empty = the server's own settings are used, as before.

Revision ID: zzzzzzzzzzsparelogin01
Revises: zzzzzzzzzsalesonb02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzsparelogin01"
down_revision = "zzzzzzzzzsalesonb02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_settings", sa.Column("erp_spare_login", sa.JSON(), nullable=True))
    op.add_column("system_settings", sa.Column("erp_spare_login_password_encrypted", sa.Text(), nullable=True))
    op.add_column("system_settings", sa.Column("erp_spare_login_check", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "erp_spare_login_check")
    op.drop_column("system_settings", "erp_spare_login_password_encrypted")
    op.drop_column("system_settings", "erp_spare_login")
