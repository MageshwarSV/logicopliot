"""Fixed value skills (2026-12-13): "for these jobs, this field is always this value" - set once by
the customer, applied wherever the value is used (app/core/fixed_value_skills.py).

Who it applies to - each level empty = any; the most specific skill wins:
    trade (tenant_id None, Cargora only) < customer < import/export < Shipment Type (template)
    < branch < client
Where the value goes (target):
    field  a Cargora field on the job screen (job level): written into the job after extraction and
           again when the ERP Excel is built, so a job sent without review carries it too
    excel  an ERP Excel column the job screen does not show (IGST_LevyNotn): set in that job's
           workbook when it is built
How: mode "always" (default) replaces what was read; "if_empty" only fills a blank. A value an
operator typed on the job always wins.

Approval: a Tenant Admin or Manager approves -> live at once (status "live"); the SaaS Admin then
gives the final approval afterwards - review "pending" -> "confirmed", or stops it.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Integer, JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class FixedValueSkill(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "fixed_value_skills"

    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)   # None = trade level
    direction: Mapped[str] = mapped_column(String(10), nullable=False, default="")         # "" | Import | Export
    group_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)    # the Shipment Type's template
    branch: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    client: Mapped[str] = mapped_column(String(255), nullable=False, default="")           # as shown
    client_key: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    target: Mapped[str] = mapped_column(String(10), nullable=False, default="field")       # field | excel | erp
    field: Mapped[str] = mapped_column(String(150), nullable=False, default="")            # target field: label_name
    field_display: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    excel_sheet: Mapped[str] = mapped_column(String(100), nullable=False, default="")      # target excel
    excel_column: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="always")        # always | if_empty
    # Only when the job's own values say so (28 Dec 2026): [{"field": label, "contains": "MOOW|BONDED
    # WAREHOUSE"}] - every one must hold; "|" = any of these words. None = no condition.
    conditions: Mapped[list | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")                    # why, in the customer's words
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft", index=True)  # draft | live | stopped
    review: Mapped[str] = mapped_column(String(10), nullable=False, default="")            # "" | pending | confirmed | stopped
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    approved_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FixedValueSkillChange(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Every change of a fixed value skill: who, when, what (old -> new)."""
    __tablename__ = "fixed_value_skill_changes"

    skill_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)    # created | edited | approved | stopped | confirmed | restarted
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    by_role: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class FixedValueSkillUse(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A fixed value skill set a job's field: what was there before (the AI's reading, put back if the
    skill stops or no longer covers the job while it is unsent) and what the skill set."""
    __tablename__ = "fixed_value_skill_uses"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    skill_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    target: Mapped[str] = mapped_column(String(10), nullable=False, default="field")
    field: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    # The JobFieldValue it set (each item line has its own) and that line's number - None = job level.
    value_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")


class FixedValueSkillHide(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A suggested fixed value skill the customer said is not one ("Not a skill") - not suggested again."""
    __tablename__ = "fixed_value_skill_hides"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(600), nullable=False)
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
