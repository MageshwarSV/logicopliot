"""Skill Library (Skill Studio, 2026-12-01) - an expert's experience stored as rules, in Cargora's
own words (standard field names, never one ERP's codes), so it can later be applied to any ERP,
print or report. See app/core/skill_library.py and docs/knowledge/modules/skill-studio.md.

Skill Library -> SkillSet (an area of the documentation job) -> Skill (one task a person does)
-> SkillRule (one piece of experience: when ... then ..., in priority order). A SkillNote is one
voice or typed teaching note, kept with every rule made from it.

First version: capture and store only. Nothing here is read by the job pipeline yet."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class SkillSet(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An area of the documentation job: Receiving, Understanding, Extracting, Checking,
    Deciding, ERP Preparation, ERP Execution, Exceptions."""

    __tablename__ = "skill_sets"

    key: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Skill(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One task a documentation specialist does (Importer branch, Tariff (CTH), ...).
    status "active" for the catalog, "proposed" for one suggested from a teaching note that
    fitted no existing skill (waits for an admin)."""

    __tablename__ = "skills"

    set_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SkillNote(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One teaching note: what the expert said (or typed), its English reading, and the audio
    file when spoken. Every rule made from it points back here (the audit trail)."""

    __tablename__ = "skill_notes"

    source: Mapped[str] = mapped_column(String(10), nullable=False, default="voice")  # voice | text | erp (suggested from ERP corrections) | checklist (Skills from Checklists)
    transcript: Mapped[str] = mapped_column(Text, nullable=False, default="")
    english: Mapped[str] = mapped_column(Text, nullable=False, default="")
    audio_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    audio_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    taught_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    taught_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class SkillRule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One rule. `when` is a list of conditions [{"field", "op", "value"}] and `then` is
    {"field", "value"} (or {"check"} for a validation), both on standard field names
    (skill_library.STANDARD_FIELDS); `plain` is the rule read back in plain words.

    rule_type: one of skill_library.RULE_TYPES ("knowledge_note" = guidance with no structure).
    Scope: scope_kind "universal" (every customer) or "customer" (tenant_id set; private to that
    customer), plus applies_in / erp_name / stream / party_name below. ("erp" is an older value.)
    status: draft -> approved -> retired (retire to keep it out for good; Delete removes it). "paused": an approved
    skill the ERP's final values disagreed with too often (phase 7) - not applied until approved again."""

    __tablename__ = "skill_rules"

    skill_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    note_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    rule_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    plain: Mapped[str] = mapped_column(Text, nullable=False, default="")
    when: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    then: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    scope_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="universal")
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    erp_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    applies_to: Mapped[str] = mapped_column(String(255), nullable=False, default="")  # old free text, unused
    # Where the rule applies - asked as four questions on the card (2026-12-02):
    #   applies_in  "cargora" (while Cargora prepares the job) or "erp" (work inside the ERP;
    #               erp_name empty = any ERP, else that ERP only, e.g. "Live IMPEX")
    #   tenant_id   empty = every customer (universal), else that customer only
    #   stream      empty = every stream, else one mode ("Air Import")
    #   party_name  empty = every importer / party, else that one ("Nokia Solutions and Networks India")
    applies_in: Mapped[str] = mapped_column(String(10), nullable=False, default="cargora")
    stream: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    # Wider than one stream (2026-12-03): direction "Import" / "Export" and mode "Sea" / "Air",
    # empty = any. A rule for every import of any mode sets direction only. When stream is set it
    # wins (it already names both). See app/core/skill_scope.py for matching and precedence.
    direction: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    party_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # A rule that applies in Cargora can name the exact field on that customer's job screen
    # (label_name, as the template has it, e.g. "insurance_percentage", shown as job_field_display
    # "Insurance Rate (%)") and a real job as its example (2026-12-02).
    job_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    job_field_display: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    example_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Picked step by step on the card (2026-12-02): the customer's template, then for a Cargora
    # rule the page of the job screen (a template document id, or "additional" for Additional
    # Details) and its field; for an ERP rule the ERP screen. The stream follows the template.
    template_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    page_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    page_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    erp_screen: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Test (2026-12-02): the rule run against the template's recent jobs - when, and the summary
    # with one line per job (what the field holds now, what the rule says, agrees / differs / fills).
    tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    test_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    # The skill's own switch (Skill Studio): False = neither applied nor checked on jobs, whatever
    # its status and the customer's switches.
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    # A paused skill's proposed fix (app/core/skill_fix.py): {"by": code|ai, "action": change_value|
    # narrow|retire, "value", "party_name", "plain", "reason", "at", "right", "checked", "examples",
    # "status": open|used|dismissed}. NULL = none worked out yet.
    proposal: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Plain wording written by the AI (app/core/skill_text.py) - DISPLAY ONLY, never read to run the
    # skill: {"title", "what", "why", "evidence", "by": ai|admin, "src": fingerprint, "at"}.
    simple_text: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    taught_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    taught_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    approved_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)


class SkillJobCheck(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One approved skill on one job (phase 7, app/core/skill_apply.py). before_value: what Cargora
    had (or sent) for the field; skill_value: what the skill says; applied: the skill set it in the
    ERP Excel (the customer is switched on) - else only a preview. final_value / verdict / checked_at
    come when the ERP's final data is compared: "right" (the ERP ended with the skill's value),
    "wrong" (it ended with another), "" (not compared yet). One row per (rule, job)."""

    __tablename__ = "skill_job_checks"
    __table_args__ = (UniqueConstraint("rule_id", "job_id", name="uq_skill_job_check"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_reference: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    job_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    before_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    skill_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    final_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verdict: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SkillRequest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A customer's request that the Cargora team (SaaS Admin) decides (2026-12-05). Nothing a
    customer does goes live without it: app/api/v1/my_skills.py asks, app/api/v1/skills.py decides.

    kind: approve    - a skill should go live (rule_id; on yes the skill is approved)
          apply      - use approved skills on new jobs (detail {"kind": created|learned, "enabled": bool};
                       an OFF takes effect at once - see stop)
          stop       - a skill was stopped by the customer; it is OFF already (a stop never waits), the
                       SaaS Admin keeps it stopped (yes) or switches it back on (no)
          resume     - switch a stopped skill on again
          skip_field - this field is never a skill for the company (detail {"reason"})
    stage: company   - an operator / GK2 asked; waits for the company's Tenant Admin
           cargora   - waits for the SaaS Admin
    status: pending | approved | rejected | withdrawn"""

    __tablename__ = "skill_requests"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    rule_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="cargora")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")          # why, from the customer
    requested_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    requested_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    requested_role: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    company_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")   # Tenant Admin who sent it on
    company_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answer: Mapped[str] = mapped_column(Text, nullable=False, default="")        # the decision's note
    # The decision was seen (the Skills menu counts unseen decisions): by whoever asked, and by the
    # company's Tenant Admins (one mark for them all).
    seen_by_requester_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seen_by_company_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
