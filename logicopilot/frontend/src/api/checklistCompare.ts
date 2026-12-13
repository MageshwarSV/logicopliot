import { apiClient } from "./client";

/** Acquire skills from checklist comparison (manual): pick jobs, upload the latest Live IMPEX checklists. */
export interface CompareOptions { streams: string[]; clients?: string[]; branches?: string[] }
export interface CandidateJob {
  job_id: string; reference: string; erp_job_no: string; client: string; branch: string;
  created_at: string | null; status: string;
  /** The checklist was saved when the job was created in the ERP (and when). Only such jobs can be compared. */
  has_checklist: boolean; checklist_at: string | null;
}
export interface ChecklistUpload {
  id: string; file_name: string; erp_job_no: string; batch_job_id: string | null;
  matched_by: "auto" | "hand" | ""; uploaded_by: string; uploaded_at: string | null;
}
/** One difference: the checklist at entry (`sent`) vs the latest checklist (`checklist`). format = probably the same
 *  value written another way; changed = the team changed it after entry; added / missing = only one side has a value. */
export interface CompareItem {
  field: string; label: string; sheet: string; line: number | null; sent: string; checklist: string;
  nature: "changed" | "format" | "added" | "missing";
  /** Long checklists are read invoice by invoice: the invoice of this line and its place in it. */
  invoice?: number; pos?: number;
}
/** A value printed differently on the two checklists that the template does not fill (a duty notification, an SVB
 *  reference...). amount = a calculated duty amount or total that follows from another change. */
export interface OtherChange {
  section: string; label: string; line: string; entry: string; latest: string; amount: boolean;
  nature: CompareItem["nature"];
}
export interface RowCompare {
  state: "" | "running" | "done" | "failed"; error: string | null; at: string | null;
  counts: Partial<Record<CompareItem["nature"] | "other" | "amounts", number>>; fields_read: number; items: CompareItem[];
  other: OtherChange[];
  /** Pages of each checklist and how they were read: "" one go, "invoice" invoice by invoice, "pages" in page groups. */
  pages: { entry?: number; latest?: number; parts?: number; split?: "" | "invoice" | "pages"; skipped?: number };
  /** The two checklists print the same (no AI read needed); when the checklist at entry was saved. */
  same: boolean; entry_at: string | null;
}
/** Across the comparison's jobs: a field the team changed (or the ERP wrote its own way), in how many jobs. */
export interface FieldChange {
  field: string; label: string; sheet: string; kind: "change" | "format" | "other"; jobs: number; times: number;
  examples: { sent: string; checklist: string; job: string }[];
}
export interface BatchJobRow {
  id: string; job_id: string; reference: string; erp_job_no: string;
  before_source: "checklist" | "sent"; before_file: string | null;
  /** When the checklist at entry was saved (right after the robot created the job). */
  before_at: string | null;
  after: ChecklistUpload | null; compared_at: string | null; compare: RowCompare;
  /** The latest checklist the robot downloads (its own queue, on the branch login while idle). */
  latest: { status: "" | "waiting" | "running" | "done" | "failed"; reason: string | null; file: string | null;
    at: string | null; tries: number; queued_at: string | null; position: number | null };
}
export interface Batch {
  id: string; name: string; stream: string; client: string; branch: string;
  date_from: string | null; date_to: string | null; status: string;
  created_by: string; created_at: string | null; jobs: number; uploaded: number;
  /** Robot downloads: done / waiting or running / failed; ready = jobs with a latest checklist (robot or by hand). */
  downloaded: number; download_waiting: number; download_failed: number; ready: number;
  /** Step 3: jobs compared / could not be compared / being compared now. */
  compared: number; compare_failed: number; comparing: number; by_field?: FieldChange[];
  job_rows?: BatchJobRow[]; waiting?: ChecklistUpload[];
  download?: { script_ready: boolean; queue: number };
}
export interface UploadResult { files: { file_name: string; matched?: string | null; error?: string }[]; batch: Batch }

const B = "/checklist-compare";

export const getOptions = (stream = "") =>
  apiClient.get<CompareOptions>(`${B}/options`, { params: { stream: stream || undefined } }).then((r) => r.data);
