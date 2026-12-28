import { apiClient } from "./client";
import type { Job, JobDetail, JobEvent, JobFieldValue } from "../types/jobs";

export interface AvailableGroup {
  id: string;
  tenant_id: string;
  name: string;
  status: string;
  /** Which transport mode this template is for — see MODES in types/onboarding.ts. */
  mode?: string | null;
  pull_email?: string | null;
  pull_operator_id?: string | null;
  /** How Excel files are handled: "legacy" (converted to PDF) or "sheet" (read per sheet). */
  excel_mode?: string;
  /** Excel file names that are never documents; null = the built-in defaults. */
  excel_ignore_patterns?: string[] | null;
  /** Off: documents are read, classified and placed; extraction waits for Extract. */
  auto_extract?: boolean;
}

export async function listAvailableGroups(): Promise<AvailableGroup[]> {
  const { data } = await apiClient.get<AvailableGroup[]>("/available-groups");
  return data;
}

export interface ListJobsOptions {
  /** Only honoured for super_admin/admin, who see every tenant by default; every other role
   *  is always forced to their own tenant regardless. */
  tenantId?: string;
  /** Omit both to get everything in one call (what the dashboard's own box counts need).
   *  Given, the Jobs list pages through in batches instead of loading it all at once. */
  limit?: number;
  offset?: number;
  /** Matches one of the operator dashboard's boxes server-side — "pending" | "eta" |
   *  "approval", with bucket "today" | "week" | "month" | "all". Set together, from a box's
   *  own onClick, so the list shows exactly what was counted. */
  group?: string;
  bucket?: string;
  /** IrnPendingPage's own filter - jobs GK2 has parked in "IRN Document Process". See
   *  Job.gk2_status; independent of group/bucket. */
  gk2Status?: string;
  /** The Jobs list's own left-side screen - "new" | "missing" | "failed" | "submitted" |
   *  "completed". See Job.category / _category_condition in api/v1/jobs.py. Omitted (the
   *  default) returns every category, same as before this existed. */
  category?: string;
}

export async function listJobs(options: ListJobsOptions = {}): Promise<Job[]> {
  const { tenantId, limit, offset, group, bucket, gk2Status, category } = options;
  const { data } = await apiClient.get<Job[]>("/jobs", {
    params: {
      ...(tenantId ? { tenant_id: tenantId } : {}),
      ...(limit != null ? { limit, offset: offset ?? 0 } : {}),
      ...(group ? { group, bucket: bucket ?? "all" } : {}),
      ...(gk2Status ? { gk2_status: gk2Status } : {}),
      ...(category ? { category } : {}),
    },
  });
  return data;
}

/** Badge counts for the Jobs list's four left-side screens, under the caller's own
 *  tenant/role visibility - see GET /jobs/category-counts. The old, separate "completed"
 *  (ERP Verified Jobs) bucket was removed (2026-11-10) - a submitted entry counts the same
 *  whether or not it has also been verified. */
export interface JobCategoryCounts {
  new: number;
  missing: number;
  failed: number;
  submitted: number;
}

/** Mirrors the Jobs list's own client-side filters exactly (JobsPage.tsx) - omitted (the
 *  default) counts every job, unchanged from before these existed. dateFrom/dateTo are
 *  quickRange's own already-resolved "YYYY-MM-DD" strings, not the raw quick filter value. */
export interface JobCategoryCountFilters {
  dateFrom?: string;
  dateTo?: string;
  assignedTo?: string;
  customer?: string;
  status?: string;
  shipmentType?: string;
  /** The ERP branch a job is entered on (Jobs list ERP Branch filter). */
  erpBranch?: string;
}

export async function getJobCategoryCounts(filters?: JobCategoryCountFilters): Promise<JobCategoryCounts> {
  const { data } = await apiClient.get<JobCategoryCounts>("/jobs/category-counts", {
    params: {
      date_from: filters?.dateFrom || undefined,
      date_to: filters?.dateTo || undefined,
      assigned_to: filters?.assignedTo || undefined,
      customer: filters?.customer || undefined,
      status: filters?.status || undefined,
      shipment_type: filters?.shipmentType || undefined,
      erp_branch: filters?.erpBranch || undefined,
    },
  });
  return data;
}

/** One calendar day's worth of the Job Activity Dashboard chart - see GET /jobs/activity-chart.
 *  A historical "what happened that day" count (created_at / ai_submitted_at), not the same
 *  thing as JobCategoryCounts' live "what's true right now" badges above. */
export interface JobActivityDay {
  date: string;
  new_jobs: number;
  erp_submitted_jobs: number;
}

export async function getJobActivityChart(
  month: string,
  assignedTo?: string,
): Promise<{ days: JobActivityDay[]; pendingJobs: number }> {
  const { data } = await apiClient.get<{ days: JobActivityDay[]; pending_jobs?: number }>(
    "/jobs/activity-chart",
    { params: { month, assigned_to: assignedTo || undefined } },
  );
  // pending_jobs = jobs that arrived this month and have not reached the ERP yet, counted on
  // the server. Not new minus submitted: those are two different sets of jobs.
  return { days: data.days, pendingJobs: data.pending_jobs ?? 0 };
}

/** How far through its steps a run has got. `total` is 0 when nothing knows the length yet -
 *  a bar drawn off nothing is worse than no bar, so the screen leaves it out in that case. */
export interface RunProgress {
  done: number;
  total: number;
  percent: number;
}

export interface LiveRun {
  live: boolean;
  status: string;
  screenshot?: string | null;
  log: string[];
  progress?: RunProgress | null;
}

/** Where a running ERP entry has got to - the screen it is on, and the log so far. */
export async function jobLive(jobId: string): Promise<LiveRun> {
  const { data } = await apiClient.get<LiveRun>(`/jobs/${jobId}/live`);
  return data;
}

/** How far OCR has got on a job a single-template mailbox just created, before any document
 *  has landed in a slot - see app/core/email_progress.py. `active: false` once OCR has
 *  finished (classification has started, or the job already has documents) - poll this
 *  while a job has no uploaded documents yet instead of leaving Document Capture looking
 *  frozen for however long reading every page takes. */
