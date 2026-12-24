export interface Job {
  id: string;
  tenant_id: string;
  group_id: string;
  reference: string;
  status: string;
  stage?: string | null; // Documents | Verification | ERP Entry | Completed
  /** The single word for the job list and header — coarser than `stage` and the one to
   *  actually show: AI Processing, Ready for Review, Review in Progress, Ready for
   *  Submission, Submitted, Completed, Failed, Document Capture. */
  outer_status?: string | null;
  /** The consignee on this job's own documents - NOT the template's name. */
  customer_name?: string | null;
  /** Auto ERP Submission: sent to the ERP by the system straight after extraction, no review. */
  auto_erp_submitted?: boolean;
  /** The ERP branch it is entered on (template ERP script branch field, e.g. Bangalore). */
  erp_branch?: string | null;
  /** The House Bill of Lading number, read off this job's own documents - the Jobs list's own
   *  BL No column, between Job No and ETA. Null when this job's template never marks an
   *  "HBL No" field, or nothing has been read for it yet. */
  hbl_no?: string | null;
  /** "Sea Import", "Air Export" — worked out from the job's own values. Empty when the
   *  documents do not say. */
  mode?: string | null;
  /** The template's paper docket (sea_import / sea_export / air_import / air_export); null = none. */
  docket_format?: string | null;
  assigned_operator_id?: string | null;
  operator_name?: string | null;
  /** The operator sent the checklist to the client (phone swipe or web): when and who. */
  checklist_sent_at?: string | null;
  checklist_sent_by_name?: string | null;
  /** Who actually emailed this job in, while it is still genuinely unassigned - an
   *  informational hint for the Assigned To column, never a real assignment. Null the
   *  moment a real operator is assigned. */
  pulled_from_sender?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** When the job actually FINISHED, shown under the status badge. A different day from
   *  created_at more often than not, so it is NOT interchangeable with it: of the first four
   *  completed jobs in production, two finished on a later day than they were created.
   *  Null until the job completes. See Job.completed_at in the backend for why neither
   *  created_at nor updated_at could answer this. */
  completed_at?: string | null;
  /** When the ERP entry last failed - shown under the "Failed" badge. */
  erp_failed_at?: string | null;
  erp_submitted_at?: string | null;
  /** Set when status is "possible_duplicate" - the job this one's extracted data matched.
   *  duplicate_of_reference is the Job No to show in the popup; the id alone means nothing
   *  to an operator. */
  duplicate_of_job_id?: string | null;
  duplicate_of_reference?: string | null;
  /** A GK1-set target date ("YYYY-MM-DD"), edited from the Jobs list. null = not set. */
  eta_date?: string | null;
  /** See JobDetail - surfaced on the list too so a job silently missing its extracted data
   *  doesn't only show up once someone happens to open it. */
  needs_reextraction?: boolean;
  /** Which of the Jobs list's three left-side screens this job belongs on - "new" (Pre-Alert
   *  through anything short of the ERP submission actually running), "submitted" (the AI/ERP
   *  automation already went through; awaiting a human's confirmation), or "completed"
   *  (confirmed, or submitted the direct Submit Entry way). */
  category?: "new" | "submitted" | "completed";
  /** Names of the mandatory documents still missing, in template order - set only when
   *  outer_status is "Missing Documents". */
  missing_documents?: string[] | null;
}

/** One line of a job's history - what the Last updated popup lists. */
export interface JobEvent {
  id: string;
  status: string;
  /** What to CALL this status, sent by the server. The screen used to keep its own copy of
   *  these words and the two had drifted apart. Optional only for rows saved before it. */
  label?: string | null;
  /** The same CARGORA external-status words the Jobs list/job header badge shows (an
   *  approximation of what the badge read at this point in time - see the backend's own
   *  describe_external docstring for what it can't capture). Falls back to `label` when not
   *  sent (a row from before this existed). */
  external_label?: string | null;
  stage?: string | null;
  note?: string | null;
  at: string;
  /** How long this row's status lasted - until the next row, or until now for the most recent
   *  one. Optional only for a row from before this existed. */
  duration_minutes?: number | null;
}

