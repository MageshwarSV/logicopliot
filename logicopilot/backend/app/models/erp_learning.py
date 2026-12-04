"""Self-learning ERP loop, phase 1 (2026-12-03): what Cargora SENT to the ERP, what the ERP
FINALLY held for the same job, and the differences between the two (corrections).

ErpJobSnapshot  one picture of one job's ERP data: kind "sent" (rebuilt from Cargora's own job,
                or the operator's edited workbook) or "final" (pulled from the ERP, e.g. Live
                IMPEX's "Download Job Data"). Values are by TEMPLATE FIELD, not ERP column, so any
                ERP compares the same way (app/core/erp_field_map.py does the translation).
ErpCorrection   one field that differed: sent value -> final value, with who/what/where
                (importer, stream, office, ERP) so patterns can be found later.
ErpLearningRun  one run of the learning loop (pull, compare, cleanup), with its counts.
ErpFieldLink    a template field -> Cargora standard field (invoice.terms ...), so skills and
                corrections speak one language across customers and ERPs. AI may suggest, a
                person confirms.
ErpValueMap     the ERP map's value formats: Cargora's value -> how this ERP writes it ("PCS" ->
                "NOS"). tenant_id empty = the ERP product part (every broker on that ERP), set =
                the broker's own part (their codes / masters). Skills never hold ERP formats, so a
                customer moving to another ERP keeps every skill and only gets a new ERP map.

A difference between SENT and FINAL is sorted (ErpCorrection.nature): "format" = same meaning,
written the ERP's way (belongs in ErpValueMap); "business" = the value itself changed (a skill
may be learned from it); "unsure" = may be the ERP's way, the code cannot tell - a person sorts it
(What changed > Not sure); "" = not sorted yet.

Nothing in the job pipeline or the ERP robot reads or writes these tables. Rows older than the
retention (default 6 months, ERP_LEARNING_RETENTION_DAYS) are removed by
app/core/erp_learning.py:cleanup, together with any files they point to."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ErpJobSnapshot(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One job's ERP data at one moment. fields = {"job": {field: value},
    "lines": {sheet: [{field: value}, ...]}}. source: "rebuilt" (built again from the job),
    "edited" (the operator's edited workbook), "pulled" (downloaded from the ERP).
    file_path: the workbook it was read from, if kept (deleted with the row)."""

    __tablename__ = "erp_job_snapshots"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)          # sent | final
    erp_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    erp_job_ref: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ErpCorrection(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One difference between SENT and FINAL for one job. job_field: the template field
    (label_name); standard_field: Cargora's standard key when known. line_key: "" for a
    job-level field, else "<sheet>#<serial>" (e.g. "ITEMS#3"). kind: changed | added
    (sent empty, final filled) | removed (sent filled, final empty)."""

    __tablename__ = "erp_corrections"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_reference: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    template_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    importer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    stream: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    office: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    erp_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    job_field: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    standard_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    sheet: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    column: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    line_key: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    sent_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    final_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="changed")
    nature: Mapped[str] = mapped_column(String(10), nullable=False, default="")   # business | format | unsure | ""
    run_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)


class ErpLearningRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One run of the learning loop. kind: pull | compare | cleanup. status: running | done |
    failed. counts: {"jobs": n, "corrections": n, ...}; report: details for the dashboard."""

    __tablename__ = "erp_learning_runs"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="running")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    report: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ErpFieldLink(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One template field linked to one standard field (skill_library.STANDARD_FIELDS).
    status: suggested (AI, not checked) | confirmed (a person) | none (checked: no standard
    meaning). One row per (template_id, job_field)."""

    __tablename__ = "erp_field_links"
    __table_args__ = (UniqueConstraint("template_id", "job_field", name="uq_erp_field_link"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    template_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_field: Mapped[str] = mapped_column(String(255), nullable=False)
    standard_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="suggested")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    set_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ErpValueMap(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """How an ERP writes a value. standard_field empty = any field (e.g. a unit code list).
    cargora_value -> erp_value, compared without case and spaces. status: suggested | confirmed.
    example_job_id: a job where it was seen (for the reviewer)."""

    __tablename__ = "erp_value_maps"

    erp_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    standard_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    cargora_value: Mapped[str] = mapped_column(String(255), nullable=False)
    erp_value: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="suggested")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    example_job_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    set_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ErpWorkPath(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Phase 8: where in the ERP a SCREEN-ONLY task is done (work the ERP Excel cannot carry -
    e.g. Live IMPEX's BONDS_CERTIFICATES / SUPPORTING_DOCS data, seen only in the FINAL download).
    task_key: the ERP's sheet name; screen_id: the screen map's screen (a job tab) where it is
    entered; steps: how to get there from the job screen (tab labels in order); fields: each column
    of the task -> the screen's element [{"header", "element_id", "label", "locator", "score"}].
    status: suggested (matched by Cargora) | confirmed (a person checked it) | rejected.
    Reading only: nothing types into the ERP from this (phase 8.4 needs approval per task)."""

    __tablename__ = "erp_work_paths"
    __table_args__ = (UniqueConstraint("map_id", "task_key", name="uq_erp_work_path"),)

    map_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    task_key: Mapped[str] = mapped_column(String(100), nullable=False)
    task_title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    screen_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    steps: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    jobs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="suggested")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    set_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ErpSkipField(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A field that is never a skill (2026-12-04): its value is a fact of each shipment that the team
    fills later from tracking (IGM Date, IGM No, ...). Learning never suggests a skill for it again,
    whatever the value. tenant_id / template_id "" = every customer / every template. Matched by
    job_field (the template's field label) or standard_field, without case."""

    __tablename__ = "erp_skip_fields"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    template_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    job_field: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    standard_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    set_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