export interface PullProgress {
  active: boolean;
  done?: number;
  total?: number;
  eta_seconds?: number | null;
}

export async function jobPullProgress(jobId: string): Promise<PullProgress> {
  const { data } = await apiClient.get<PullProgress>(`/jobs/${jobId}/pull-progress`);
  return data;
}

/** Live progress of a running extraction (Run / Re-run extraction): which phase, "N of M",
 *  and a time estimate. `active` is false whenever the job is not extracting. */
export interface ExtractionProgress {
  active: boolean;
  phase?: "text" | "ai" | "docs" | "finishing";
  done?: number;
  total?: number;
  eta_seconds?: number | null;
  elapsed_seconds?: number;
}

export async function jobExtractionProgress(jobId: string): Promise<ExtractionProgress> {
  const { data } = await apiClient.get<ExtractionProgress>(`/jobs/${jobId}/extraction-progress`);
  return data;
}

/** Everything that has happened to this job, oldest first. */
export async function jobHistory(jobId: string): Promise<JobEvent[]> {
  const { data } = await apiClient.get<JobEvent[]>(`/jobs/${jobId}/history`);
  return data;
}

export async function createJob(payload: { group_id: string; reference?: string }): Promise<Job> {
  const { data } = await apiClient.post<Job>("/jobs", payload);
  return data;
}

export async function deleteJob(jobId: string): Promise<void> {
  await apiClient.delete(`/jobs/${jobId}`);
}

export interface RulingResult {
  has_ruling: boolean;
  required_documents?: string[];
  all_documents?: string[];
  uploaded_documents?: string[];
  missing_documents?: string[];
  decision?: string | null;
  needs_input?: boolean;
  question?: string;
  /** Choices to offer the operator when the rule can't decide (e.g. incoterm codes). */
  options?: string[];
  reason?: string;
}

export async function evaluateRuling(jobId: string, answer?: string): Promise<RulingResult> {
  const { data } = await apiClient.post<RulingResult>(`/jobs/${jobId}/ruling`, { answer: answer ?? null });
  return data;
}

export async function rerunJob(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/rerun`);
  return data;
}

export async function jobDocPageUrl(
  jobId: string,
  jobDocumentId: string,
  page: number,
  // Bumped (JobDocument.updated_at) whenever this slot's file is replaced. A same-slot
  // delete+reupload keeps the URL otherwise byte-identical to a page the browser may already
  // have cached from the file that was just deleted - this cache-busts it so a reupload is
  // guaranteed to hit the network, never a stale cached response for the old file.
  cacheBust?: string,
): Promise<string> {
  const { data } = await apiClient.get<Blob>(
    `/jobs/${jobId}/documents/${jobDocumentId}/pages/${page}`,
    { responseType: "blob", params: cacheBust ? { v: cacheBust } : undefined },
  );
  return URL.createObjectURL(data);
}

export async function getJob(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.get<JobDetail>(`/jobs/${jobId}`);
  return data;
}

export async function uploadJobDocument(
  jobId: string,
  templateDocumentId: string,
  file: File,
): Promise<JobDetail> {
  const form = new FormData();
  form.append("file", file);
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${templateDocumentId}/upload`,
    form,
  );
  return data;
}

/** Remove ONE file from a slot — the wrong invoice, uploaded by mistake.
 *
 *  `park` keeps its pages on the Unclassified pile instead of destroying them, so they can be
 *  dragged back. OPT-IN: this same call is also the second half of every move and merge (copy
 *  elsewhere, then remove the source), and parking there would leave a duplicate of a document
 *  that was never really removed. Only a genuine Remove/Delete passes it. */
export async function deleteJobDocumentFile(
  jobId: string,
  jobDocumentId: string,
  park = false,
): Promise<JobDetail> {
  const { data } = await apiClient.delete<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/file`,
    { params: park ? { park: true } : undefined },
  );
  return data;
}

/** A single uploaded file sometimes genuinely IS two documents at once (a combined BL/Freight
 *  sheet, say) - puts an already-placed document into a SECOND slot too, as its own
 *  independent copy. "Move to X" (as opposed to "Copy and send to X") is this same call
 *  followed by deleteJobDocumentFile on the source - there is no separate move endpoint. */
export async function copyJobDocumentToSlot(
  jobId: string,
  jobDocumentId: string,
  templateDocumentId: string,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/copy-to/${templateDocumentId}`,
  );
  return data;
}

/** ONE page out of a (possibly multi-page) placed document, copied into ANOTHER slot as its
 *  own single-page document - for a sheet that is genuinely two documents bound together
 *  (page 1 is the BL, page 2 is the Freight Certificate, say). The source document, every page
 *  of it, is left completely untouched - this only ever ADDS a copy elsewhere, it never cuts
 *  the page out of the original (real page-removal would mean rebuilding the source file with
 *  one fewer page - not supported). */
export async function copyJobDocumentPageToSlot(
  jobId: string,
  jobDocumentId: string,
  pageNumber: number,
  templateDocumentId: string,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/pages/${pageNumber}/copy-to/${templateDocumentId}`,
  );
  return data;
}

/** Cuts ONE page out of a multi-page document, rebuilding it from the remaining pages - the
 *  second half of "Move page N to X" (copyJobDocumentPageToSlot lands a copy elsewhere FIRST,
 *  then this removes it from here). If it is the document's only remaining page, this removes
 *  the whole document instead - the exact same thing deleteJobDocumentFile does. */
export async function deleteJobDocumentPage(
  jobId: string,
  jobDocumentId: string,
  pageNumber: number,
  /** Keep the page on the Unclassified pile instead of destroying it - see
   *  deleteJobDocumentFile's own note on why this is opt-in rather than the default. */
  park = false,
): Promise<JobDetail> {
  const { data } = await apiClient.delete<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/pages/${pageNumber}`,
    { params: park ? { park: true } : undefined },
  );
  return data;
}

/** Removes ONE product line from a document - every value read for it, and every
 *  reference-sheet lookup hung off it (its CTH, RITC...).
 *
 *  For the rows an extraction finds that are not products at all: a subtotal band, a header
 *  repeated on page 2, a note inside the goods table. Those demand a CTH and a quantity like
 *  any real line and block submission over paperwork that does not exist.
 *
 *  The remaining lines are renumbered 1..N server-side, so "Product 3" on screen and
 *  "(line 3)" in a validation message keep meaning the same row. */
