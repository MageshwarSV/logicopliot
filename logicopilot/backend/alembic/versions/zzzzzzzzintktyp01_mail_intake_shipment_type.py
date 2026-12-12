"""mail_intake_sources.shipment_type: one customer mailbox carries one shipment type

The Add mail intake dialog now asks for it (Air Import, Air Export, Sea Import, Sea Export), and a
rule may only copy into the Cargora mailbox whose template has that shipment type - before, a new
rule defaulted to the customer's first Cargora mailbox. Existing sources get it from the templates
their active rules already forward to, when those all agree.

Revision ID: zzzzzzzzintktyp01
Revises: zzzzzzzchkswt01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzintktyp01"
down_revision = "zzzzzzzchkswt01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("shipment_type", sa.String(50), nullable=True))
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT r.source_id, g.mode FROM mail_intake_rules r "
        "JOIN connected_mailboxes b ON b.id = r.destination_mailbox_id "
        "JOIN template_groups g ON g.id = b.group_id "
        "WHERE r.active = :yes AND g.mode IS NOT NULL AND g.mode <> ''"), {"yes": True}).fetchall()
    modes: dict[str, set] = {}
    for source_id, mode in rows:
        modes.setdefault(source_id, set()).add(mode)
    for source_id, found in modes.items():
        if len(found) == 1:
            conn.execute(sa.text("UPDATE mail_intake_sources SET shipment_type = :m WHERE id = :i"),
                         {"m": next(iter(found)), "i": source_id})


def downgrade() -> None:
    op.drop_column("mail_intake_sources", "shipment_type")
