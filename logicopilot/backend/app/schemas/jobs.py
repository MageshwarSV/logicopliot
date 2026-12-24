from typing import Literal
from datetime import datetime

from pydantic import Field, BaseModel, ConfigDict


class JobCreate(BaseModel):
    group_id: str
    reference: str | None = None  # auto-generated Job No when omitted


class DuplicateDecision(BaseModel):
    # "approve": a genuinely separate shipment - let it proceed as if never flagged.
    # "hold": no backend call needed at all — dismiss the popup client-side, the job stays
    # "possible_duplicate" for whenever someone comes back to it.
    # "delete": use the existing DELETE /jobs/{job_id} — no separate action here.
    decision: str  # "approve"


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    group_id: str
    reference: str
    status: str
    stage: str | None = None  # Documents | Verification | ERP Entry | Completed
    # The single word for the job list and header — coarser than `stage`, and the one that
    # should be shown to an operator. See _outer_status in api/v1/jobs.py for what maps to what.
    outer_status: str | None = None
    # Whose shipment this is, read off the job's own documents. The list column is headed
    # "Customer name" and was showing the TEMPLATE's name, which is a different thing: every
    # nokia(excel) job showed "nokia(excel)" whoever the consignee turned out to be.
    customer_name: str | None = None
    # Auto ERP Submission (app/core/auto_erp.py): sent to the ERP by the system, no review.
    auto_erp_submitted: bool = False
    # The ERP branch it is entered on (its template's ERP script branch field, e.g. Bangalore).
    erp_branch: str | None = None
    # The House Bill of Lading number, read off this job's own documents - its own list column,
    # between Job No and ETA. None when this job's template never marks an "HBL No" field, or
    # the job has nothing read for it yet.
    hbl_no: str | None = None
    # How the shipment travelled and which way — "Sea Import", "Air Export". Worked out from
    # the job's own values, so it is empty when the documents do not say rather than guessed
    # from the template's name.
    mode: str | None = None
    # The template's paper docket (TemplateGroup.docket_format); None = this job has no docket.
    docket_format: str | None = None
    assigned_operator_id: str | None = None
    # Whoever created the job (a logged-in Operator), or failing that whoever a mail pull
    # routed it to — the list column is for Admin/Super Admin only, so they can see which
    # operator a job actually belongs to without opening it.
    operator_name: str | None = None
    # Who actually emailed this job in, while it is still genuinely unassigned - the Assigned
    # To column's own informational hint, never a stand-in for a real operator assignment and
    # never shown once one exists (see _pulled_from_sender in api/v1/jobs.py).
    pulled_from_sender: str | None = None
    # The operator sent the checklist to the client (phone swipe or web) - Job.checklist_sent_at.
    checklist_sent_at: datetime | None = None
    checklist_sent_by_name: str | None = None
    # The operator's list shows when a job last moved, so these have to leave the API. They
    # exist on the row already - they simply were never returned.
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # When the job actually FINISHED, which is a different day from created_at more often than
    # not. Shown under the "AI - ERP Submitted"/"Completed" badge on the Jobs list, and the
    # date the Manager app counts a completed job against. See Job.completed_at for why
    # neither created_at nor updated_at could be used for this.
    completed_at: datetime | None = None
    # When the ERP entry last failed - shown under the "Failed" badge. See Job.erp_failed_at.
    erp_failed_at: datetime | None = None
    # When the job was last sent to the ERP - the date ERP Failed Jobs filters and orders on.
    erp_submitted_at: datetime | None = None
    # Set when status is "possible_duplicate" - the job whose extracted data this one's
    # checksum matched. duplicate_of_reference is the human-readable Job No for the popup
    # ("this looks like JOB-1E928B") - the id alone means nothing to an operator.
    duplicate_of_job_id: str | None = None
    duplicate_of_reference: str | None = None
    # GK1-set target date ("YYYY-MM-DD"), edited from the Jobs list - drives the ETA boxes on
    # the operator dashboard. None = no target date set.
    eta_date: str | None = None
    # See Job.gk2_status - exposed here (unlike before) so the IRN Pending list can be filtered
    # to and recognise "irn_document_process" without opening each job individually.
    gk2_status: str | None = None
    # See Job.needs_reextraction - surfaced on the list too so a job silently missing its
    # extracted data (a document was removed after the fact) doesn't only show up once
    # someone happens to open it.
    needs_reextraction: bool = False
    # Which of the three Jobs-list screens this job belongs on - "new" (Pre-Alert through
    # anything short of the ERP submission actually running), "submitted" (the AI/ERP
    # automation already went through gk2_status "submitted"; awaiting a human's
    # confirmation), or "completed" (confirmed, or submitted the direct Submit Entry way,
    # which needs no separate confirmation). See _job_category in api/v1/jobs.py.
    category: str = "new"
    # Names of the mandatory documents this job still has not received, in template order -
    # populated only when outer_status is "Missing Documents" (empty/None otherwise). See
    # _missing_mandatory_documents in api/v1/jobs.py - shown wherever the status itself is,
    # so an operator never has to open the job just to find out WHICH document is missing.
    missing_documents: list[str] | None = None