/** Add one EMPTY product line to a document, for the operator to type into. The counterpart
 *  of deleteJobDocumentRow: the reader does not always return every line, and re-extracting
 *  the whole document to chase one missing product costs a call and may lose lines it found
 *  the first time. See add_job_document_row in jobs.py. */
export async function addJobDocumentRow(
  jobId: string,
  jobDocumentId: string,
  opts?: { afterRow?: number | null; count?: number },
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/rows`,
    { after_row: opts?.afterRow ?? null, count: opts?.count ?? 1 },
  );
  return data;
}

export async function deleteJobDocumentRow(
  jobId: string,
  jobDocumentId: string,
  rowIndex: number,
): Promise<JobDetail> {
  const { data } = await apiClient.delete<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/rows/${rowIndex}`,
  );
  return data;
}

/** Dropping a document directly onto an already-placed one means "this belongs WITH that one" -
 *  appends every page of sourceJobDocumentId onto the END of targetJobDocumentId's own PDF,
 *  instead of landing as its own separate entry (compare copyJobDocumentToSlot). The source is
 *  untouched by this call alone; "merge by dragging" (a move) follows it with
 *  deleteJobDocumentFile on the source. */
export async function mergeJobDocumentIntoDocument(
  jobId: string,
  targetJobDocumentId: string,
  sourceJobDocumentId: string,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${targetJobDocumentId}/merge-with/${sourceJobDocumentId}`,
  );
  return data;
}

/** The single-page version of mergeJobDocumentIntoDocument - appends ONE page out of another
 *  document onto the end of an already-placed document's own PDF. */
export async function mergeJobDocumentPageIntoDocument(
  jobId: string,
  targetJobDocumentId: string,
  sourceJobDocumentId: string,
  pageNumber: number,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${targetJobDocumentId}/merge-page/${sourceJobDocumentId}/${pageNumber}`,
  );
  return data;
}

export async function extractJob(
  jobId: string,
  /** Re-read ONE document instead of all of them - the Extract button on a single document's
   *  own card, for when only that file changed. Every other document keeps the values it
   *  already has; fields that span documents (CTH, composites, lookups) are still recomputed
   *  in full, because none of them can be attributed to a single file. */
  jobDocumentId?: string,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/extract`,
    undefined,
    { params: jobDocumentId ? { job_document_id: jobDocumentId } : undefined },
  );
  return data;
}

export interface SmartUploadResult {
  results: { filename: string; matched: string[] | null; error?: string }[];
  detail: JobDetail;
}

/** Accepts any number of files in one request — several PDFs picked at once, or a mix of
 *  PDFs and ZIPs. They MUST go up together: the slot-vs-slot specificity rule that decides
 *  which file wins a contested slot only works when the whole batch is classified as one. */
export async function smartUpload(
  jobId: string,
  files: File[],
  /** For a password-protected zip: the password, whether to save it for this customer, or
   *  "read it without the locked zips". The server answers 409 (zip_password_needed) first. */
  zip?: { password?: string; remember?: boolean; skipLocked?: boolean },
): Promise<SmartUploadResult> {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  if (zip?.password) form.append("zip_password", zip.password);
  if (zip?.remember) form.append("remember_password", "true");
  if (zip?.skipLocked) form.append("skip_locked", "true");
  const { data } = await apiClient.post<SmartUploadResult>(`/jobs/${jobId}/smart-upload`, form);
  return data;
}

/** Super Admin only - re-runs Smart Upload's own classification on a job's ALREADY-uploaded
 *  documents, in place: wipes them (and every field value tied to one) and rebuilds from their
 *  own source files, exactly as if freshly uploaded. See reclassify_documents in jobs.py. */
export async function reclassifyDocuments(jobId: string): Promise<SmartUploadResult> {
  const { data } = await apiClient.post<SmartUploadResult>(`/jobs/${jobId}/reclassify-documents`);
  return data;
}

/** A page a smart-upload could not confidently place anywhere - kept instead of silently
 *  discarded, shown as a draggable card next to the document slots so an operator can resolve
 *  it by hand (see assignUnclassifiedPage). */
export interface UnclassifiedPage {
  id: string;
  original_filename: string;
  page_number: number;
  preview_url: string;
  /** Heading it is shown under, e.g. "Air Waybill" for a consolidation's house waybills. */
  group_label?: string | null;
  /** Read as a reference document for a field, e.g. "Used for Scheme Code (DEEC declaration)". */
  used_for?: string | null;
}

export async function getUnclassifiedPages(jobId: string): Promise<UnclassifiedPage[]> {
  const { data } = await apiClient.get<UnclassifiedPage[]>(`/jobs/${jobId}/unclassified-pages`);
  return data;
}

export async function unclassifiedPageImageUrl(jobId: string, pageId: string): Promise<string> {
  const { data } = await apiClient.get<Blob>(
    `/jobs/${jobId}/unclassified-pages/${pageId}/image`,
    { responseType: "blob" },
  );
  return URL.createObjectURL(data);
}

/** The operator drops an unclassified page onto a document slot label. Writes it into a real
 *  document for that slot and remembers it as a confirmed example so a similarly-worded
 *  document is recognised automatically next time. */
export async function assignUnclassifiedPage(
  jobId: string,
  pageId: string,
  templateDocumentId: string,
  /** Dropped onto ONE already-placed document rather than the slot's general area - append
   *  this page to the end of that document instead of landing it as a separate one. */
  jobDocumentId?: string,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/unclassified-pages/${pageId}/assign`,
    {
      template_document_id: templateDocumentId,
      ...(jobDocumentId ? { job_document_id: jobDocumentId } : {}),
    },
  );
  return data;
}

// ---- IRN Documents Upload (GK1) / IRN Processing (GK2): supporting documents + prealert ----

export interface SupportingDocumentFile {
  stored_as: string;
  original_name: string;
  size: number;
}