export interface JobDocument {
  id: string;
  template_document_id: string;
  name: string;
  doc_type: string;
  is_uploaded: boolean;
  /** No file, but the template lets this document be entered by hand: its tab shows with no
   *  page image and its fields empty, typeable and never mandatory. */
  manual_entry?: boolean;
  page_count: number;
  /** A slot can hold several files — three invoices for one shipment. Position within it. */
  file_index: number;
  /**
   * Which invoice this file was paired into, matched on the invoice numbers the documents
   * carry. null means it covers the whole job (one bill of lading for all three invoices).
   */
  set_index: number | null;
  original_name: string | null;
  /** "excel" for a sheet read from its cells (no page images - shown as a table). */
  source_kind?: string;
  sheet_name?: string | null;
  /** Operator (GK1) pressed "Submit for Approval" on this document, on Data Extraction. */
  approved?: boolean;
  /** GK2's OWN independent approval of this document — separate from GK1's `approved`. */
  gk2_approved?: boolean;
  /** False = optional — Document Capture can complete without this document uploaded. */
  is_required?: boolean;
  /** This file's content changed since it was last read (a page cut out, a page added, a
   *  reupload) and nothing has re-read it since. Drives the Extract prompt on this document's
   *  own card - the job-level banner never said WHICH document it meant. */
  needs_reextraction?: boolean;
  /** Bumped whenever this slot's file is replaced - a same-slot delete+reupload reuses the
   *  SAME id and often the same page_count, so this is what tells the preview the file
   *  actually changed and its cached page images must be re-fetched, not reused. */
  updated_at: string;
}

