"""Portal intake: one portal login takes several shipment types (portal_routes: type, custom house, mailbox, mode, start).

Revision ID: zzzzzzzzzzportal02
Revises: zzzzzzzzzzportal01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzportal02"
down_revision = "zzzzzzzzzzportal01"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
MOVED = ("custom_house", "transport", "destination_mailbox_id", "mode", "start_from")


def upgrade() -> None:
    op.create_table(
        "portal_routes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("portal_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shipment_type", sa.String(20), nullable=False),
        sa.Column("custom_house", sa.String(20), nullable=False),
        sa.Column("destination_mailbox_id", sa.String(36), sa.ForeignKey("connected_mailboxes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False, server_default="watch"),
        sa.Column("start_from", TS, nullable=False))
    op.create_index("ix_portal_routes_source_id", "portal_routes", ["source_id"])
    kind = "CASE {0}transport WHEN 'A' THEN 'Air Import' ELSE 'Sea Import' END"
    # each portal has exactly one until now, so its own id serves as the route's
    op.execute("INSERT INTO portal_routes (id, source_id, shipment_type, custom_house, destination_mailbox_id, mode, start_from) "
               f"SELECT id, id, {kind.format('')}, custom_house, destination_mailbox_id, mode, start_from FROM portal_sources")
    op.add_column("portal_shipments", sa.Column("shipment_type", sa.String(20), nullable=False, server_default=""))
    op.add_column("portal_shipments", sa.Column("custom_house", sa.String(20), nullable=False, server_default=""))
    op.execute(f"UPDATE portal_shipments AS p SET shipment_type = {kind.format('s.')}, custom_house = s.custom_house "
               "FROM portal_sources AS s WHERE s.id = p.source_id")
    for col in MOVED:
        op.drop_column("portal_sources", col)


def downgrade() -> None:
    """Back to one per portal: its first route is kept. A portal without one goes, as it could not be shown."""
    op.add_column("portal_sources", sa.Column("custom_house", sa.String(20)))
    op.add_column("portal_sources", sa.Column("transport", sa.String(2), nullable=False, server_default="S"))
    op.add_column("portal_sources", sa.Column("destination_mailbox_id", sa.String(36), sa.ForeignKey("connected_mailboxes.id", ondelete="CASCADE")))
    op.add_column("portal_sources", sa.Column("mode", sa.String(10), nullable=False, server_default="watch"))
    op.add_column("portal_sources", sa.Column("start_from", TS))
    op.execute("UPDATE portal_sources AS s SET custom_house = r.custom_house, destination_mailbox_id = r.destination_mailbox_id, "
               "mode = r.mode, start_from = r.start_from, transport = CASE WHEN r.shipment_type LIKE 'Air%' THEN 'A' ELSE 'S' END "
               "FROM (SELECT DISTINCT ON (source_id) * FROM portal_routes WHERE shipment_type LIKE '%Import' "
               "ORDER BY source_id, created_at, id) AS r WHERE r.source_id = s.id")
    op.execute("DELETE FROM portal_sources WHERE start_from IS NULL")
    for col in ("custom_house", "destination_mailbox_id", "start_from"):
        op.alter_column("portal_sources", col, nullable=False)
    op.drop_column("portal_shipments", "custom_house")
    op.drop_column("portal_shipments", "shipment_type")
    op.drop_table("portal_routes")