export interface SupportingDocument {
  id: string;
  label: string;
  files: SupportingDocumentFile[];
  /** Set instead of files for a row created via uploadSupportingDocumentOrReason when the
   *  operator gave a reason instead of uploading something - e.g. why no insurance premium
   *  certificate was attached. */
  reason_text: string | null;
  uploaded_by: string | null;
  created_at: string;
}

export async function listSupportingDocuments(jobId: string): Promise<SupportingDocument[]> {
  const { data } = await apiClient.get<{ documents: SupportingDocument[] }>(
    `/jobs/${jobId}/supporting-documents`,
  );
  return data.documents;
}

export async function uploadSupportingDocuments(
  jobId: string,
  label: string,
  files: File[],
): Promise<SupportingDocument> {
  const form = new FormData();
  form.append("label", label);
  for (const file of files) form.append("files", file);
  const { data } = await apiClient.post<SupportingDocument>(
    `/jobs/${jobId}/supporting-documents`,
    form,
  );
  return data;
}

/** Exactly one of `files` or `reason` - e.g. Insurance Rate (%)'s own save popup: upload the
 *  insurance premium certificate, or say why there isn't one. Stored the same way as any other
 *  supporting document, so it shows up on IRN Processing's own document list automatically. */
export async function uploadSupportingDocumentOrReason(
  jobId: string,
  customFieldId: string,
  label: string,
  opts: { files?: File[]; reason?: string },
): Promise<SupportingDocument> {
  const form = new FormData();
  form.append("label", label);
  if (opts.reason) form.append("reason", opts.reason);
  for (const file of opts.files ?? []) form.append("files", file);
  const { data } = await apiClient.post<SupportingDocument>(
    `/jobs/${jobId}/custom-fields/${customFieldId}/supporting-document-or-reason`,
    form,
  );
  return data;
}

export async function deleteSupportingDocument(jobId: string, docId: string): Promise<void> {
  await apiClient.delete(`/jobs/${jobId}/supporting-documents/${docId}`);
}

export async function supportingDocumentFileUrl(
  jobId: string,
  docId: string,
  storedAs: string,
): Promise<string> {
  const { data } = await apiClient.get<Blob>(
    `/jobs/${jobId}/supporting-documents/${docId}/files/${storedAs}`,
    { responseType: "blob" },
  );
  return URL.createObjectURL(data);
}

export async function skipIrnDocuments(jobId: string): Promise<{ irn_documents_done: boolean }> {
  const { data } = await apiClient.post<{ irn_documents_done: boolean }>(
    `/jobs/${jobId}/irn-documents/skip`,
  );
  return data;
}

export async function approveIrnDocuments(
  jobId: string,
): Promise<{ irn_documents_done: boolean; irn_approval_requested: boolean }> {
  const { data } = await apiClient.post<{ irn_documents_done: boolean; irn_approval_requested: boolean }>(
    `/jobs/${jobId}/irn-documents/approve`,
  );
  return data;
}

export interface PrealertAttachment {
  name: string;
  stored_as: string;
  size: number;
}

export interface Prealert {
  available: boolean;
  sender?: string | null;
  subject?: string | null;
  received_at?: string | null;
  has_original_eml?: boolean;
  attachments?: PrealertAttachment[];
}

export async function getPrealert(jobId: string): Promise<Prealert> {
  const { data } = await apiClient.get<Prealert>(`/jobs/${jobId}/prealert`);
  return data;
}

export async function prealertOriginalUrl(jobId: string): Promise<string> {
  const { data } = await apiClient.get<Blob>(`/jobs/${jobId}/prealert/original`, {
    responseType: "blob",
  });
  return URL.createObjectURL(data);
}

export async function prealertAttachmentUrl(jobId: string, storedAs: string): Promise<string> {
  const { data } = await apiClient.get<Blob>(`/jobs/${jobId}/prealert/attachments/${storedAs}`, {
    responseType: "blob",
  });
  return URL.createObjectURL(data);
}

/** "Download as Excel" - the same ERP-import workbook GK2's real approval builds, rebuilt
 *  fresh from the job's current data on every call. Throws (with a readable `detail`) if the
 *  job isn't set up for Excel entry, or the workbook would come out empty. */
export async function downloadJobExcelUrl(jobId: string): Promise<{ url: string; filename: string }> {
  const { data, headers } = await apiClient.get<Blob>(`/jobs/${jobId}/erp-excel`, {
    responseType: "blob",
  });
  const disposition = String(headers["content-disposition"] ?? "");
  const match = /filename="?([^"]+)"?/.exec(disposition);
  return { url: URL.createObjectURL(data), filename: match?.[1] ?? `${jobId}.xlsx` };
}

export async function completeJob(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/complete`);
  return data;
}

export async function setVerificationDecision(
  jobId: string,
  linkId: string,
  accept: boolean,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/verification-decision`, {
    link_id: linkId,
    accept,
  });
  return data;
}

/** Carry one operator action across EVERY product line of a job, in a single request.
 *
 * `mode: "pick"` switches every line to its OWN value from that side of the pairing - line 7
 * takes line 7's document reading, not line 1's. `mode: "value"` gives every line that was
 * merely following along this one typed value, leaving a line with a code of its own alone
 * (`previous` is what the edited box held before the edit, which is how the two are told
 * apart).
 *
 * This used to be a loop in the page: one request per line plus one per field it syncs to,
 * close to three hundred on a 144-line invoice, sent one after another.
 *
 * NOT CALLED by the job page any more. Typing a CTH, and ticking Document or Dump, each
 * write their own line and nothing else; several lines at once is Apply CTH, which saves
 * line by line through correctFieldValue. Kept because the endpoint is still live and a
 * browser running an older cached bundle still calls it - the server's own guards (see
 * carry_across_rows) are what make that safe. */
export async function carryAcrossRows(
  jobId: string,
  body: {
    custom_field_id: string;
    mode: "pick" | "value";
    which?: "primary" | "other";
    value?: string;
    previous?: string;
    /** The invoice whose lines to carry across (blank set = 1). Omitted = every line on the
     *  job, which on a job with several invoices reaches into the others too. */
    set_index?: number;
    /** Replace the code on lines an EARLIER carry already filled. Off by default, which is
     *  what stops the next line's code from quietly undoing this one's; `rows_declined` says
     *  how many lines were left alone because of it, and the screen offers this as a
     *  deliberate button. A line typed into by hand is never replaced either way. */
    overwrite_carried?: boolean;
  },
): Promise<{ rows_written: number; rows_declined?: number }> {
  const { data } = await apiClient.post<{ rows_written: number; rows_declined?: number }>(
    `/jobs/${jobId}/carry-across-rows`, body,
  );
  return data;
}