export interface JobFieldValue {
  id: string;
  /** null for a value read straight off a document (identified by mark_id instead) - only a
   *  custom/computed field carries this. Used to find a PAIRED field's own value by id. */
  custom_field_id?: string | null;
  mark_id: string;
  template_document_id: string;
  document_name: string;
  label_name: string;
  extracted_value: string | null;
  corrected_value: string | null;
  value: string | null;
  /** Answers itself from the customer's reference sheet (a lookup); its own value counts
   *  as confirmed. Everything else needs the operator to confirm it, pre-filled or not. */
  self_filled?: boolean;
  /** Super Admin ticked this field as needing operator confirmation before ERP entry. */
  ask_operator?: boolean;
  /** false = optional: asked for, but never blocks Submit Entry. ask_operator AND
   *  ask_operator_required together - ignored entirely when ask_operator is false, same as
   *  the backend model's own column. NOT a general "is this mandatory" flag - see
   *  `mandatory` below for that. */
  ask_operator_required?: boolean;
  /** The mark/custom field's OWN ask_operator_required column, independent of ask_operator -
   *  undefined/true means mandatory, only an explicit false means optional. A plain
   *  document-read mark is never an "ask_operator" item (nothing to confirm by typing), but
   *  can still be mandatory in the sense that Submit for Approval on its own document must
   *  refuse to go through blank - this is what that check (and the mandatory *) use, not
   *  ask_operator_required above. */
  mandatory?: boolean;
  /** What the Super Admin told the operator to enter. */
  ask_operator_hint?: string | null;
  /** Which uploaded FILE this value was read from, and the invoice-set that file was
   *  paired into. A slot can hold several files, so the document name alone does not
   *  say which of three invoices a value came off. */
  job_document_id?: string | null;
  set_index?: number | null;
  /** For a COMPUTED field: the documents it reads. A computed value has no document of
   *  its own, so this is how it gets shown against the ones it came from. */
  source_document_ids?: string[];
  /** What produced the value: document | reference | computed | fixed. */
  origin?: "document" | "reference" | "computed" | "fixed";
  /** For a looked-up per-line code (CTH): WHICH key of the customer's reference sheet
   *  produced this exact value - "Part Code" or "Description". Absent whenever that cannot be
   *  said honestly: a value the operator typed, one learned from an earlier correction rather
   *  than read off the sheet, or a sheet not parsed into the cache yet. */
  lookup_source?: string | null;
  /** Indian Customs Tariff: tariff_doc / tariff_ai / tariff_fallback when the code is a suggestion. */
  value_source?: string | null;
  /** This box feeds an ERP country / currency code column: a search dropdown that saves the code. */
  erp_master?: "country" | "country_name" | "currency" | null;
  source_note?: string | null;
  /** Admin-settable - spans the full row in the job screen's two-column field grid instead of
   *  sharing it with whatever sits beside it. Undefined/false = half width, today's existing
   *  behavior for every field that predates this. */
  full_width?: boolean;
  /** Admin-settable - a quarter of the row (three or four short fields share one line). */
  quarter_width?: boolean;
  third_width?: boolean;
  /** Shown only when another field holds one of these values (backend app/core/show_if.py). */
  show_if?: { field: string; in: string[] } | null;
  /** Admin-settable - renders as a multi-line, auto-growing box instead of a single-line box
   *  scrolled sideways through. Undefined/false = single line, today's existing behavior for
   *  every field that predates this. */
  multiline?: boolean;
  /** Admin-settable - this field holds a date, so a calendar button sits beside its box. The
   *  box itself is unchanged: picking a day is a second way to set the same value, never a
   *  replacement for typing it. */
  date_picker?: boolean;
  /** date_picker only - the format a pick is written in when the box is EMPTY. A box that
   *  already holds a date keeps that value's own format instead, so a pick changes the date
   *  and nothing else. See utils/fieldDates.ts. */
  date_format?: string | null;
  /** Admin-settable - where this field sits, lowest-first, among its siblings under the same
   *  section heading. null/undefined falls back to the old hardcoded label-order list. */
  field_order?: number | null;
  /** 1-based line-item row, when this field repeats. */
  row_index?: number | null;
  /** FieldMark's static, one-time-drawn template position — NOT used for the highlight
   *  anymore (every real document has its own layout, so a fixed template box is only right
   *  by coincidence). Kept for reference only; see found_* below for the real thing. */
  mark_page?: number | null;
  mark_x?: number | null;
  mark_y?: number | null;
  mark_width?: number | null;
  mark_height?: number | null;
  /** Where this value's own text was actually found on THIS real document (normalized 0-1,
   *  an OCR word-box match) — what the Data Extraction screen highlights/scrolls to when
   *  this field is focused. null when extraction used the vision fallback (no OCR ran) or
   *  found no confident text match — show no highlight rather than guess. */
  found_page?: number | null;
  found_x?: number | null;
  found_y?: number | null;
  found_width?: number | null;
  found_height?: number | null;
  /** This custom field is paired with another one - the operator picks which one is right
   *  per row, and the pick writes into THIS field's own corrected value. See the backend's
   *  CustomField.paired_custom_field_id for the full picture. null = not paired. */
  paired_custom_field_id?: string | null;
  /** Heading shown above the two options, e.g. "CTH - pick which one is right for this
   *  line". Falls back to a generic heading when null/blank. */
  picker_heading?: string | null;
  /** Other custom_field ids that also get set to whichever value is picked, on the same
   *  row (e.g. RITC following the CTH pick). */
  sync_field_ids?: string[] | null;
  /** True when this field's rows are their OWN table - never meant to line up against any
   *  other per-row field on the job (a container count on the Bill of Lading has nothing to
   *  do with how many products are on the invoice). Used to keep such rows out of the
   *  Product Detail cards and their cross-document reference-sheet lookups. */
  standalone_multi_value?: boolean;
  /** standalone_multi_value only: heading to show above this group (e.g. "Container"),
   *  wordable per tenant/template. Falls back to label_name when null/blank. */
  standalone_group_heading?: string | null;
  /** What the operator sees instead of label_name, set by an admin - checked ahead of
   *  JobRunPage.tsx's own hardcoded label-override maps. null/blank falls back to those. */
  display_label?: string | null;
  /** Admin-settable format check, tested as `^(?:pattern)$` against the trimmed value -
   *  purely client-side, nothing enforced server-side. null = no restriction. */
  validation_pattern?: string | null;
  /** Auto-convert to UPPERCASE on save, independent of validation_pattern. */
  validation_uppercase?: boolean;
  /** Shown when validation_pattern fails. null = a generic auto-worded message. */
  validation_message?: string | null;
  /** This value is never shown on the job screen (product card or Dump Data) - it is still
   *  computed and written on every row exactly as normal, purely for something else to read
   *  later (e.g. an ERP script's own field mapping). See CustomField.hidden_from_capture. */
  hidden_from_capture?: boolean;
  /** A "Manual Entry" field (created from the ERP Script Recorder): a closed dropdown of
   *  exactly these choices instead of a free-text box. null = free text. */
  fixed_options?: string[] | null;
  /** How fixed_options renders: null/"plain" = a plain closed <select>; "search" = a
   *  searchable combobox, still pick-only; "search_free" = the same searchable combobox, but
   *  typing a value not in the list still saves it. Set once in the Wizard's Custom Tag modal. */
  dropdown_style?: "plain" | "search" | "search_free" | null;
  /** Which document's own tab this field is grouped under instead of Additional Details.
   *  null = Additional Details. */
  display_document_id?: string | null;
}

