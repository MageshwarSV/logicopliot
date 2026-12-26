import { apiClient } from "./client";

/** Cargora Brain (backend: api/v1/brain.py). */
export interface BrainVolume { jobs: number; by_itself: number; by_itself_pct: number | null; minutes: number | null }
export interface BrainVolumes { total: BrainVolume; importers: { name: string; jobs: number }[]; streams: (BrainVolume & { stream: string })[] }
export interface BrainAfter {
  jobs: number; values: number; changed: number; changed_pct: number | null; kept_pct: number | null;
  topics: number | null; clean_jobs: number; clean_pct: number | null;
}
export interface BrainAfterField {
  key: string; sheet: string; column: string; jobs: number; values: number; pct: number | null; excluded: boolean; from: string; to: string;
  /** What usually happens to it, and the value it most often ends with. */
  advice: "same_filled" | "filled" | "cleared" | "same_value" | "changed"; common: string; common_pct: number | null;
}
export interface BrainAfterJob {
  job_id: string; erp_job_no: string; importer: string; stream: string; branch: string; values: number; changed: number;
  changed_pct: number | null; kept_pct: number | null; topics: number; lines_added: number; lines_removed: number;
}
/** The same share in the period before (last month, or as many days before). */
export interface BrainBefore { from: string; to: string; jobs: number; kept_pct: number | null }
export type BrainJobHead = BrainAfterJob & { created_at: string | null };
/** The nightly download of the final Excel files (backend: core/cargora_brain_pull.py). India time, "HH:MM". */
export interface BrainNightly {
  on: boolean; from: string; to: string;
  last: { status: "running" | "done" | "failed"; started_at: string | null; error: string; saved: number; failed: number; left: number } | null;
}
export interface BrainTeam {
  nightly: BrainNightly;
  customer: string; branches: string[]; refreshing: boolean;
  volume: BrainVolumes;
  after: {
    total: BrainAfter; weeks: (BrainAfter & { week: string })[]; groups: (BrainAfter & { branch: string; stream: string })[];
    fields: BrainAfterField[]; jobs: BrainAfterJob[];
  };
  before: BrainBefore;
}
export interface BrainCustomer {
  customer: string;
  volume: BrainVolumes;
  after: { total: BrainAfter; weeks: (BrainAfter & { week: string })[]; streams: (BrainAfter & { stream: string })[];
    jobs: Pick<BrainAfterJob, "erp_job_no" | "importer" | "stream" | "values" | "changed" | "kept_pct">[] };
  before: BrainBefore;
}
export interface BrainQuery { tenant_id: string; date_from: string; date_to: string; stream?: string; branch?: string; importer?: string }
export interface BrainJobChange { key: string; sheet: string; column: string; lines: string[]; before: string; after: string; excluded: boolean }

export async function getCustomers(): Promise<{ id: string; name: string }[]> {
  return (await apiClient.get("/support/brain/customers")).data;
}
export async function getTeam(params: BrainQuery): Promise<BrainTeam> {
  return (await apiClient.get<BrainTeam>("/support/brain/team", { params })).data;
}
export async function getCustomer(params: BrainQuery): Promise<BrainCustomer> {
  return (await apiClient.get<BrainCustomer>("/support/brain/customer", { params })).data;
}
export async function getJob(tenant_id: string, job_id: string): Promise<{ job: BrainJobHead; changes: BrainJobChange[] }> {
  return (await apiClient.get("/support/brain/job", { params: { tenant_id, job_id } })).data;
}
export async function saveSetting(body: { tenant_id: string; field: string; erp_own: boolean }): Promise<void> {
  await apiClient.put("/support/brain/settings", body);
}
export async function saveNightly(body: { tenant_id: string; on: boolean; start: string; end: string }): Promise<void> {
  await apiClient.put("/support/brain/nightly", body);
}
export async function refreshBrain(): Promise<{ started: boolean }> {
  return (await apiClient.post("/support/brain/refresh")).data;
}