/** Replace one product line's "Add row" sets 2, 3, ... for one card group (DEEC Details).
 *  An empty list removes them. See save_line_extra_sets in jobs.py. */
export async function saveLineExtraSets(
  jobId: string,
  body: { group: string; set_index: number; row_index: number; sets: Record<string, string>[] },
): Promise<void> {
  await apiClient.put(`/jobs/${jobId}/line-extra-sets`, body);
}

/** Make sure a document that may be entered by hand (no file uploaded) has its empty boxes on
 *  this job. Adds only what is missing - see ensure_manual_entry_fields in jobs.py. */
export async function ensureManualEntryFields(jobId: string): Promise<void> {
  await apiClient.post(`/jobs/${jobId}/manual-entry-fields`);
}

export async function correctFieldValue(valueId: string, correctedValue: string): Promise<JobFieldValue> {
  const { data } = await apiClient.patch<JobFieldValue>(`/job-field-values/${valueId}`, {
    corrected_value: correctedValue,
  });
  return data;
}

/** Many product-line values of one job saved in ONE request (the bulk update windows), through the
 *  same checks as correctFieldValue. All or nothing: a refused value saves none of them. */
export async function correctFieldValues(jobId: string, updates: { id: string; value: string }[]): Promise<number> {
  const { data } = await apiClient.post<{ updated: number }>(`/jobs/${jobId}/field-values/bulk`, {
    updates: updates.map((u) => ({ id: u.id, value: u.value })),
  });
  return data.updated;
}

export interface CustomFieldReferenceOption {
  value: string;
  /** This row's own match keys, in upload order (e.g. [port of entry, transport mode]) - so
   * the caller can narrow the list to the ones relevant to this job, against whichever of the
   * job's OTHER fields it already knows are the relevant keys. */
  match_values: string[];
}

/** Every row a reference-backed (is_target_value) custom field's table carries - e.g. every
 * real Customs House Code, alongside the keys it was uploaded under - so it can be offered as
 * a dropdown instead of only ever showing the one value an automatic lookup matched.
 *
 * `key`, when given, narrows SERVER-SIDE to rows whose first match value equals it (e.g. "ERP
 * Consignee Branch" - too large a table, tens of thousands of rows total, to ever fetch whole
 * the way CustomsHouseCode/branch_name do; pass the picked consignee name to get back only
 * that consignee's own branches). Omit it for a table small enough to fetch whole and filter
 * client-side, same as before. */
export async function listCustomFieldReferenceOptions(
  jobId: string, customFieldId: string, key?: string, country?: string,
): Promise<CustomFieldReferenceOption[]> {
  // `country` is the importer country picked on the job. The server reads it for one thing
  // only: on a template that offers an Indian importer branch just once its GSTIN is in the
  // dump, it is how the branch list knows it is being asked about India (the branch table
  // itself has no country). Not sent unless given, so every other call is unchanged.
  const params: Record<string, string> = {};
  if (key) params.key = key;
  if (country) params.country = country;
  const { data } = await apiClient.get<{ options: CustomFieldReferenceOption[] }>(
    `/jobs/${jobId}/custom-fields/${customFieldId}/reference-options`,
    Object.keys(params).length ? { params } : undefined,
  );
  return data.options;
}

/** Same as listCustomFieldReferenceOptions, resolved by the field's own label on this job's
 * template instead of a known custom_field_id - for a reference table backing a field that is
 * never itself asked/computed on a job (no JobFieldValue to read a custom_field_id off of),
 * e.g. ERP Quotation Address: looked up purely client-side from two OTHER fields' current
 * values. Resolves to an empty list (not an error) when this job's template has no such field -
 * most templates other than 4S Logistics' Sea Import, where this one is scoped. */
export async function listCustomFieldReferenceOptionsByLabel(
  jobId: string, label: string,
): Promise<CustomFieldReferenceOption[]> {
  try {
    const { data } = await apiClient.get<{ options: CustomFieldReferenceOption[] }>(
      `/jobs/${jobId}/custom-fields/by-label/${encodeURIComponent(label)}/reference-options`,
    );
    return data.options;
  } catch {
    return [];
  }
}

/** A suggested starting value for a plain ask_operator field, read off another field on the
 * SAME job (keyed_on_label) against this field's own reference table - the operator can still
 * pick anything else or type a new one, this is only ever a default. See Insurance Rate (%),
 * which starts pre-filled with a customer's own previously-quoted rate (fuzzy-matched on their
 * Consignee name, which rarely prints identically twice). */
export async function suggestCustomFieldValue(
  jobId: string, customFieldId: string, keyedOnLabel: string,
): Promise<string | null> {
  const { data } = await apiClient.get<{ value: string | null }>(
    `/jobs/${jobId}/custom-fields/${customFieldId}/suggested-value`,
    { params: { keyed_on_label: keyedOnLabel } },
  );
  return data.value;
}

export interface CustomFieldReferenceSearchResult {
  value: string;
  /** Ready to show as-is, e.g. "Shanghai — China (CNSHA)". */
  label: string;
  /** The two keys this row was matched on, raw and ALL CAPS - for filling OTHER fields from
   *  the same row that was picked (see REFERENCE_PICK_FILLS_FIELDS in JobRunPage.tsx). What
   *  they MEAN differs per field: (country, place) on Shipment Port Code's world port table,
   *  (organization, country) on ERP Consignee Name - so only the caller can name them. */
  match_1?: string;
  match_2?: string;
}

/** The manual fallback for a reference-backed field too large to ever offer as a plain
 * dropdown (e.g. Shipment Port Code's ~72,000-row world port table) - searches it server-side
 * by a substring of the country or place name, for when the automatic lookup finds nothing and
 * the operator has to pick the right row themselves by inspecting the document.
 *
 * `country`, when passed AT ALL (including ""), scopes the search to one country instead of
 * free-text matching match_value_2 - built for ERP Consignee Name, whose table now carries one
 * row per (organization, country) pair, since the same organization name can legitimately
 * appear under more than one country. Leave this argument out entirely for every other field
 * (Shipment Port Code), whose own match_value_2 keeps its current meaning unchanged. */
