import { apiClient } from "./client";

/** One row of a "jobs in the ERP vs Cargora" tally. */
export interface RegisterTally { name: string; erp: number; cargora: number; gap: number }
export interface RegisterSummary {
  from: string; to: string; latest: string; days_with_jobs: number;
  total: number; cargora: number; gap: number; share: number | null;
  by_stream: RegisterTally[]; by_branch: RegisterTally[];
  by_branch_stream: { branch: string; stream: string; erp: number; cargora: number; gap: number }[];
  gap_jobs: { erp_job_no: string; job_date: string | null; stream: string; branch: string; party_name: string; report: string; be_sb_no: string; quotation?: string; quotation_branch?: string }[];
  gap_jobs_more: number;
}
export interface RegisterUpload { read: number; added: number; updated: number; matched: number; report: string; from: string | null; to: string | null }

export const getRegisterTenants = () =>
  apiClient.get<{ tenants: { id: string; name: string; rows: number }[] }>("/erp-register/tenants").then((r) => r.data.tenants);
export const getRegisterSummary = (tenantId: string, from?: string, to?: string) =>
  apiClient.get<RegisterSummary>("/erp-register/summary", { params: { tenant_id: tenantId, date_from: from || undefined, date_to: to || undefined } }).then((r) => r.data);
export const uploadRegister = (tenantId: string, file: File, report = "") => {
  const fd = new FormData();
  fd.append("tenant_id", tenantId);
  fd.append("report", report);
  fd.append("file", file);
  return apiClient.post<RegisterUpload>("/erp-register/upload", fd).then((r) => r.data);
};

/** The register robot's runs (it reads the two reports in Live IMPEX itself; the ERP server runs it). */
export interface RegisterRun { id: string; status: string; error: string; trigger: string; from: string | null; to: string | null;
  stopping?: boolean; skipped?: number;
  counts: { pending?: number; completed?: number; matched?: number }; created_at: string | null; finished_at: string | null }
export const getRegisterRuns = (tenantId: string) =>
  apiClient.get<{ runs: RegisterRun[]; scheduled: boolean; hours: number[]; times?: string[] }>("/erp-register/runs", { params: { tenant_id: tenantId } }).then((r) => r.data);
export const readFromErp = (tenantId: string, from: string, to: string, again = false) =>
  apiClient.post<{ run: { id: string; status: string }; skipped: string[] }>("/erp-register/read",
    { tenant_id: tenantId, date_from: from, date_to: to, again }).then((r) => r.data);
/** Stop: a waiting run is cancelled; a running one ends at its next branch (days read are kept). */
export const stopRegisterRun = (runId: string) =>
  apiClient.post<{ run: { id: string; status: string; stopping: boolean } }>(`/erp-register/runs/${runId}/stop`).then((r) => r.data);
export const setRegisterSchedule = (tenantId: string, on: boolean) =>
  apiClient.put<{ scheduled: boolean; hours: number[]; times?: string[] }>("/erp-register/schedule", { tenant_id: tenantId, on }).then((r) => r.data);

/** OOC quotation read robot: reads each import job's quotation name + branch from Live IMPEX (Entity tab). */
export interface QuotationQueue { ooc_waiting: number; before_ooc: number; other: number; skipped_past_ooc: number; read: number; gave_up: number }
export interface QuotationRun { id: string; status: string; error: string; trigger: string;
  counts: { jobs?: number; found?: number; not_yet?: number; failed?: number; no_branch_login?: number };
  created_at: string | null; finished_at: string | null }
export interface QuotationReadState { on: boolean; every_hours: number; queue: QuotationQueue; runs: QuotationRun[]; day_batch: number; night_batch: number }
export const getQuotationRead = (tenantId: string) =>
  apiClient.get<QuotationReadState>("/erp-register/quotation-read", { params: { tenant_id: tenantId } }).then((r) => r.data);
export const setQuotationRead = (tenantId: string, on: boolean) =>
  apiClient.put<{ on: boolean }>("/erp-register/quotation-read", { tenant_id: tenantId, on }).then((r) => r.data);
export const readQuotationNow = (tenantId: string) =>
  apiClient.post<{ run: { id: string; status: string } }>("/erp-register/quotation-read/run", { tenant_id: tenantId }).then((r) => r.data);

/** ERP Job Register > All jobs: every register row with every column, a page at a time. */
export interface RegisterJobsPage {
  total: number;
  page: number;
  page_size: number;
  branches: string[];
  columns: { key: string; label: string }[];
  rows: ({ id: string } & Record<string, string | number | null>)[];
}
export const getRegisterJobs = (tenantId: string, opts: { page: number; pageSize: number; q?: string; report?: string; branch?: string; quotation?: string }) =>
  apiClient.get<RegisterJobsPage>("/erp-register/jobs", {
    params: { tenant_id: tenantId, page: opts.page, page_size: opts.pageSize, q: opts.q || undefined, report: opts.report || undefined,
              branch: opts.branch || undefined, quotation: opts.quotation || undefined },
  }).then((r) => r.data);

/** All jobs as an Excel file: every row the filters show, in the columns given (keys, in order). */
export async function exportRegisterJobs(tenantId: string, opts: { columns: string[]; q?: string; report?: string; branch?: string; quotation?: string }): Promise<void> {
  const { data, headers } = await apiClient.get<Blob>("/erp-register/jobs/export", {
    responseType: "blob",
    params: { tenant_id: tenantId, columns: opts.columns.join(","), q: opts.q || undefined, report: opts.report || undefined,
              branch: opts.branch || undefined, quotation: opts.quotation || undefined },
  });
  const match = /filename="?([^"]+)"?/.exec(String(headers["content-disposition"] ?? ""));
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? "erp-job-register.xlsx";
  a.click();
  URL.revokeObjectURL(url);
}
