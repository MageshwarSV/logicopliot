"""tracking: seed the Chennai CFS codes (36, from the old Track Container)

Revision ID: t0002
Revises: t0001
"""
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "t0002"
down_revision = "t0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from tracking.readers.cfs import CHENNAI_CFS

    table = sa.table("cfs_codes", sa.column("id", sa.String), sa.column("code", sa.String), sa.column("name", sa.String),
                     sa.column("port_code", sa.String), sa.column("active", sa.Boolean),
                     sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    have = {r[0] for r in op.get_bind().execute(sa.text("SELECT code FROM cfs_codes"))}
    op.bulk_insert(table, [{"id": str(uuid.uuid4()), "code": c, "name": n, "port_code": c[:6], "active": True,
                            "created_at": now, "updated_at": now} for c, n in CHENNAI_CFS if c not in have])


def downgrade() -> None:
    from tracking.readers.cfs import CHENNAI_CFS

    op.get_bind().execute(sa.text("DELETE FROM cfs_codes WHERE code = ANY(:c)").bindparams(c=[c for c, _ in CHENNAI_CFS]))