export async function searchCustomFieldReferenceValues(
  jobId: string, customFieldId: string, query: string, country?: string,
): Promise<CustomFieldReferenceSearchResult[]> {
  const { data } = await apiClient.get<{ results: CustomFieldReferenceSearchResult[] }>(
    `/jobs/${jobId}/custom-fields/${customFieldId}/reference-search`,
    { params: country === undefined ? { q: query } : { q: query, country } },
  );
  return data.results;
}

/** Every distinct country ERP Consignee Name's reference table carries (its match_value_2,
 * once it holds a country rather than being blank) - drives the ERP Consignee Country dropdown
 * from the same uploaded data instead of a separately hand-maintained country list. */
export async function listCustomFieldReferenceCountries(
  jobId: string, customFieldId: string,
): Promise<string[]> {
  const { data } = await apiClient.get<{ countries: string[] }>(
    `/jobs/${jobId}/custom-fields/${customFieldId}/reference-countries`,
  );
  return data.countries;
}

/** One piece of a composite field's value: either another field's own label_name (a plain
 *  string) or a fixed literal value typed straight in - the SAME text on every product line
 *  rather than something read off the job (e.g. a separator, a fixed prefix). */
export type CompositePiece = string | { fixed: string };

export interface CompositeFieldConfig {
  label_name: string;
  pieces: CompositePiece[];
  /** Aligned 1:1 with pieces - the separator text inserted before that piece. "" = none. */
  separators: string[];
  available_labels: string[];
  /** A handful of real product lines already seen for this consignee - every per-row field
   *  label this template has, for the Combined Description Configuration screen's own live
   *  preview and "Preview by Part Code" sample table. */
  sample_rows: Record<string, string>[];
}

/** Every consignee the Combined Description Configuration screen's own picker can offer -
 *  every distinct consignee name a real job of this template has ever had. */
/** ERP importers / exporters for the Combined Description picker. With `q`: a search over the
 *  template's whole ERP list (about 25,000 names); without: the configured ones, then the ones
 *  on this template's jobs. */
export async function getKnownConsignees(groupId: string, q = ""): Promise<string[]> {
  const { data } = await apiClient.get<string[]>(`/template-groups/${groupId}/known-consignees`, {
    params: q.trim() ? { q: q.trim(), limit: 50 } : undefined,
  });
  return data;
}

/** What the picker is called on this template ("ERP Importer" / "ERP Exporter") and who already
 *  has a saved format. */
export async function getCompositeParty(groupId: string): Promise<{ label: string; configured: string[] }> {
  const { data } = await apiClient.get<{ label: string; configured: string[] }>(
    `/template-groups/${groupId}/composite-party`,
  );
  return data;
}

/** The Combined Description Configuration screen's own data for one consignee - their
 *  already-saved format if they have one, else the template's generic fallback. */
export async function getCompositeFieldConfig(
  groupId: string,
  consignee: string,
  labelName = "Combined Description",
  /** The importer's ERP branch; "" = the All branches format. A branch with no format of its
   *  own returns the one its jobs would use today (All branches, else the template's). */
  branch = "",
): Promise<CompositeFieldConfig> {
  const { data } = await apiClient.get<CompositeFieldConfig>(
    `/template-groups/${groupId}/composite-field-config`,
    { params: { consignee, label_name: labelName, branch } },
  );
  return data;
}

/** One ERP importer / exporter's branches (active ones from ERP Master Data) and which have a
 *  saved Combined Description format ("" in configured = the All branches format). */
export async function getCompositeBranches(
  groupId: string,
  consignee: string,
): Promise<{ branches: string[]; configured: string[] }> {
  const { data } = await apiClient.get<{ branches: string[]; configured: string[] }>(
    `/template-groups/${groupId}/composite-branches`,
    { params: { consignee } },
  );
  return data;
}

export interface CompositeFieldConfigSaveResult {
  /** Set only when jobId was passed - that job's own recomputed field values, so the change
   *  is visible right away without a second request. */
  field_values: JobFieldValue[] | null;
}

/** Saves a Combined Description format directly against a consignee - independent of any one
 *  job. The latest save always replaces what this consignee already had, no confirmation step
 *  (a deliberate admin action, not an incidental edit made while working a job). Pass jobId
 *  when saved from inside an open job, to recompute and return that job's own field values
 *  immediately. */
export async function saveCompositeFieldConfig(
  groupId: string,
  payload: {
    consignee: string;
    /** The importer's ERP branch this format is for; omitted/"" = All branches. */
    branch?: string;
    labelName?: string;
    pieces: CompositePiece[];
    separators: string[];
    jobId?: string;
    /** jobId only: apply the new format to ONLY these 1-based line numbers of that job.
     *  Omitted/empty applies it to every line, which is what Save & Apply always did. */
    rowIndexes?: number[];
    /** Sets 2, 3, ... - each its own format over its own lines of THIS job. Only set 1 (the
     *  pieces/separators above) is remembered against the consignee: a line range is
     *  positional, and positions mean different products on the next job. */
    extraSets?: { pieces: CompositePiece[]; separators: string[]; rowIndexes: number[] }[];
  },
): Promise<CompositeFieldConfigSaveResult> {
  const { data } = await apiClient.put<CompositeFieldConfigSaveResult>(
    `/template-groups/${groupId}/composite-field-config`,
    {
      consignee: payload.consignee,
      branch: payload.branch ?? "",
      label_name: payload.labelName ?? "Combined Description",
      pieces: payload.pieces,
      separators: payload.separators,
      job_id: payload.jobId ?? null,
      row_indexes: payload.rowIndexes?.length ? payload.rowIndexes : null,
      extra_sets: (payload.extraSets ?? []).map((s) => ({
        pieces: s.pieces, separators: s.separators, row_indexes: s.rowIndexes,
      })),
    },
  );
  return data;
}

/** Sets (or clears, with null) a job's GK1-set target date — drives the ETA boxes on the
 *  operator dashboard. */
