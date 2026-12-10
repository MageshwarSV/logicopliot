"""extraction_engine: store the mode's own name, not a model's

The setting held "gpt5_mini_vision" / "ocr_gpt4o_mini" - the models of the day when it was
added (8 Oct 2026). They are modes, not models, and the model moved on to gpt-6-luna months
ago, so the setting read as though the system ran on something it has not used in a long time.

Renamed to what each mode DOES. Nothing about how a document is read changes.

The code accepts either name wherever it reads this column (core/extraction_engines.py), so
this migration is tidying what is stored, not a flag day: a row this misses still works.

Revision ID: zmengine01
Revises: zymintsw01
"""
from alembic import op

revision = "zmengine01"
down_revision = "zymintsw01"
branch_labels = None
depends_on = None

RENAMES = (("gpt5_mini_vision", "page_images"), ("ocr_gpt4o_mini", "document_text"))


def upgrade() -> None:
    for old, new in RENAMES:
        op.execute(
            "UPDATE system_settings SET extraction_engine = '%s' "
            "WHERE extraction_engine = '%s'" % (new, old)
        )


def downgrade() -> None:
    for old, new in RENAMES:
        op.execute(
            "UPDATE system_settings SET extraction_engine = '%s' "
            "WHERE extraction_engine = '%s'" % (old, new)
        )