export type VerificationStatus = "match" | "mismatch" | "missing" | "review";

export interface VerificationRow {
  link_id: string;
  field_label: string;
  source_document: string;
  source_value: string | null;
  target_document: string;
  target_value: string | null;
  status: VerificationStatus;
  accepted: boolean;
}

/** The company at the top of a docket (Tenant.docket_letterhead). */
export interface DocketLetterhead {
  name?: string;
  short_name?: string;
  address_lines?: string[];
  email?: string;
  website?: string;
  phone?: string;
  /** data:image/...;base64,... */
  logo?: string;
  /** false = the docket may print without a scope ticked on each ADVANCE DETAILS row. */
  require_scopes?: boolean;
  /** Job field labels the docket's importer name is read from first, in order. */
  importer_fields?: string[];
}

export interface JobDetail {
  id: string;
  tenant_id: string;
  group_id: string;
  group_name: string;
  reference: string;
  status: string;
  /** "Sea Import", "Air Export" — worked out from the job's own values. */
  mode?: string | null;
  /** The template's paper docket (sea_import / sea_export / air_import / air_export); null = none. */
  docket_format?: string | null;
  /** Whether this job's customer has a bonded warehouse on file. Only then is the Bond
   *  documents button offered - otherwise the pack would have no bond, warehouse or licence. */
  has_bond_profile?: boolean;
  /** The ERP job number this job can be resubmitted into ("273") - set only when the job is in the
   *  ERP and its entry script can update an existing ERP job. */
  erp_resubmit_job_no?: string | null;
  /** The customer's own docket letterhead, or null = the docket's built-in one. */
  docket_letterhead?: DocketLetterhead | null;
  stage?: string | null;
  outer_status?: string | null;
  /** Names of the mandatory documents still missing, in template order - set only when
   *  outer_status is "Missing Documents". */
  missing_documents?: string[] | null;
  /** What came with the mail/upload but could NOT be read: password-protected zips (with the
   *  file names inside) and skipped files with the reason. Null when everything was read. */
  /** The ERP Excel was edited in the app and saved - it replaces the generated one. */
  erp_excel_edited?: { saved_by?: string | null; saved_at?: string | null; file?: string } | null;
  attachment_notes?: {
    skipped?: { path: string; reason: string }[];
    locked?: { path: string; files: string[] }[];
    /** Locked zips a saved password opened. */
    unlocked?: string[];
    /** True while the job is held "Waiting for Password" (nothing read yet). */
    held?: boolean;
    /** A zip over the template's limit: placed, extraction waits for Run extraction. */
    large_zip?: { size_mb: number; limit_mb: number };
    /** Run extraction queued on the large-job lane (one large job at a time). */
    lane_extract?: { requested_at: string; is_rerun?: boolean };
  } | null;
  assigned_operator_id?: string | null;
  operator_name?: string | null;
  /** Whether this job's template submits via a bulk Excel import (TemplateGroup.entry_mode)
   *  rather than typed-field browser automation - offer "Download as Excel" only here. */
  excel_entry?: boolean;
  /** The raw GK2 sign-off state: null | "pending" | "preparing_erp" | "entering_erp" |
   *  "submitted" | "failed". Use this, not outer_status, to tell "GK2 has this job" apart
   *  from an ordinary GK1 entry that also happens to read "Failed". */
  gk2_status?: string | null;
  /** True when this tenant has GK2 review turned off for this job's shipment type - GK1's own
   *  Final Submit for Approval went straight into the real ERP submission instead of a human
   *  GK2's queue. gk2_status alone can't tell this apart from "a GK2 actually reviewed this". */
  gk2_skipped?: boolean;
  auto_erp_submitted?: boolean;
  /** What Auto ERP Submission did (defaults filled) or why it held the job for manual review. */
  auto_erp_note?: string | null;
  /** The template's CTH fields only take Indian Customs Tariff codes. */
  customs_tariff_on?: boolean;
  /** Predictive, unlike gk2_skipped (only ever true AFTER GK1 has already submitted) - whether
   *  THIS job's shipment type currently needs GK2, known before Final Submit is pressed, so the
   *  button can say up front whether it's headed to GK2 or straight to the real ERP. */
  gk2_required?: boolean;
  /** Operator (GK1) pressed "Approved and Proceed" on Data Validation, for the current
   *  extraction. */
  validation_approved?: boolean;
  /** GK2's OWN independent approval of Data Validation — separate from GK1's
   *  `validation_approved`. */
  gk2_validation_approved?: boolean;
  /** GK1's IRN Documents Upload stage - set once an operator explicitly presses Approval for
   *  IRN or Skip. Persisted, unlike the old client-only "irnApproved" state. */
  irn_documents_done?: boolean;
  /** Which of the two IRN Documents Upload actions GK1 pressed - True for Approval for IRN,
   *  False for Skip (and for every job finished before this field existed). Drives whether
   *  the per-document DSC + IRN Number placeholder shows, and whether GK2's Final Approve &
   *  Proceed runs the real ERP submission or parks the job in "IRN Document Process". */
  irn_approval_requested?: boolean;
  /** A document was removed after this job was already extracted (an operator deleting the
   *  wrong file, or the custom-filter-page sweep stripping one that turned out to be junk-
   *  reference content) - its stale custom fields were cleared, and this asks for a fresh
   *  Extract. Cleared automatically the next time extraction runs. */
  needs_reextraction?: boolean;
  /** See Job - same meaning, for this job's own duplicate popup. */
  duplicate_of_job_id?: string | null;
  duplicate_of_reference?: string | null;
  eta_date?: string | null;
  created_at?: string | null;
  documents: JobDocument[];
  field_values: JobFieldValue[];
  verifications: VerificationRow[];
  all_checks_passed: boolean;
  erp_status?: string | null; // ok | partial | error | no_script | failed
  erp_final_url?: string | null;
  erp_log?: string[] | null;
  erp_screenshot?: string | null;
  erp_reason?: string | null;
  erp_failed_field?: string | null; // data field (label_name) the ERP rejected
  erp_failed_value?: string | null;
  /** Values, text and documents the ERP entry read back OUT of the ERP, keyed by the label
   *  the Super Admin gave them. Older runs stored a bare string. */
  erp_captured?: Record<string, CapturedItem | string> | null;
  /** Plain-words description of the screen the run stopped on, read by AI from a screenshot. */
  erp_diagnosis?: string | null; // the value that wasn't found in the ERP
  /** The ERP refused the Excel import: what to fix, per Cargora box (erp_rejection.py). */
  erp_help?: ErpHelp | null;
  /** ERP error code (Production Support's failure codes) while the last ERP run failed. */
  erp_failure_code?: string | null;
  erp_failure_number?: number | null;
  erp_failure_label?: string | null;
  erp_failure_fix?: string | null;
  /** Every earlier ERP failure of this job with its code - kept after a successful retry. */
  erp_failure_history?: { at: string | null; code: string; number?: number; label: string; reason: string }[];
  /** See Job.category. */
  category?: "new" | "submitted" | "completed";
  /** A human confirmed the AI/ERP automation actually submitted this job - see verifyJob.
   *  null = still awaiting that confirmation (only meaningful once category is "submitted";
   *  a job completed via the direct Submit Entry path has no verifier to show here). */
  erp_verified_at?: string | null;
  erp_verified_by_name?: string | null;
  /** Super Admin -> Screen Designer layouts, {template_document_id: layout}, for the documents
   *  of this job's template that have one. A document not listed keeps the default screen. */
  screen_layouts?: Record<string, ScreenLayout> | null;
  /** "Add row" sets 2, 3, ... of a product-card group:
   *  {group title: {"<set_index>|<row_index>": [{field label: value}, ...]}}. */
  line_extra_sets?: Record<string, Record<string, Record<string, string>[]>> | null;
}