export async function setJobEta(jobId: string, etaDate: string | null): Promise<JobDetail> {
  const { data } = await apiClient.patch<JobDetail>(`/jobs/${jobId}/eta`, { eta_date: etaDate });
  return data;
}

/** Sets (or clears, with null) which operator a job is assigned to — the dropdown on the
 *  Jobs list. Always editable: reassigning just overwrites the previous value, no locking. */
export async function assignJobOperator(jobId: string, operatorId: string | null): Promise<JobDetail> {
  const { data } = await apiClient.patch<JobDetail>(`/jobs/${jobId}/assign`, { operator_id: operatorId });
  return data;
}

/** Direct URL for a document the ERP produced during entry. Served by the API with an
 *  allow-list check against what the run actually recorded, so the name cannot escape the job. */
export function capturedFileUrl(jobId: string, fileName: string): string {
  // A file can sit in a sub-folder ("checklist/ERP_Checklist.pdf") - each part encoded on its own.
  const path = fileName.split("/").map(encodeURIComponent).join("/");
  return `${apiClient.defaults.baseURL}/jobs/${jobId}/captured/${path}`;
}

/** An ERP script offered as a button on this finished job ("Get checklist") and its last run. */
export interface ErpJobAction {
  script_id: string;
  label: string;
  /** false until the job has an ERP job number - the action opens the job there by it. */
  available: boolean;
  state: "running" | "done" | "failed" | null;
  note: string | null;
  at: string | null;
  /** Files this action has already put on the job ("ERP Checklist" → checklist/ERP_Checklist.pdf). */
  files: { label: string; file: string }[];
}

export async function getErpActions(jobId: string): Promise<ErpJobAction[]> {
  const { data } = await apiClient.get<ErpJobAction[]>(`/jobs/${jobId}/erp-actions`);
  return data;
}

/** Runs the action in the background (on the ERP server); poll getErpActions for the result. */
export async function runErpAction(jobId: string, scriptId: string): Promise<void> {
  await apiClient.post(`/jobs/${jobId}/erp-actions/${scriptId}`);
}

/** What the dump will contain, laid out before anything is submitted.
 *
 *  Computed by the API from the SAME values and sheet plans the real run uses — a preview
 *  worked out a second way would drift from the file it claims to describe. */
export interface DumpSheet {
  sheet: string;
  scope: string;
  columns: {
    column: string | null;
    header: string | null;
    field: string;
    literal?: boolean;
    /** Where the value comes from: a document, the customer's reference sheet, an AI
     *  computation, a fixed value, or nothing at all (an unmapped template column). */
    source?: "document" | "reference" | "computed" | "fixed" | "none";
  }[];
  rows: string[][];
  row_count: number;
}
export interface DumpPreview {
  mode: string;
  sheets: DumpSheet[];
  fields: { field: string; value: string }[];
  line_count: number;
  summary: string;
}

export async function dumpPreview(jobId: string): Promise<DumpPreview> {
  const { data } = await apiClient.get<DumpPreview>(`/jobs/${jobId}/dump-preview`);
  return data;
}

/** Record that the operator finished a stage and moved on.
 *
 *  The history is otherwise built from status changes alone, and there are only five of
 *  those — so it could never show the seven stages someone actually works through. */
export async function recordStage(jobId: string, stage: string): Promise<void> {
  await apiClient.post(`/jobs/${jobId}/stage`, { stage });
}

/** Operator presses "Approved and Proceed" on ONE document, on Data Extraction. */
export async function approveDocument(
  jobId: string,
  jobDocumentId: string,
  approved = true,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/documents/${jobDocumentId}/approve`,
    { approved },
  );
  return data;
}

/** Every document this reviewer has not approved yet, in one press. Per document it does
 *  exactly what approveDocument does - the screen names them all before asking. */
export async function approveAllDocuments(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/documents/approve-all`, {});
  return data;
}

/** Operator presses "Approved and Proceed" on Data Validation. Refused (400) while a
 *  cross-check is still open — the screen should not offer this until blockedBecause
 *  agrees there is nothing left to decide. */
export async function approveValidation(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/validation/approve`);
  return data;
}

/** GK1 (operator) presses "Final Submit for Approval" on ERP Submission — hands the job to
 *  a GK2 user instead of running the real ERP entry (not wired up yet). Refused (409) unless
 *  Data Validation is already approved. */
export async function submitForGk2Approval(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/gk2/submit-for-approval`);
  return data;
}

/** GK2 presses "Final Approve & Proceed" — moves the job to "AI - Preparing for ERP"
 *  immediately, then a background thread on the server builds the import workbook, replays
 *  the tenant's ready ERP script against the real ERP ("ERP Entry Process Started"), and
 *  lands on "AI - ERP Submitted" or "Failed" (see gk2_status). See gk2ApproveAndProceed in
 *  JobRunPage.tsx for the polling that watches it land. */
/** Send a job already in the ERP again, into the SAME ERP job (its script's IF "ERP_Job_No has a
 *  value" branch opens that job and updates it). Runs like an approval - poll the job. */
export async function erpResubmit(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/erp-resubmit`);
  return data;
}

/** A failed job that a person already entered in the ERP by hand: "Job Already Exists", never sent again. */
export async function markAlreadyInErp(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/already-in-erp`);
  return data;
}

/** One uploaded document as a link the browser can show, with its type. */
export async function documentFileBlob(jobId: string, documentId: string): Promise<Blob> {
  const { data } = await apiClient.get<Blob>(`/jobs/${jobId}/documents/${documentId}/file`, { responseType: "blob" });
  return data;
}

export async function gk2Approve(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/gk2/approve`);
  return data;
}


/** Operator decided a job flagged "possible_duplicate" is genuinely a separate shipment -
 *  let it proceed as if never flagged. "Delete" uses deleteJob() instead - there is nothing
 *  duplicate-specific about removing a job. "Hold" needs no call at all: leave the popup and
 *  the job stays possible_duplicate until someone comes back to it. */
export async function approveDuplicate(jobId: string): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/duplicate-decision`, {
    decision: "approve",
  });
  return data;
}

// ---- Excel by sheet (template excel_mode "sheet") ------------------------------------------

