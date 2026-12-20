from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
# Imported for its side effect as much as its name: the relationship below refers to
# "JobEvent" as a string, which only resolves once the class is registered. Without this
# any module that imports Job alone fails to map. job_event.py imports nothing from
# here, so there is no cycle.
from app.models.job_event import JobEvent


class Job(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One run of a configured template set against a real transaction's documents.
    Created by an Operator; visible to the Operator's tenant and to Super Admins."""

    __tablename__ = "jobs"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reference: Mapped[str] = mapped_column(String(255), nullable=False)  # operator's label, e.g. shipment no
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")  # draft | extracting | extracted | processing | completed | failed | duplicate
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # If set (e.g. an email-pulled job), only this operator (plus admins) sees the job.
    assigned_operator_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Manual stage override for one job (Documents | Verification | ERP Entry | Completed).
    # When set, it wins over the computed stage.
    stage_override: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The operator's own answer to the template's ruling question (e.g. "CIF"), when the AI
    # could not determine it from the documents themselves - see evaluate_job_ruling /
    # _check_ruling_before_submit in app/api/v1/jobs.py. Persisted so a later re-evaluation
    # (in particular the one Submit-for-Approval itself runs) uses what the operator already
    # answered instead of asking the same question again every time. There is deliberately no
    # separate "Hold" job status any more - a job the ruling cannot resolve simply stays
    # wherever it already was, and Submit/Final Approve/Submit Entry refuse outright until this
    # is set (or the AI can read the value straight off the documents).
    ruling_answer: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Cross-doc-link ids the operator explicitly accepted despite a review/mismatch flag.
    accepted_verifications: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # What the operator chose or typed on the E-Docket page (transaction mode, priority type,
    # FCL/LCL, categories, edited rows, the back page's tables) - saved so the docket prints the
    # same from the E-Docket page and from Print pages. Null = nothing saved; the page fills
    # itself from the job's data as before. {"state": {...}, "saved_at": ..., "saved_by": ...}
    edocket_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    #: The three values the bond document pack needs that exist nowhere else in Cargora -
    #: the warehouse Bill of Entry number and date, the assessable value and the duty - typed
    #: once on the Bond Documents screen. Same shape and the same reason as edocket_state.
    bond_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The operator pressed "Approved and Proceed" on Data Validation for THIS run of the
    # data. Cleared whenever extraction runs again, since a re-extraction can change the
    # very values that were approved. A job with no cross-doc checks at all would otherwise
    # sail through Data Validation with nobody ever having looked at it.
    validation_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # WHO pressed it and WHEN - the Workforce Productivity dashboard's own review-time/FTE
    # figures are reconstructed from this (and its gk2_ counterpart below) paired against the
    # job's own extraction-finished moment; see app/core/dashboard_metrics.py. Cleared
    # alongside validation_approved on re-extraction (_begin_extraction), for the same reason:
    # a stale actor/timestamp from a PREVIOUS pass must not be credited against this one's
    # review time. None on every job approved before this column existed, and on any job that
    # sailed through with no explicit approval at all - excluded from the average rather than
    # guessed at, same as every other "no data for this one" case on that dashboard.
    validation_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_approved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # GK2's OWN independent "Approved and Proceed" on Data Validation, on their separate
    # re-review pass - see JobDocument.gk2_approved for why this is a second column rather
    # than reusing validation_approved.
    gk2_validation_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Mirrors validation_approved_at/validation_approved_by_id, for GK2's own pass.
    gk2_validation_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gk2_validation_approved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # The GK1 (operator) -> GK2 (Gate Keeper 2) sign-off chain, layered on top of an already
    # "extracted" job rather than added as more job.status values - job.status still says
    # what actually happened to the data (extracted, or a real ERP outcome, if that pipeline
    # ever runs for this job); this says where the approval chain has gotten to.
    #   None            -> not yet submitted for GK2 approval (still with the operator)
    #   "pending"        -> Pending GK2 Approval (operator pressed Final Submit for Approval)
    #   "preparing_erp"  -> AI - Preparing for ERP (GK2 pressed Final Approve & Proceed)
    #   "submitted"      -> AI - ERP Submitted (5s after preparing_erp, on a background
    #                       thread - a placeholder for now, not a real ERP run)
    gk2_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # True when this job's shipment type has GK2 review turned OFF for this tenant (see
    # Tenant.gk2_required_by_mode) - GK1's own Final Submit for Approval went straight into the
    # real ERP submission (the same path gk2_approve uses) instead of landing on gk2_status
    # "pending" for a human GK2 to act on. Exists so the frontend can tell "a GK2 already
    # reviewed this and it's now running/done" apart from "no GK2 ever touched this job" -
    # gk2_status alone can't: it goes straight from None to "preparing_erp" either way.
    gk2_skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Auto ERP Submission (app/core/auto_erp.py): True once the system itself sent this job to
    # the ERP straight after extraction, with no review in Cargora. auto_erp_note says what it
    # did (fields it filled with a default) or why it held the job back for manual review.
    auto_erp_submitted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auto_erp_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # GK1's IRN Documents Upload stage (see app/models/supporting_document.py): set once an
    # operator explicitly presses Approval for IRN or Skip - the stage is optional, but one
    # of those two actions is what ticks it off, and unlike the old client-only "irnApproved"
    # state this survives a page reload. Uploading a document on its own no longer sets this.
    irn_documents_done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Which of the two IRN Documents Upload actions GK1 actually pressed: True for Approval
    # for IRN, False for Skip (and for every job that finished this stage before this column
    # existed, which is exactly the "nothing special, run the real ERP submission" behaviour
    # Skip already means). Read by gk2_approve to decide whether Final Approve & Proceed runs
    # the real ERP submission (Skip) or parks the job in "IRN Document Process" instead
    # (Approval) - see gk2_approve's own docstring.
    irn_approval_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # True whenever one of this job's already-extracted documents was removed (an operator
    # deleting the wrong file, or custom_filter_pages.py's background sweep stripping a
    # document that turned out to be entirely a newly-uploaded junk-page reference's own
    # content) - see _remove_document_file. Tenant custom fields have no document of their
    # own to key a targeted cleanup on, so ALL of them are cleared rather than left stranded
    # with stale values computed from data that no longer exists; this flag is what tells
    # anyone that happened and the job wants a fresh Extract. run_extraction clears it again
    # on its own next run.
    needs_reextraction: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # True only while status=="extracting" AND this particular run was fired by Re-run
    # extraction / Extract this one on a job already past "draft" - see extract_job's own
    # is_rerun computation. Lets _outer_status tell "AI Re-Extraction" (In Review -> AI
    # Re-Extraction -> In Review) apart from a job's first-ever "AI Processing" pass, without
    # disturbing job.status or stage_override, which the rail and Next button still key off
    # unchanged. Not reset back to False when extraction finishes - harmless, since nothing
    # reads it outside the status=="extracting" check, and the next extraction always
    # overwrites it to whatever that run actually is.
    extraction_is_rerun: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # A GK1-set target date for this job - "YYYY-MM-DD", plain calendar date with no time
    # component (a job has no timezone of its own). Set from the Jobs list; drives the ETA
    # boxes on the operator dashboard. None = no target date set.
    eta_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The keyed-out result for the whole job, as one document -> {label: value} object
    # (plus a "Custom" entry for the computed/hardcoded fields). job_field_values remains
    # the source of truth — this is the assembled snapshot, for export and for handing to
    # the ERP without re-joining rows.
    extracted_keyouted_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # A fingerprint of what the extracted documents actually SAY (see _compute_content_
    # checksum in api/v1/jobs.py) - set once extraction finishes, regardless of whether a
    # match was found. Lets the NEXT job compare against this one even if this one was never
    # itself flagged.
    content_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Set when this job's checksum matched an already-settled job at extraction time - status
    # goes to "possible_duplicate" and everything downstream (ruling, review) waits until the
    # operator decides Approve (a genuinely separate shipment) or Delete. Kept even after
    # Approve, as the audit trail of what it was flagged against.
    duplicate_of_job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    # A "possible_duplicate" job put away because its first job (duplicate_of_job_id) is fine -
    # see app/core/duplicate_archive.py. Hidden from the Jobs lists and badges, kept with its
    # link and status so it can be restored. Null = not archived (every job before 2026-12-18).
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    archived_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Values read back OUT of the ERP after entry — the reference it generated (Bill of Entry
    # number, ICEGATE acknowledgement) as captured by get_text steps. Without this a completed
    # job carried no ERP-side identifier and could not be reconciled afterwards.
    erp_captured: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # The ERP run's own record. These were previously set on the response object only, so a
    # page reload erased every trace of what the engine did — and with it the failed field the
    # operator needs to correct before retrying.
    erp_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    erp_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    erp_diagnosis: Mapped[str | None] = mapped_column(Text, nullable=True)
    erp_final_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    erp_failed_field: Mapped[str | None] = mapped_column(String(255), nullable=True)
    erp_failed_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The ERP refused the Excel import: what to fix, per Cargora box, in plain words
    # (erp_rejection.build_help). None for every other outcome.
    erp_help: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Auto ERP Submission's checklist: one item per value it filled (app/core/auto_erp_items.py).
    auto_erp_items: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # A product-line group's "Add row" sets beyond the first (Screen Designer group with
    # add_row_fields - the DEEC Details on Sea/Air Export, 2026-12-02). Set 1 is the line's own
    # field values; sets 2, 3, ... live here as
    #   {group title: {"<set_index>|<row_index>": [{field label: value, ...}, ...]}}
    # Each one becomes its own row on the line's Excel sheet (excel_entry.LINE_EXTRA_KEY).
    line_extra_sets: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # When run_extraction actually began reading, and when it finished (Production Support's
    # Processing Performance: queue wait = start - the "extracting" event; extraction = end -
    # start). Overwritten by every run.
    extraction_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extraction_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Set ONCE, the first time the AI/ERP automation (_kick_off_real_erp_submission, either
    # via a real GK2 review or a GK2-skipped tenant/mode - see gk2_skipped) successfully
    # submits this job, and NEVER cleared again - unlike gk2_status, which persist_run_outcome
    # deliberately resets to None on any LATER run through the regular entry screen (an Entry
    # Browser rerun, complete_job), so the stale value does not keep showing an old "Failed" or
    # "AI - ERP Submitted" badge after a fresh attempt (see persist_run_outcome's own comment,
    # and the sync-status endpoint built to patch exactly this drift by hand). That reset is
    # correct for the BADGE, but the Jobs list's Submitted/Completed split needs to remember
    # "this job went through the AI path at least once" even after gk2_status moves on - this
    # column is that durable memory, independent of whatever gk2_status/job.status happen to
    # read right now.
    ai_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # When this job was LAST submitted to the ERP - overwritten on EVERY submission (GK2 Final
    # Approve, Submit Entry, an Entry Browser rerun, Mark ERP Submitted), unlike ai_submitted_at
    # above, which only ever keeps the first. "ERP Entry Time" on the dashboards is
    # completed_at - this, so a job that failed and was retried weeks later is timed on its
    # last attempt, not on the whole gap since the first one. See migration f3erpsub01.
    erp_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the ERP entry last FAILED (gk2_status became "failed") - shown under the "Failed"
    # badge on the Jobs list, the way completed_at is under "ERP Submitted". Stamped by the
    # listener at the end of this class, so every path that fails a job sets it, and a job that
    # fails again after a retry shows its latest failure. See migration s6erpfail01.
    erp_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Self-healing level 2 (app/core/failure_codes.py): the kind of the last ERP failure (e.g.
    # value_rejected, login_dropped) and when it was decided - re-decided when erp_failed_at moves.
    failure_code: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    failure_code_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The FIRST time this job was sent to the ERP - erp_submitted_at above is overwritten by
    # every retry. Stamped once by the listener below, never cleared (Production Support's
    # "delay since first sent to ERP").
    erp_first_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # What came with the mail/upload but could NOT be read - a password-protected zip, a damaged
    # one, a file type we do not read, a zip-size limit hit - so nothing is missed without a
    # trace. {"skipped": [{"path", "reason"}], "locked": [{"path", "files": [...]}]}, or None
    # when everything was read. See app/core/attachment_unpack.py.
    attachment_notes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # When an operator FIRST acted on the extracted job - corrected a value, submitted a
    # document page, pressed Next, accepted a check: the job goes from "Review" to "In Review".
    # "Review Time" on the dashboards runs from here to the Final Submit press. Stamped once,
    # by jobs._mark_review_started; see migration t8revstart01 for jobs from before it existed.
    review_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # WHO pressed the button that last sent this job to the ERP: GK1's Final Submit for
    # Approval when GK2 is off for the shipment type, GK2's Final Approve & Proceed (or GK1's
    # retry of a failed one), or Submit Entry. The notification bell tells ONLY this person
    # how the run ended (see app/api/v1/notifications.py). A Super Admin's manual "mark
    # submitted" or Entry Browser rerun does not change it - the job is still theirs.
    # See migration g4erpsby01.
    erp_submitted_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # A human confirming the AI/ERP automation actually went through - closes a loop that
    # otherwise never closes: ai_submitted_at being set never moves on to anything else by
    # itself. None = still awaiting that confirmation. The direct Submit Entry path
    # (complete_job, job.status == "completed", ai_submitted_at never set) needs no equivalent
    # column - an operator pressing it IS the human submitting it in real time, nothing to
    # confirm afterward.
    erp_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erp_verified_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # The operator sent the checklist to the client (swiped on the phone's To do list, or pressed on
    # the web) - who and when. None = still on their To do list.
    checklist_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    checklist_sent_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # The operator's phone was told once: "new job in ERP" / "stopped - needs you" (app/core/operator_todo.py).
    todo_pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    needs_pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # WHEN this job finished - the date it is reported on, as opposed to created_at (the date
    # it arrived). Those are routinely different days: of the first four completed jobs in
    # production, TWO finished on a later day than they were created, so a list keyed on
    # created_at reported half of them on the wrong day.
    #
    # Not derivable from the columns above. ai_submitted_at only exists for jobs that went
    # through the AI/GK2 path - three of those same four had it NULL - and updated_at moves on
    # any edit at all (three jobs share one updated_at to the microsecond, from a bulk update).
    # The one honest source was the job_events history, and this column is that answer stored
    # on the row so it can be filtered, grouped and indexed by date.
    #
    # Written by the before_flush listener in app/db/job_history.py, for the same reason the
    # history rows themselves are: `status` is assigned in thirteen different places, and
    # anything that must be remembered at thirteen call sites will be forgotten at the
    # fourteenth. OVERWRITTEN on each re-completion on purpose - a job that bounced back for a
    # retry and finished again belongs to the day it FINALLY finished, which also stops one job
    # being counted on two different days.
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    # Deleting a job deletes its history. The column's ondelete="CASCADE" only fires where the
    # database enforces foreign keys, which SQLite does not by default - so a deleted job left
    # its history behind as orphan rows. Say it at the ORM too, and it holds everywhere.
    # Loaded only when used (the dashboard's time reports ask for it in one batch, selectinload).
    # lazy="selectin" loaded every job's whole history with EVERY job query - lists, counts, robots -
    # ~3,000 history rows a call, 4 GB of database traffic in two days (20 Dec 2026).
    events: Mapped[list["JobEvent"]] = relationship(
        JobEvent, cascade="all, delete-orphan",
    )
    erp_log: Mapped[list | None] = mapped_column(JSON, nullable=True)

    documents: Mapped[list["JobDocument"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    field_values: Mapped[list["JobFieldValue"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    unmatched_pages: Mapped[list["UnmatchedUploadPage"]] = relationship(
        cascade="all, delete-orphan"
    )


@event.listens_for(Job.gk2_status, "set")
def _stamp_erp_failed_at(target: Job, value, oldvalue, initiator) -> None:
    """A job moving INTO "failed" records when. Moving out (a retry) leaves the last failure's
    time alone; failing again re-stamps it."""
    if value == "failed" and oldvalue != "failed":
        from datetime import timezone as _tz

        target.erp_failed_at = datetime.now(_tz.utc)


@event.listens_for(Job.erp_submitted_at, "set")
def _stamp_first_erp_submit(target: Job, value, oldvalue, initiator) -> None:
    """The first ERP send is kept: only a job that has never been sent gets it."""
    if value is not None and target.erp_first_submitted_at is None:
        target.erp_first_submitted_at = value


@event.listens_for(Job.status, "set")
def _stamp_failed_at_on_status(target: Job, value, oldvalue, initiator) -> None:
    """The other way a job shows "Failed": job.status itself set to "failed" (the older ERP
    flow, a run stopped by hand, a run that crashed). Same rule as above."""
    if value == "failed" and oldvalue != "failed":
        from datetime import timezone as _tz

        target.erp_failed_at = datetime.now(_tz.utc)


@event.listens_for(Job, "after_update")
def _resolve_failure_reports_on_success(mapper, connection, target: Job) -> None:
    """R6 (2026-11-28): once a job is entered in the ERP, its ERP failure reports are history,
    not open problems - they are kept (why it failed, how often) but marked resolved, so "open"
    means something. Only on the change into "entered" (ai_submitted_at set)."""
    from sqlalchemy import inspect as _inspect

    hist = _inspect(target).attrs.ai_submitted_at.history
    if not hist.added or hist.added[0] is None or (hist.deleted and hist.deleted[0] is not None):
        return
    from app.models.job_failure import JobFailureReport

    tbl = JobFailureReport.__table__
    connection.execute(tbl.update().where(tbl.c.job_id == target.id, tbl.c.status == "open")
                       .values(status="resolved"))


class JobDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A real uploaded file fulfilling one of the template set's declared documents."""

    __tablename__ = "job_documents"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    template_document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # A slot can hold several files: three invoices are three rows here, all sharing one
    # template_document_id. file_index keeps them in a stable order (0 is the slot created
    # with the job); set_index says which invoice-set this file was paired into, and is
    # filled in AFTER extraction by matching invoice numbers - never by upload order,
    # because the operator can upload invoice 1 and packing list 3 in any sequence.
    file_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    set_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    original_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # "pdf" (every document until Excel-by-sheet existed: PDF/image, page images on disk) or
    # "excel": file_path is the original workbook and sheet_name the one sheet this document
    # is - read from its cells, never OCR'd or shown as page images (app/core/excel_intake.py).
    source_kind: Mapped[str] = mapped_column(String(10), nullable=False, default="pdf", server_default="pdf")
    sheet_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Raw OCR for this uploaded document, kept in the database rather than only in the
    # on-disk page cache: {"document","doc_type","page_count","pages":[...],"text"}.
    # Survives the uploads folder being cleared and can be queried.
    extracted_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The operator pressed "Approved and Proceed" on THIS document, on Data Extraction.
    # Reset to False whenever the job is (re-)extracted — a fresh read can change what is
    # on the page, so a stale approval must not carry over.
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # GK2's OWN independent approval of this document, on their separate re-review pass.
    # Deliberately a second column rather than reusing `approved` - GK1 and GK2 are two
    # separate sign-offs, so GK2 opening a job GK1 already approved must see everything as
    # unapproved from THEIR side and press through it themselves, not inherit GK1's ticks.
    gk2_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Has THIS slot-instance already been through one run_extraction pass. Set True the first
    # time it is extracted (bounced or not - see run_extraction's own ask_operator_required
    # check) and deliberately left True across a bounce (file_path/page_count cleared, this
    # flag is not), so a document reassigned back onto the same slot via
    # assign_unclassified_page is let through even if still missing a required field, rather
    # than bouncing forever with no way for the operator to accept it. A genuinely NEW file
    # (upload_job_document explicitly resets this to False even when reusing a just-emptied
    # slot, since that is a deliberate fresh attempt, not the drag-and-drop "accept the one I
    # already saw" recovery flow) is always validated again from scratch.
    extraction_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    job: Mapped["Job"] = relationship(back_populates="documents")


class UnmatchedUploadPage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One page from a smart-upload that the classifier could not confidently place in any
    of this job's template documents.

    OCR'd and saved to the database the moment it's read - BEFORE classification runs, not
    after - so an operator can still find and manually resolve it even if classification
    itself never ran or failed partway through. Previously a page like this was silently
    discarded along with the temp upload directory the instant smart-upload finished; this
    table is the only thing standing between "the classifier couldn't place it" and "the
    document is gone with no trace it ever existed."

    A row here means "still unresolved" - it is deleted the moment an operator assigns it to
    a real document slot (see assign_unclassified_page), at which point its content lives on
    as a normal JobDocument instead."""

    __tablename__ = "unmatched_upload_pages"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # 1-based position within that original file's own OCR'd pages - the same numbering
    # classify_document's own "pages" evidence already uses.
    # A heading the page is shown under in Unclassified - e.g. "Air Waybill" for the house
    # waybills of a consolidation, kept out of the slot because only the main folder's waybill
    # is used (email_puller's consolidation rule). None = ordinary Unclassified page.
    group_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Read as a reference document for a field (app/core/reference_document.py) - e.g. "Used for
    # Scheme Code (DEEC declaration)". Shown on the page in Document Capture; counted as a used
    # page, not an unclassified one, on the Billing page. None = an ordinary Unclassified page.
    used_for: Mapped[str | None] = mapped_column(String(100), nullable=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # The rendered page image, in this job's own permanent upload directory - never the
    # classify-time temp dir, which is still cleared exactly as before.
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    ocr_text: Mapped[str] = mapped_column(Text, nullable=False, default="")


class JobFieldValue(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An extracted (and optionally corrected) value for one configured field on this job."""

    __tablename__ = "job_field_values"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Nullable: a custom/computed field value has no mark or source document.
    mark_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("field_marks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    template_document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("template_documents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # WHICH uploaded file this value was read from. template_document_id only says which
    # SLOT (Invoice), and with three invoices in that slot their values were landing on top
    # of one another - three different invoice numbers all labelled the same thing, with no
    # way to tell them apart. set_index carries the pairing through to the workbook so a
    # product line stays attached to the invoice it was billed on.
    job_document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_documents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    set_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    custom_field_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("custom_fields.id", ondelete="CASCADE"), nullable=True, index=True
    )
    label_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 1-based line-item row this value came from; NULL for ordinary single-value fields.
    # Values sharing a row_index within a job come from the same physical table row, which
    # is what lets an ICEGATE ITEMS sheet be assembled correctly.
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extracted_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    # is_target_value fields only: what the field actually produced BEFORE a reference-table
    # lookup replaced it (a match) or blanked it (no match) - extracted_value shows the
    # looked-up outcome the operator should see, this preserves the original key so a later
    # correction can still be learned against the right value (see remember_reference).
    target_value_raw: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Where THIS value's own text was actually found on the real uploaded document at
    # extraction time (normalized 0-1, same scale as FieldMark.x/y/width/height) — a sliding-
    # window match of extracted_value against that document's own OCR word boxes (see
    # app.core.docai.locate_value_bbox). Deliberately separate from FieldMark's static
    # template-drawn box: every real document has its own layout, so the template's one-time
    # box is only right by coincidence. None when no confident match was found (a
    # reformatted value, a computed/custom field, a page read by vision fallback with no
    # OCR tokens) — the frontend shows no highlight rather than one that might be wrong.
    found_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    found_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    found_y: Mapped[float | None] = mapped_column(Float, nullable=True)
    found_width: Mapped[float | None] = mapped_column(Float, nullable=True)
    found_height: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Where an automatic value came from when it is not the plain reading - today only the
    # Indian Customs Tariff: "tariff_doc" (the document's own code, in the tariff), "tariff_ai"
    # (the AI's nearest tariff code), "tariff_fallback" (the subheading's "Other" code).
    # source_note says why, e.g. "Dump code 85371000 is not in the Indian Customs Tariff".
    value_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    job: Mapped["Job"] = relationship(back_populates="field_values")

    @property
    def value(self) -> str | None:
        return self.corrected_value if self.corrected_value is not None else self.extracted_value


class UnclassifiedFile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An Excel workbook (or the sheets of one) that came with a job but was not placed in any
    document slot - on the template's ignore list, not a customs document, unsure, or the same
    invoice as a PDF already placed. Kept so an operator can still assign it (a whole file or
    one sheet) to a slot, exactly like an Unclassified page; deleted once nothing is left.

    `sheets`: [{"name", "rows", "reason"}] - only the sheets still unassigned."""

    __tablename__ = "unclassified_files"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    sheets: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Read as a reference document for a field (see UnmatchedUploadPage.used_for).
    used_for: Mapped[str | None] = mapped_column(String(100), nullable=True)

