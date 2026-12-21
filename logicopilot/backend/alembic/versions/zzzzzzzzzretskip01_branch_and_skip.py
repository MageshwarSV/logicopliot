"""Returnable packaging: scope a rule to one importer BRANCH, and let a branch opt out entirely.

Allison ship returnable crates from Bangalore and not from Chennai, under one ERP consignee
name - so the consignee alone cannot tell the two apart and Chennai was declaring crates it
does not ship. `branch_key` is the job's "ERP Importer Address / Branch Code" ("ORAGADAM" for
Allison's Chennai plant); empty means every branch, as every rule written so far.

`skip_rows` is a rule that fills nothing: it says this customer at this branch does not declare
returnable packaging at all, and the crate lines the reader found are removed from the job.

Revision ID: zzzzzzzzzretskip01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzretskip01"
down_revision = "zzzzzzzzzsalestgt01"
branch_labels = None
depends_on = None

_TABLE = "returnable_row_defaults"
_OLD_UQ = "uq_returnable_row_defaults_field"
_NEW_UQ = "uq_returnable_row_defaults_field_branch"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("branch_key", sa.String(255), nullable=False, server_default=""))
    op.add_column(_TABLE, sa.Column("skip_rows", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index(f"ix_{_TABLE}_branch_key", _TABLE, ["branch_key"])
    # The uniqueness that mattered was one rule per (template, customer, field); the branch is
    # now part of that, and a skip rule carries no field of its own.
    try:
        op.drop_constraint(_OLD_UQ, _TABLE, type_="unique")
    except Exception:  # noqa: BLE001 - a database that never had the old name
        pass
    op.create_unique_constraint(_NEW_UQ, _TABLE, ["group_id", "consignee_key", "branch_key", "label_name"])


def downgrade() -> None:
    try:
        op.drop_constraint(_NEW_UQ, _TABLE, type_="unique")
    except Exception:  # noqa: BLE001
        pass
    op.drop_index(f"ix_{_TABLE}_branch_key", table_name=_TABLE)
    op.drop_column(_TABLE, "skip_rows")
    op.drop_column(_TABLE, "branch_key")
    op.create_unique_constraint(_OLD_UQ, _TABLE, ["group_id", "consignee_key", "label_name"])
