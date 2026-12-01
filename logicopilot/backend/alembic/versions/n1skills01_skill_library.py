"""Skill Library (Skill Studio): skill_sets, skills, skill_notes, skill_rules - an expert's
experience captured by voice or text and stored as rules. New tables only; nothing existing
reads them yet. The catalog (sets and skills) is filled by the app on first use
(app/core/skill_library.ensure_catalog), not here.

Revision ID: n1skills01
Revises: m1showif01
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "n1skills01"
down_revision = "m1showif01"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "skill_sets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("key", sa.String(50), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        *_ts(),
    )
    op.create_table(
        "skills",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("set_id", sa.String(36), nullable=False, index=True),
        sa.Column("key", sa.String(80), nullable=False, unique=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        *_ts(),
    )
    op.create_table(
        "skill_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source", sa.String(10), nullable=False, server_default="voice"),
        sa.Column("transcript", sa.Text(), nullable=False, server_default=""),
        sa.Column("english", sa.Text(), nullable=False, server_default=""),
        sa.Column("audio_path", sa.String(500), nullable=True),
        sa.Column("audio_type", sa.String(100), nullable=True),
        sa.Column("taught_by_id", sa.String(36), nullable=True),
        sa.Column("taught_by_name", sa.String(255), nullable=False, server_default=""),
        *_ts(),
    )
    op.create_table(
        "skill_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("skill_id", sa.String(36), nullable=False, index=True),
        sa.Column("note_id", sa.String(36), nullable=True, index=True),
        sa.Column("rule_type", sa.String(40), nullable=False),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("plain", sa.Text(), nullable=False, server_default=""),
        sa.Column("when", sa.JSON(), nullable=False),
        sa.Column("then", sa.JSON(), nullable=False),
        sa.Column("scope_kind", sa.String(20), nullable=False, server_default="universal"),
        sa.Column("tenant_id", sa.String(36), nullable=True, index=True),
        sa.Column("erp_name", sa.String(100), nullable=True),
        sa.Column("applies_to", sa.String(255), nullable=False, server_default=""),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("taught_by_id", sa.String(36), nullable=True),
        sa.Column("taught_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("approved_by_name", sa.String(255), nullable=True),
        *_ts(),
    )


def downgrade() -> None:
    for t in ("skill_rules", "skill_notes", "skills", "skill_sets"):
        op.drop_table(t)
