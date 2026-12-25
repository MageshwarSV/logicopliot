import { apiClient } from "./client";

/** Cargora Brain (backend: api/v1/brain.py). */
export interface BrainBefore {
  jobs: number; values: number; changed: number; accuracy: number | null; clean_jobs: number; clean_pct: number | null;
  by_itself: number; by_itself_pct: number | null; minutes: number | null;
}
export interface BrainAfter {
  jobs: number; values: number; changed: number; changed_pct: number | null; kept_pct: number | null;
  topics: number | null; clean_jobs: number; clean_pct: number | null;
}
export interface BrainAfterField {
  field: string; jobs: number; values: number; pct: number | null; erp_own: boolean; from: string; to: string;
}
export interface BrainAfterJob {
  job_id: string; erp_job_no: string; importer: string; stream: string; branch: string; values: number; changed: number;
  topics: number; lines_added: number; lines_removed: number;
}
export interface BrainTeam {
  customer: string; show_erp: boolean; branches: string[]; refreshing: boolean;
  before: {
    total: BrainBefore; weeks: (BrainBefore & { week: string })[]; streams: (BrainBefore & { stream: string })[];
    fields: { field: string; jobs: number; values: number; pct: number | null }[];
  };
  after: {
    total: BrainAfter; weeks: (BrainAfter & { week: string })[]; groups: (BrainAfter & { branch: string; stream: string })[];
    fields: BrainAfterField[]; jobs: BrainAfterJob[];
  };
}
export interface BrainCustomer {
  customer: string;
  before: { total: BrainBefore; weeks: (BrainBefore & { week: string })[]; streams: (BrainBefore & { stream: string })[] };
  after: { total: BrainAfter; weeks: (BrainAfter & { week: string })[] } | null;
}
export interface BrainQuery { tenant_id: string; date_from: string; date_to: string; stream?: string; branch?: string }

export async function getCustomers(): Promise<{ id: string; name: string }[]> {
  return (await apiClient.get("/support/brain/customers")).data;
}
export async function getTeam(params: BrainQuery): Promise<BrainTeam> {
  return (await apiClient.get<BrainTeam>("/support/brain/team", { params })).data;
}
export async function getCustomer(params: BrainQuery): Promise<BrainCustomer> {
  return (await apiClient.get<BrainCustomer>("/support/brain/customer", { params })).data;
}
export async function saveSetting(body: { tenant_id: string; field?: string; erp_own?: boolean; show_erp?: boolean }): Promise<void> {
  await apiClient.put("/support/brain/settings", body);
}
export async function refreshBrain(): Promise<{ started: boolean }> {
  return (await apiClient.post("/support/brain/refresh")).data;
}