class JobCategoryCounts(BaseModel):
    """How many jobs sit in each of the four Jobs-list screens, under the same tenant/role
    visibility list_jobs itself applies - the left-side nav's own badge counts. The old,
    separate "completed" (ERP Verified Jobs) bucket was removed (2026-11-10) - a submitted
    entry counts the same whether or not it has also been verified."""
    new: int = 0
    missing: int = 0
    failed: int = 0
    submitted: int = 0


class JobActivityDay(BaseModel):
    """One calendar day's worth of activity for the Job Activity Dashboard chart - how many
    jobs arrived that day (created_at) next to how many were submitted to the ERP that day
    (completed_at, as the Jobs list and sidebar date them). Both are historical events tied to a specific day, unlike the live-status
    "New Jobs"/"ERP Submitted Jobs" sidebar badges above, which answer "what's true right now"
    and have no meaning once attributed to a day that has already passed."""
    date: str
    new_jobs: int = 0
    erp_submitted_jobs: int = 0


class JobActivityChartOut(BaseModel):
    days: list[JobActivityDay]
    # Jobs that arrived in this month and have not reached the ERP yet (see job_activity_chart).
    pending_jobs: int = 0


class JobEventOut(BaseModel):
    """One line of a job's history, for the popup behind the Last updated column."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    # What to CALL that status. The screen had its own copy of this mapping and the two had
    # already drifted: the popup's heading said "Extracting" while the line underneath it said
    # "-> Extracting the documents", for the same event. One set of words, sent with the event.
    label: str | None = None
    # The same CARGORA external-status words the Jobs list/job header badges show (see
    # app/db/job_history.describe_external) - an approximation of what the badge read at this
    # point in time, since not everything the live badge reads is captured per event. `label`
    # above is kept, unchanged, for anything still reading the old internal wording.
    external_label: str | None = None
    stage: str | None = None
    note: str | None = None
    at: datetime
    # Minutes this row's status lasted - until the next row, or until now for the most recent
    # one (so a job stuck on one status shows how long it has been there).
    duration_minutes: float | None = None


class JobDocumentOut(BaseModel):
    id: str
    template_document_id: str
    name: str
    doc_type: str
    is_uploaded: bool
    page_count: int
    # A slot can hold several files. file_index orders them; set_index says which invoice
    # this one was paired into (None = it covers the whole job, e.g. one bill of lading for
    # all three invoices); original_name is what the operator recognises it by.
    file_index: int = 0
    set_index: int | None = None
    original_name: str | None = None
    # "excel" for a sheet read from its cells (no page images - shown as a table), else "pdf".
    source_kind: str = "pdf"
    sheet_name: str | None = None
    # The raw OCR this document was read from, per page. Stored since the "save the extracted
    # OCR" change but never returned, which left no way to tell a genuine extraction fault
    # from the document simply having been read badly.
    extracted_json: dict | None = None
    # Operator (GK1) pressed "Submit for Approval" on this document, on Data Extraction.
    approved: bool = False
    # GK2's OWN independent approval of this document — see JobDocument.gk2_approved.
    gk2_approved: bool = False
    # False = this document is optional — Document Capture can complete without it.
    # True when this is a document with NO file that the template lets be entered by hand
    # (TemplateDocument.manual_entry_when_missing) - the screen shows its tab with no page
    # image and its fields empty, typeable and never mandatory.
    manual_entry: bool = False
    is_required: bool = True
    # This file's content changed since it was last read (a page cut out, a page added, a
    # reupload) and nothing has re-read it since - every one of those paths clears
    # extracted_json, which is what this is derived from. Only ever true on a job that HAS
    # been extracted at least once; on a job still in draft nothing has been read yet, so
    # "stale" would be meaningless. Drives the Extract prompt on this document's own card -
    # the job-level Job.needs_reextraction banner never said WHICH document it meant.
    needs_reextraction: bool = False
    # Bumped whenever this slot's file is replaced (delete + reupload reuses the SAME row/id
    # when it was the only file in the slot - see _remove_document_file) - the frontend keys
    # its page-image fetch on this too, not just id+page_count, which stay identical across a
    # same-slot reupload and would otherwise keep showing the PREVIOUS file's cached pages.
    updated_at: datetime


class JobFieldValueOut(BaseModel):
    id: str
    # None for a value read straight off a document (identified by mark_id instead) - only
    # a custom/computed field carries this. Needed so the frontend can find a PAIRED field's
    # own value by id (see paired_custom_field_id below) rather than guessing from label text,
    # which a Super Admin can name however they like.
    custom_field_id: str | None = None
    mark_id: str | None = None
    template_document_id: str | None = None
    document_name: str
    label_name: str
    extracted_value: str | None
    corrected_value: str | None
    value: str | None
    is_custom: bool = False
    # Mirrors FieldMark.ask_operator so the operator page knows what to prompt for.
    ask_operator: bool = False
    # ask_operator AND ask_operator_required together - "of the asked fields, which ones
    # actually block Submit Entry" (see _unanswered_operator_fields/required_ids in jobs.py).
    # Ignored entirely when ask_operator is False, same as the model's own column - this is
    # NOT a general "is this field mandatory" flag; see `mandatory` below for that.
    ask_operator_required: bool = True  # False = optional, never blocks Submit Entry
    ask_operator_hint: str | None = None
    # The mark/custom field's OWN ask_operator_required column, read directly - independent of
    # ask_operator. Submit for Approval's own per-document check (and the mandatory-field *)
    # use THIS, not ask_operator_required above: a plain document-read mark is never an
    # "ask_operator" item (nothing to confirm by typing - it's read straight off the page), but
    # can still be mandatory in the sense that pressing Submit for Approval on its own document
    # must refuse to go through blank. Found live: every Bill of Lading mark has
    # ask_operator=False, which silently zeroed ask_operator_required above for all of them -
    # a document-level mandatory check built against that field never fired.
    mandatory: bool = True
    # This field answers itself — a lookup from the customer's own reference sheet. The submit
    # gate accepts its value without a typed confirmation, and the screen must apply the SAME
    # rule or the button and the server disagree about whether the job can go. Everything else
    # marked "ask the operator" needs the operator to actually confirm it, however it was
    # pre-filled — which is the point of pre-filling a value that changes each year.
    self_filled: bool = False
    # WHICH uploaded file this value was read from, and which invoice-set that file belongs
    # to. template_document_id only names the slot, so with three invoices on one job the
    # extraction screen could not tell their values apart to show them beside the right page.
    job_document_id: str | None = None
    set_index: int | None = None
    # For a COMPUTED field: the documents it was told to read. A computed value has no mark
    # and no document of its own, so without this it belonged to no screen and was shown
    # nowhere — a dozen of nokia's fields were invisible. Empty list = every document.
    source_document_ids: list[str] = []
    # "document" | "reference" | "computed" | "fixed" — what produced this value.
    origin: str = "document"
    # 1-based table row this value came from; None for ordinary fields.
    row_index: int | None = None
    # Where this value's mark sits on its own document, straight off FieldMark - lets Data
    # Extraction highlight/scroll to the exact spot on the page preview when this field is
    # focused. None when there's no mark (custom/computed field); a mark saved as a
    # zero-area "no region" sentinel (see the cross-document-copy path in field_marks.py)
    # still reports mark_page but width/height of 0, so the frontend knows to skip drawing.
    mark_page: int | None = None
    mark_x: float | None = None
    mark_y: float | None = None
    mark_width: float | None = None
    mark_height: float | None = None
    # Where this value's own text was actually FOUND on this real uploaded document (a
    # sliding-window OCR-token match, see app.core.docai.locate_value_bbox) - this, not
    # mark_*, is what Data Extraction should highlight against. Every real document has its
    # own layout, so FieldMark's one-time template box is only right by coincidence; this is
    # per-document. None when extraction ran on a vision-fallback page (no OCR at all) or
    # found no confident text match - the frontend shows no highlight rather than guess.
    found_page: int | None = None
    found_x: float | None = None
    found_y: float | None = None
    found_width: float | None = None
    found_height: float | None = None
    # This custom field is paired with another one (see CustomField.paired_custom_field_id) -
    # denormalized onto every value of THIS field so the frontend can render the picker
    # without a separate lookup. None for a field that isn't paired with anything.
    paired_custom_field_id: str | None = None
    picker_heading: str | None = None
    sync_field_ids: list[str] | None = None
    # True when this field's rows are their OWN table - never meant to line up against any
    # other per-row field on the job (FieldMark.standalone_multi_value, or a custom field
    # ticked multi_value_from_document). A container count on the Bill of Lading has nothing
    # to do with how many products are on the invoice; the job screen uses this to keep such
    # rows out of the Product Detail cards and their cross-document reference-sheet lookups.
    standalone_multi_value: bool = False
    # standalone_multi_value only: the heading to show above this group (e.g. "Container"),
    # from FieldMark.standalone_group_heading - wordable per tenant/template. None/blank
    # falls back to the field's own label_name.
    standalone_group_heading: str | None = None
    # What the operator sees instead of label_name, from FieldMark.display_label /
    # CustomField.display_label - set once by an admin, checked ahead of JobRunPage.tsx's own
    # hardcoded FIELD_LABEL_OVERRIDES_BY_DOC_TYPE/BY_GROUP maps. None/blank falls back to those.
    display_label: str | None = None
    # Denormalized from CustomField.hidden_from_capture's own docstring - this value is never
    # shown on the job screen (product card or Dump Data), only ever written for something
    # else to read later. True only for a custom field; a mark-sourced value is always False.
    hidden_from_capture: bool = False
    # A "Manual Entry" field (see CustomField.fixed_options's own docstring) - a closed
    # dropdown of exactly these choices instead of a free-text box. None = free text,
    # unchanged for every field that predates this.
    fixed_options: list[str] | None = None
    # fixed_options only: null/"plain" | "search" | "search_free" - see CustomField.dropdown_style.
    dropdown_style: str | None = None
    # Admin-settable format check + auto-uppercase - see FieldMark.validation_pattern's own
    # docstring. Purely client-side; nothing enforced server-side by this field.
    validation_pattern: str | None = None
    validation_uppercase: bool = False
    validation_message: str | None = None
    # Which document's own tab to group this field under instead of Additional Details -
    # None (every field that predates this) means Additional Details, today's only behavior.
    display_document_id: str | None = None
    # For a looked-up per-line code (CTH): WHICH key of the customer's reference sheet
    # produced the value on screen - "Part Code" or "Description". None whenever that cannot
    # be said honestly: an operator's own typed value, a value learned from an earlier
    # correction rather than read off the sheet, or a sheet not parsed into the cache yet.
    lookup_source: str | None = None
    # Indian Customs Tariff (app/core/customs_tariff_jobs.py): "tariff_doc" / "tariff_ai" /
    # "tariff_fallback" when the code on screen is the tariff's suggestion (to be confirmed),
    # and why - e.g. "Dump code 85371000 is not in the Indian Customs Tariff."
    value_source: str | None = None
    # "country" | "currency" when this box feeds an ERP column that needs that code - the job
    # screen shows a search dropdown that saves the code (app/core/erp_rules.master_by_label).
    erp_master: str | None = None
    source_note: str | None = None
    # Admin-settable - spans the full row in the job screen's two-column field grid instead of
    # sharing it with whatever sits beside it. See FieldMark.full_width's own docstring. False
    # (half width) is today's existing behavior for every field that predates this column.
    full_width: bool = False
    # Admin-settable - a quarter of the row (see FieldMark.quarter_width).
    quarter_width: bool = False
    third_width: bool = False
    # Shown only when this condition holds - see app/core/show_if.py.
    show_if: dict | None = None
    # Admin-settable - renders as a multi-line, auto-growing box instead of a single-line box
    # scrolled sideways through. See FieldMark.multiline's own docstring. False (single line)
    # is today's existing behavior for every field that predates this column.
    multiline: bool = False
    # Admin-settable - this field holds a date, so the job screen puts a calendar button beside
    # its box. See FieldMark.date_picker's own docstring. The box itself is unchanged: picking
    # a day is a second way to set the same value, never a replacement for typing it.
    date_picker: bool = False
    # date_picker only - the format a pick is written in when the box is EMPTY. None means
    # day-first DD/MM/YYYY. A box that already HAS a value ignores this and keeps that value's
    # own format, so a pick changes the date and nothing else.
    date_format: str | None = None
    # Admin-settable - where this field sits, lowest-first, among its siblings under the same
    # section heading. See FieldMark.field_order's own docstring. None falls back to whatever
    # position the old hardcoded FIELD_GROUPS_BY_DOC_TYPE label-order list already gives it.
    field_order: int | None = None


class VerificationRow(BaseModel):
    link_id: str
    field_label: str
    source_document: str
    source_value: str | None
    target_document: str
    target_value: str | None
    status: str  # match | mismatch | missing | review
    accepted: bool = False


class VerificationDecision(BaseModel):
    link_id: str
    accept: bool  # True = accept this row, False = un-accept


class JobDetailOut(BaseModel):
    # The ERP job number this job can be resubmitted into ("273"), or None: set only when the job
    # is in the ERP and its entry script can update an existing ERP job (core/erp_resubmit.py).
    erp_resubmit_job_no: str | None = None
    # The company at the top of this job's docket (Tenant.docket_letterhead), or None = the
    # docket's built-in letterhead.
    docket_letterhead: dict | None = None
    # Whether this job's customer has a bonded warehouse on file. The job screen shows its
    # Bond documents button only when they do - see core/bond_documents.has_profile.
    has_bond_profile: bool = False
    id: str
    tenant_id: str
    group_id: str
    group_name: str
    reference: str
    status: str
    stage: str | None = None
    outer_status: str | None = None
    # Names of the mandatory documents this job still has not received - same meaning as on
    # JobOut, populated only when outer_status is "Missing Documents".
    missing_documents: list[str] | None = None
    # What came with the mail/upload but could not be read (see Job.attachment_notes).
    attachment_notes: dict | None = None
    # The ERP Excel was edited in the app and saved (app/core/erp_excel_edit.py): who, when.
    erp_excel_edited: dict | None = None
    mode: str | None = None
    docket_format: str | None = None
    # Same meaning as on JobOut - who this job is assigned to, and their name, so the Jobs
    # list's assign dropdown reflects a change immediately without waiting for its own
    # separate list refresh to land.
    assigned_operator_id: str | None = None
    operator_name: str | None = None
    # Whether this job's template submits via a bulk Excel import (TemplateGroup.entry_mode)
    # rather than typed-field browser automation - lets the screen offer "Download as Excel"
    # only where there is a workbook to download.
    excel_entry: bool = False
    # The raw GK2 sign-off state (see Job.gk2_status: None, pending, preparing_erp,
    # entering_erp, submitted, failed) - outer_status turns this into a display word, but the
    # screen needs the raw value too: "Failed" reads identically whether it came from GK2's own
    # run or from an ordinary GK1 entry that never went near GK2, and only this field tells
    # those apart (GK1's side must not show "waiting on GK2" for a job GK2 never saw).
    gk2_status: str | None = None
    # True when this tenant has GK2 review turned off for this job's shipment type (see
    # Tenant.gk2_required_by_mode) - GK1's own Final Submit for Approval went straight into
    # the real ERP submission instead of a human GK2's queue. gk2_status alone can't tell this
    # apart from "a GK2 actually reviewed this": it goes straight from None to "preparing_erp"
    # either way.
    gk2_skipped: bool = False
    # Auto ERP Submission: sent by the system straight after extraction, and what it did (the
    # defaults it filled) or why it held the job for manual review.
    auto_erp_submitted: bool = False
    auto_erp_note: str | None = None
    # The template's CTH fields only take Indian Customs Tariff codes (TemplateGroup.use_customs_tariff).
    customs_tariff_on: bool = False
    # Predictive - whether THIS job's shipment type currently needs GK2 (see
    # Tenant.gk2_required_by_mode), computed fresh on every read. Unlike gk2_skipped (only ever
    # set once GK1 has already submitted), this is known before Final Submit is pressed, so
    # GK1's own screen can say up front whether it's headed to GK2 or straight to the real ERP.
    gk2_required: bool = True
    # Operator (GK1) pressed "Approved and Proceed" on Data Validation, for the current
    # extraction.
    validation_approved: bool = False
    # GK2's OWN independent approval of Data Validation — see Job.gk2_validation_approved.
    gk2_validation_approved: bool = False
    # GK1's IRN Documents Upload stage - see Job.irn_documents_done.
    irn_documents_done: bool = False
    # Which of the two IRN Documents Upload actions GK1 pressed - see Job.irn_approval_requested.
    irn_approval_requested: bool = False
    # See Job.needs_reextraction - a document was removed after this job was already
    # extracted (an operator deleting the wrong file, or the custom-filter-page sweep
    # stripping one that turned out to be junk-reference content); its stale custom fields
    # were cleared, and pressing Extract again is what this is asking for.
    needs_reextraction: bool = False
    # See JobOut - same meaning, for the single-job screen's own duplicate popup.
    duplicate_of_job_id: str | None = None
    duplicate_of_reference: str | None = None
    eta_date: str | None = None
    # When this job was created - the E-Docket's "Documents Received on" reads this (the
    # same moment the Jobs list's own "Date" column shows), rather than asking the operator
    # to retype a date the system already has.
    created_at: datetime | None = None
    documents: list[JobDocumentOut]
    field_values: list[JobFieldValueOut]
    verifications: list[VerificationRow]
    all_checks_passed: bool
    # Assembled {document -> {label: value}} snapshot, mirroring jobs.extracted_keyouted_data.
    extracted_keyouted_data: dict | None = None
    # Filled in by Submit Entry: outcome of replaying the ERP script.
    erp_status: str | None = None  # ok | error | no_script | failed
    erp_final_url: str | None = None
    erp_log: list[str] | None = None
    erp_screenshot: str | None = None  # base64 PNG proof of the final ERP page
    erp_reason: str | None = None
    erp_failed_field: str | None = None  # data field (label_name) whose value the ERP rejected
    erp_failed_value: str | None = None  # the value that wasn't found in the ERP
    # Values read back OUT of the ERP — the reference it generated (Bill of Entry number,
    # acknowledgement). Persisted on the job, so it survives past the response.
    erp_captured: dict | None = None
    # What the AI saw on the screen where the run stopped, in plain words for the operator.
    erp_diagnosis: str | None = None
    # The ERP refused the Excel import: what to fix, per Cargora box (erp_rejection.build_help).
    erp_help: dict | None = None
    # ERP error code (Production Support's failure codes) of the run that failed now, and every
    # earlier ERP failure of this job with its code - see jobs._erp_failure_codes.
    erp_failure_code: str | None = None
    erp_failure_number: int | None = None
    erp_failure_label: str | None = None
    erp_failure_fix: str | None = None
    erp_failure_history: list[dict] = []
    # See JobOut.category.
    category: str = "new"
    # A human confirming the AI/ERP automation actually submitted this job - see
    # Job.erp_verified_at. None = still awaiting that confirmation (only meaningful once
    # category is "submitted"; a job that reached "completed" via the direct Submit Entry
    # path instead has no verifier to show here).
    erp_verified_at: datetime | None = None
    erp_verified_by_name: str | None = None
    # Screen Designer layouts for this job's template documents that have one:
    # {template_document_id: layout}. A document missing here uses the default screen.
    screen_layouts: dict | None = None
    # "Add row" sets 2, 3, ... of a product-line group - see Job.line_extra_sets.
    line_extra_sets: dict | None = None


class FieldValueCorrect(BaseModel):
    corrected_value: str


class FieldValueBulkItem(BaseModel):
    id: str
    value: str


class FieldValuesBulk(BaseModel):
    """Many product-line values of one job saved in ONE request - the bulk update windows
    (Bulk Update PQU, Apply CTH, Apply Country, IGST Levy Sr No). See correct_field_values_bulk."""
    updates: list[FieldValueBulkItem] = Field(..., min_length=1, max_length=20000)


class CarryAcrossRows(BaseModel):
    """Apply one operator action to EVERY product line of a job, in one request.

    An invoice's lines are usually all the same commodity, so a CTH chosen or typed on one
    line is nearly always right for the rest. Doing that a line at a time meant one request
    per line plus one per field it syncs to - close to three hundred on a 144-line invoice,
    with the card showing "saving…" throughout.

    `mode` says WHAT carries:
      "pick"  - every line switches to its OWN value from that side of the pairing. The lines
                do not all end up with the same code: line 7 takes line 7's document reading,
                not line 1's. Only which SIDE wins carries across.
      "value" - every line that was merely following along takes this one typed value.
    """

    custom_field_id: str
    mode: Literal["pick", "value"]
    # mode="pick" only.
    which: Literal["primary", "other"] | None = None
    # mode="value" only. `previous` is what the edited box held BEFORE the edit, and is what
    # tells a line that was merely following the old value apart from one somebody
    # deliberately set to something different - the latter keeps its own.
    value: str | None = None
    previous: str | None = None
    # Which invoice's lines to carry across - the set of the invoice open on screen (blank set
    # = 1, the same normalization the per-row writes use). A job with two invoices has two
    # line 1s; without this, a CTH picked or typed on Invoice 1 rewrote Invoice 2 as well.
    # None = every line on the job, for any caller that does not send it.
    set_index: int | None = None
    # mode="value" only. A carry never overwrites a line an operator typed into by hand, and
    # by default it does not overwrite a line an EARLIER carry already filled either - that
    # second rule is what stops one correction from undoing the last one (see
    # carry_across_rows for the incident it comes from). Set only by the deliberate "replace
    # it on the other N lines too" button the screen offers when a carry finds nothing left
    # to fill: the operator carried the wrong code and is fixing it everywhere on purpose.
    overwrite_carried: bool = False


class AvailableGroup(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    name: str
    status: str
    # Which transport mode this template is for (app/core/modes.py) — set at creation, or
    # afterwards via PATCH /template-groups/{id}/mode.
    mode: str | None = None
    pull_email: str | None = None
    pull_operator_id: str | None = None
    # Excel by sheet - see TemplateGroup.excel_mode / excel_ignore_patterns.
    excel_mode: str = "legacy"
    excel_ignore_patterns: list[str] | None = None
    auto_extract: bool = True
    large_zip_hold: bool = False
    large_zip_mb: int = 5
    large_job_lane: bool = False
    large_doc_count: int = 30
    use_customs_tariff: bool = False
    docket_format: str | None = None
