"""ERP Screen Map (step 1): erp_screen_maps, erp_map_screens, erp_map_elements, erp_map_links,
erp_map_runs - where things are in a customer's ERP, filled later by a read-only explorer.
New tables only; nothing existing reads them.

Revision ID: q1screenmap01
Revises: p5bondhead01
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "q1screenmap01"
down_revision = "p5bondhead01"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "erp_screen_maps",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("erp_name", sa.String(100), nullable=False),
        sa.Column("site_label", sa.String(150), nullable=False, server_default=""),
        sa.Column("tenant_id", sa.String(36), nullable=True, index=True),
        sa.Column("streams", sa.JSON(), nullable=False),
        sa.Column("modules", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
        *_ts(),
    )
    op.create_table(
        "erp_map_screens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("map_id", sa.String(36), nullable=False, index=True),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("module", sa.String(100), nullable=False, server_default=""),
        sa.Column("menu_path", sa.JSON(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("screen_type", sa.String(20), nullable=False, server_default="form"),
        sa.Column("url_pattern", sa.String(500), nullable=False, server_default=""),
        sa.Column("parent_id", sa.String(36), nullable=True, index=True),
        sa.Column("streams", sa.JSON(), nullable=False),
        sa.Column("needs_job_data", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("meaning", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="discovered"),
        sa.Column("fingerprint", sa.String(64), nullable=False, server_default=""),
        sa.Column("screenshot_path", sa.String(500), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("reviewed_by_name", sa.String(255), nullable=True),
        *_ts(),
        sa.UniqueConstraint("map_id", "key", name="uq_erp_map_screens_map_key"),
    )
    op.create_table(
        "erp_map_elements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("screen_id", sa.String(36), nullable=False, index=True),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="field"),
        sa.Column("label", sa.String(255), nullable=False, server_default=""),
        sa.Column("section", sa.String(255), nullable=False, server_default=""),
        sa.Column("input_type", sa.String(50), nullable=False, server_default=""),
        sa.Column("mandatory", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("locator", sa.JSON(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("standard_field", sa.String(100), nullable=False, server_default=""),
        sa.Column("meaning", sa.Text(), nullable=False, server_default=""),
        sa.Column("action_safety", sa.String(10), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="discovered"),
        sa.Column("review_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("reviewed_by_name", sa.String(255), nullable=True),
        *_ts(),
        sa.UniqueConstraint("screen_id", "key", name="uq_erp_map_elements_screen_key"),
    )
    op.create_table(
        "erp_map_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("map_id", sa.String(36), nullable=False, index=True),
        sa.Column("from_screen_id", sa.String(36), nullable=False, index=True),
        sa.Column("to_screen_id", sa.String(36), nullable=False, index=True),
        sa.Column("via_element_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(20), nullable=False, server_default="menu"),
        sa.Column("label", sa.String(255), nullable=False, server_default=""),
        *_ts(),
    )
    op.create_table(
        "erp_map_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("map_id", sa.String(36), nullable=False, index=True),
        sa.Column("source", sa.String(20), nullable=False, server_default="explorer"),
        sa.Column("scope", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("blocked_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("started_by_name", sa.String(255), nullable=False, server_default=""),
        *_ts(),
    )


def downgrade() -> None:
    for t in ("erp_map_runs", "erp_map_links", "erp_map_elements", "erp_map_screens", "erp_screen_maps"):
        op.drop_table(t)
