import { apiClient } from "./client";

/** Acquire skills from checklist comparison (manual): pick jobs, upload the latest Live IMPEX checklists. */
export interface CompareOptions { streams: string[]; clients?: string[]; branches?: string[] }
export interface CandidateJob {
  job_id: string; reference: string; erp_job_no: string; client: string; branch: string;
  created_at: string | null; status: string;
  /** A checklist was saved with Get checklist at submission ("Before"); else what Cargora sent is used. */
  has_checklist: boolean;
}
export interface ChecklistUpload {
  id: string; file_name: string; erp_job_no: string; batch_job_id: string | null;
  matched_by: "auto" | "hand" | ""; uploaded_by: string; uploaded_at: string | null;
}
export interface BatchJobRow {
  id: string; job_id: string; reference: string; erp_job_no: string;
  before_source: "checklist" | "sent"; before_file: string | null;
  after: ChecklistUpload | null; compared_at: string | null;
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

/** Open a PDF of the comparison in a new tab (the session cookie goes with the request). */
export async function openPdf(path: string) {
  const r = await apiClient.get(`${B}${path}`, { responseType: "blob" });
  const url = URL.createObjectURL(r.data as Blob);
  window.open(url, "_blank", "noopener");
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
