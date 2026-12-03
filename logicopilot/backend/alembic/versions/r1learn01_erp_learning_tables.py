"""Self-learning ERP loop, phase 1: snapshot, correction, run, field-link and ERP value-map tables,
and skill_rules.direction / mode (empty = any - every existing rule keeps meaning what it did).
Nothing in the job flow uses any of it yet.

Revision ID: r1learn01
Revises: p6bondon01
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "r1learn01"
down_revision = "p6bondon01"
branch_labels = None
depends_on = None


def _ts() -> list:
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def _s(name: str, length: int, **kw) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default="", **kw)


def upgrade() -> None:
    op.create_table(
        "erp_job_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("job_id", sa.String(36), nullable=False, index=True),
        sa.Column("kind", sa.String(10), nullable=False),
        _s("erp_name", 100), _s("erp_job_ref", 100), _s("source", 20), _s("file_path", 500),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        *_ts(),
    )
    op.create_table(
        "erp_corrections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("job_id", sa.String(36), nullable=False, index=True),
        _s("job_reference", 255), _s("template_id", 36, index=True), _s("importer", 255),
        _s("stream", 50), _s("office", 100), _s("erp_name", 100), _s("job_field", 255),
        _s("standard_field", 100), _s("sheet", 100), _s("column", 150), _s("line_key", 100),
        sa.Column("sent_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("final_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("kind", sa.String(10), nullable=False, server_default="changed"),
        _s("nature", 10),
        _s("run_id", 36, index=True),
        *_ts(),
    )
    op.create_table(
        "erp_learning_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        _s("tenant_id", 36, index=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        *_ts(),
    )
    op.create_table(
        "erp_field_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("template_id", sa.String(36), nullable=False, index=True),
        sa.Column("job_field", sa.String(255), nullable=False),
        _s("standard_field", 100),
        sa.Column("status", sa.String(10), nullable=False, server_default="suggested"),
        sa.Column("confidence", sa.Float(), nullable=True),
        _s("set_by_name", 255),
        *_ts(),
        sa.UniqueConstraint("template_id", "job_field", name="uq_erp_field_link"),
    )
    op.create_table(
        "erp_value_maps",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("erp_name", sa.String(100), nullable=False, index=True),
        _s("tenant_id", 36, index=True), _s("standard_field", 100),
        sa.Column("cargora_value", sa.String(255), nullable=False),
        sa.Column("erp_value", sa.String(255), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="suggested"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        _s("example_job_id", 36), _s("set_by_name", 255),
        *_ts(),
    )
    op.add_column("skill_rules", sa.Column("direction", sa.String(10), nullable=False, server_default=""))
    op.add_column("skill_rules", sa.Column("mode", sa.String(10), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("skill_rules", "mode")
    op.drop_column("skill_rules", "direction")
    op.drop_table("erp_value_maps")
    op.drop_table("erp_field_links")
    op.drop_table("erp_learning_runs")
    op.drop_table("erp_corrections")
    op.drop_table("erp_job_snapshots")