export const getJobs = (p: { stream: string; client?: string; branch?: string; date_from?: string; date_to?: string }) =>
  apiClient.get<CandidateJob[]>(`${B}/jobs`, { params: { ...p, client: p.client || undefined, branch: p.branch || undefined,
    date_from: p.date_from || undefined, date_to: p.date_to || undefined } }).then((r) => r.data);
export const createBatch = (body: { stream: string; client?: string; branch?: string; date_from?: string | null; date_to?: string | null; job_ids: string[] }) =>
  apiClient.post<Batch>(`${B}/batches`, body).then((r) => r.data);
export const listBatches = () => apiClient.get<Batch[]>(`${B}/batches`).then((r) => r.data);
export const getBatch = (id: string) => apiClient.get<Batch>(`${B}/batches/${id}`).then((r) => r.data);
export const deleteBatch = (id: string) => apiClient.delete(`${B}/batches/${id}`);
export function uploadChecklists(id: string, files: File[]) {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  return apiClient.post<UploadResult>(`${B}/batches/${id}/uploads`, form).then((r) => r.data);
}
export const matchUpload = (id: string, uploadId: string, batchJobId: string | null) =>
  apiClient.put<Batch>(`${B}/batches/${id}/uploads/${uploadId}`, { batch_job_id: batchJobId }).then((r) => r.data);
export const deleteUpload = (id: string, uploadId: string) =>
  apiClient.delete<Batch>(`${B}/batches/${id}/uploads/${uploadId}`).then((r) => r.data);

/** The robot downloads the latest checklists: every job without one (or failed), or these rows (Retry). */
export const downloadLatest = (id: string, batchJobIds?: string[]) =>
  apiClient.post<Batch>(`${B}/batches/${id}/download`, { batch_job_ids: batchJobIds ?? null }).then((r) => r.data);

/** Step 3: read the latest checklists and compare them with what Cargora sent (all ready jobs, or these rows). */
export const compareBatch = (id: string, batchJobIds?: string[]) =>
  apiClient.post<Batch>(`${B}/batches/${id}/compare`, { batch_job_ids: batchJobIds ?? null }).then((r) => r.data);

/** Step 4: a suggested skill - this field should be this value (for this client), with its evidence. */
export interface SkillSuggestion {
  id: string; field: string; label: string; value: string; party: string; template_id: string; stream: string; branch: string;
  jobs_agree: number; jobs_shown: number; jobs_changed: number; sent_before: string[];
  examples: { job: string; sent: string; checklist: string }[];
  /** The skill already made for it, or null: a fixed value skill ("fixed", since 13 Dec 2026), or an old Skills
   *  draft made before that ("rule" - "movable" when it can still move to Fixed value skills). */
  skill: { id: string; status: string; title: string; kind: "fixed" | "rule"; movable?: boolean;
    /** Where it stands (step 5). */
    stage: "draft" | "company" | "cargora" | "sent_back" | "approved" | "paused" | "retired" | "stopped" } | null;
  why?: string;
}
export interface ByHand { field: string; label: string; sheet: string; jobs: number; why: string;
  examples: { job: string; line?: number | null; sent: string; checklist: string }[] }
/** The team changed a value the template does not fill - add the field to the template before a skill can set it. */
export interface NotInTemplate { label: string; section: string; jobs: number;
  examples: { job: string; line: string; sent: string; checklist: string }[] }
export interface Suggestions {
  suggested: SkillSuggestion[]; held: SkillSuggestion[]; never: SkillSuggestion[]; by_hand: ByHand[];
  not_in_template?: NotInTemplate[];
  jobs: number; skills_on: boolean;
}
export const getSuggestions = (id: string) => apiClient.get<Suggestions>(`${B}/batches/${id}/suggestions`).then((r) => r.data);
export const makeDraft = (id: string, sid: string) =>
  apiClient.post<{ skill_id: string; kind: "fixed" | "rule"; existing: boolean; suggestions: Suggestions }>(`${B}/batches/${id}/suggestions/${sid}/draft`).then((r) => r.data);

/** Open a PDF of the comparison in a new tab (the session cookie goes with the request). */
export async function openPdf(path: string) {
  const r = await apiClient.get(`${B}${path}`, { responseType: "blob" });
  const url = URL.createObjectURL(r.data as Blob);
  window.open(url, "_blank", "noopener");
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