/** An Excel file (or the sheets of one) that came with the job but was not placed in a slot. */
export interface UnclassifiedFile {
  id: string;
  original_filename: string;
  sheets: { name: string; rows: number; reason?: string | null }[];
  /** Read as a reference document for a field, e.g. "Used for Scheme Code (DEEC declaration)". */
  used_for?: string | null;
}

/** A sheet as rows of cells, for showing it as a table. */
export interface SheetTable {
  name: string;
  columns: string[];
  rows: { row: number; cells: Record<string, string> }[];
  total_rows: number;
}

/** The file a document was read from, as it arrived (e.g. the customer's .xls), saved to disk. */
export async function downloadDocumentFile(jobId: string, documentId: string, fallbackName: string): Promise<void> {
  const res = await apiClient.get<Blob>(`/jobs/${jobId}/documents/${documentId}/file`, { responseType: "blob" });
  const cd = String(res.headers["content-disposition"] ?? "");
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const name = m ? decodeURIComponent(m[1]) : fallbackName;
  const url = URL.createObjectURL(res.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export async function getUnclassifiedFiles(jobId: string): Promise<UnclassifiedFile[]> {
  const { data } = await apiClient.get<UnclassifiedFile[]>(`/jobs/${jobId}/unclassified-files`);
  return data;
}

export async function previewUnclassifiedFile(jobId: string, fileId: string): Promise<SheetTable[]> {
  const { data } = await apiClient.get<SheetTable[]>(`/jobs/${jobId}/unclassified-files/${fileId}/sheets`);
  return data;
}

/** Put one sheet (or every sheet left in the file, when `sheet` is omitted) into a slot. */
export async function assignUnclassifiedFile(
  jobId: string, fileId: string, templateDocumentId: string, sheet?: string,
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(
    `/jobs/${jobId}/unclassified-files/${fileId}/assign`,
    { template_document_id: templateDocumentId, ...(sheet ? { sheet } : {}) },
  );
  return data;
}

export async function deleteUnclassifiedFile(jobId: string, fileId: string, sheet?: string): Promise<void> {
  await apiClient.delete(`/jobs/${jobId}/unclassified-files/${fileId}`, { params: sheet ? { sheet } : {} });
}

export async function getDocumentSheet(jobId: string, documentId: string): Promise<SheetTable> {
  const { data } = await apiClient.get<SheetTable>(`/jobs/${jobId}/documents/${documentId}/sheet`);
  return data;
}


// ---- a job held for a zip password ("Waiting for Password") ---------------------------------

/** Give the held job its zip password (or read it without the locked zips). The whole mail is
 *  then read once, into this job, in the background. */
export async function unlockHeldJob(
  jobId: string,
  body: { password?: string; remember?: boolean; label?: string; skip_locked?: boolean },
): Promise<JobDetail> {
  const { data } = await apiClient.post<JobDetail>(`/jobs/${jobId}/held/unlock`, body);
  return data;
}

/** Document Capture -> Print: the chosen documents as ONE PDF (Blob), in the order given. */
export async function printDocuments(
  jobId: string,
  body: {
    documents: string[]; unclassified_pages: string[]; unclassified_files: string[];
    /** "Print pages...": only these pages (1-based) of a document; unlisted = whole document. */
    document_pages?: Record<string, number[]>;
  },
): Promise<Blob> {
  const { data } = await apiClient.post<Blob>(`/jobs/${jobId}/print`, body, { responseType: "blob" });
  return data;
}

// ---- the job's ERP Excel, opened and edited in the app ------------------------------------

export interface ErpExcelSheet { name: string; rows: string[][] }
export interface ErpExcelEdited { saved_by?: string | null; saved_at?: string | null; file?: string }

export async function openJobExcel(jobId: string): Promise<{ edited: ErpExcelEdited | null; file: string; sheets: ErpExcelSheet[]; locked?: string | null }> {
  const { data } = await apiClient.get(`/jobs/${jobId}/erp-excel/sheets`);
  return data;
}

/** Save the edited workbook - from then on it replaces the generated one (download AND ERP import). */
export async function saveJobExcel(jobId: string, sheets: ErpExcelSheet[]): Promise<{ edited: ErpExcelEdited | null }> {
  const { data } = await apiClient.put(`/jobs/${jobId}/erp-excel/sheets`, { sheets });
  return data;
}

export async function resetJobExcel(jobId: string): Promise<void> {
  await apiClient.delete(`/jobs/${jobId}/erp-excel/edited`);
}

/** Auto ERP submission checklist - one item per value Auto ERP filled (backend
 *  app/core/auto_erp_items.py). A value is changed with correctFieldValue on each `fv_ids`. */
export interface AutoErpItem {
  key: string;
  kind: "field" | "document" | "note";
  label: string;
  value: string;
  how: string;
  where: string;
  status: "matched" | "suggested" | "default" | "confirm";
  fv_ids: string[];
  current: string;
  changed: boolean;
  checked: boolean;
  confirmed_by?: string | null;
  confirmed_at?: string | null;
}

export async function getAutoErpItems(jobId: string): Promise<{ items: AutoErpItem[]; open: number }> {
  const { data } = await apiClient.get<{ items: AutoErpItem[]; open: number }>(`/jobs/${jobId}/auto-erp-items`);
  return data;
}

export async function getAutoErpItemOptions(jobId: string, key: string): Promise<string[]> {
  const { data } = await apiClient.get<{ options: string[] }>(`/jobs/${jobId}/auto-erp-items/${key}/options`);
  return data.options;
}

export async function confirmAutoErpItem(jobId: string, key: string): Promise<void> {
  await apiClient.post(`/jobs/${jobId}/auto-erp-items/${key}/confirm`);
}

/** One ERP error code: the number (its hundreds say where the problem is), meaning and what to do. */
export interface ErpErrorCode { number: number; code: string; group: string; label: string; temporary: boolean; fix: string }

/** Every ERP error code, for the job screen's "All error codes" list. */
export async function getErpErrorCodes(): Promise<{ groups: { number: number; label: string }[]; codes: ErpErrorCode[] }> {
  const { data } = await apiClient.get("/erp-error-codes");
  return data;
}