/** "m:<FieldMark id>" (a field on the document) or "c:<CustomField id>" (a job-level field). */
export type ScreenLayoutRef = string;

/** Placement only - a field's own label/width/multi-line stay on the field. */
export interface ScreenLayout {
  sections: { id: string; title: string; fields: ScreenLayoutRef[] }[];
  product_card: {
    fields: ScreenLayoutRef[];
    /** add_row_fields: the group's fields an "Add row" repeats as Set 2, 3, ... on a product
     *  line (DEEC Details); its other fields are filled once per line. */
    groups: { id: string; title: string; fields: ScreenLayoutRef[]; add_row_fields?: ScreenLayoutRef[] }[];
  };
  /** Fields kept off the job screen on purpose - still extracted, saved and sent to the ERP. */
  hidden?: ScreenLayoutRef[];
}

/** The layout ref of one job field value - which placed field it is. */
export function screenLayoutRef(fv: { mark_id?: string | null; custom_field_id?: string | null }): ScreenLayoutRef | null {
  if (fv.mark_id) return `m:${fv.mark_id}`;
  if (fv.custom_field_id) return `c:${fv.custom_field_id}`;
  return null;
}

/** One thing picked out of the ERP during entry, shown on the operator's completed screen. */
export interface CapturedItem {
  label: string;
  value: string;
  kind: "value" | "text" | "document" | string;
  description?: string;
  file?: string | null;
  /** internal = reused in a later step only; output/both = shown to the operator. */
  usage?: "internal" | "output" | "both";
}

/** One thing to fix after the ERP refused the Excel import - see backend erp_rejection.py. */
export interface ErpHelpItem {
  field: string | null;
  display: string;
  erp_columns: string[];
  sheet: string;
  places: [number | null, number | null][];
  where: string;
  sent: string[];
  rules: string[];
  needs: string;
  example: string;
  suggest: string;
  fixable: boolean;
  support_reason: string | null;
  /** "excel" = there is no box on the job screen, but the ERP Excel has the cell. */
  support_action?: "excel" | null;
  field_value_ids: string[];
}

export interface ErpHelp {
  /** import_rejected = the ERP refused the Excel import; pre_check = Cargora stopped it
   *  before the ERP; field_rejected = the ERP's own screen would not keep one value. */
  kind: "import_rejected" | "pre_check" | "field_rejected";
  items: ErpHelpItem[];
  erp_rows: { sheet: string; column: string; invoice: number | null; product: number | null; rule: string; text: string }[];
  excel_edited: boolean;
  ai: boolean;
}
