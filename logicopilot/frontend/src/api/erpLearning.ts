import { apiClient } from "./client";

/** ERP Learning (backend: api/v1/erp_learning.py). What changed between what Cargora SENT to the ERP
 *  and what the ERP finally held, per field. Read only. */
export interface LearningField {
  job_field: string;
  sheet: string;
  column: string;
  nature: string;
  corrections: number;
  jobs: number;
  example: { sent: string; final: string; job_reference: string; importer: string } | null;
  /** Marked "Not for skills" (e.g. IGM Date): a fact of one shipment - greyed, left out of the totals. */
  not_for_skills?: boolean;
}

export interface LearningRun {
  id: string;
  kind: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  counts: Record<string, number>;
  error: string;
}

export interface LearningSummary {
  suggested_skills: Partial<Record<"draft" | "approved" | "retired", number>>;
  jobs_compared: number;
  corrections: number;
  business: number;
  format: number;
  not_for_skills?: number;      // differences on "Not for skills" fields, left out of the totals above
  unsure?: number;              // "Not sure": may be the ERP's way of writing - a person sorts them
  snapshots: Record<string, number>;
  fields: LearningField[];
  runs: LearningRun[];
  templates: { id: string; name: string; customer: string }[];
}

export interface Correction {
  id: string;
  job_id: string;
  job_reference: string;
  importer: string;
  stream: string;
  office: string;
  job_field: string;
  standard_field: string;
  sheet: string;
  column: string;
  line_key: string;
  sent: string;
  final: string;
  kind: string;
  nature: string;
  created_at: string | null;
  not_for_skills?: boolean;
}

const base = "/erp-learning";

/** One "Not sure" pair: may be the ERP's way of writing the value - a person sorts it. */
export interface UnsurePair {
  id: string; customer: string; job_field: string; sheet: string; column: string; sent: string; final: string; jobs: number;
  example: { job_id: string; job_reference: string; importer: string };
}
export async function listUnsure(templateId = ""): Promise<UnsurePair[]> {
  return (await apiClient.get(`${base}/unsure`, { params: { template_id: templateId } })).data;
}
export async function decideUnsure(correctionId: string, nature: "format" | "business", saveMap = true): Promise<{ sorted: number; map_saved: boolean }> {
  return (await apiClient.post(`${base}/unsure/decide`, { correction_id: correctionId, nature, save_map: saveMap })).data;
}

export async function getSummary(templateId = ""): Promise<LearningSummary> {
  return (await apiClient.get(`${base}/summary`, { params: { template_id: templateId } })).data;
}

export async function listCorrections(params: { template_id?: string; nature?: string; job_field?: string }): Promise<Correction[]> {
  return (await apiClient.get(`${base}/corrections`, { params })).data;
}

/** Phase 8 - screen-only work: ERP-only data per template + sheet, and where it is done on the screen map. */
export interface WorkPath {
  id: string; status: "suggested" | "confirmed" | "rejected"; steps: string[]; screen: string; note: string; set_by_name: string;
  fields: { header: string; label: string; score: number }[];
}
export interface ScreenTask {
  template_id: string; template: string; tenant_id: string; erp_name: string; sheet: string; title: string;
  kind: "screen_only" | "excel_gap"; jobs: number; headers: { header: string; jobs: number; example: string }[];
  work_path: WorkPath | null;
}
export interface ShowMeRun {
  id: string; status: string; started_at: string | null; error: string; job_no: string; task: string;
  steps: { tab: string; clicked?: boolean; error?: string }[]; fields: { label: string; value: string; found: boolean }[];
  has_screenshot: boolean; closed_by_erp: boolean | null;
}
export async function getScreenTasks(templateId = ""): Promise<ScreenTask[]> {
  return (await apiClient.get(`${base}/screen-tasks`, { params: { template_id: templateId } })).data.tasks;
}
export async function suggestWorkPaths(): Promise<{ tasks: number; suggested: unknown[]; kept: number; no_map: number; no_match: string[] }> {
  return (await apiClient.post(`${base}/work-paths/suggest`)).data;
}
export async function setWorkPath(id: string, status: WorkPath["status"]): Promise<{ id: string; status: string; set_by_name: string }> {
  return (await apiClient.patch(`${base}/work-paths/${id}`, { status })).data;
}
export async function getShowMeRuns(): Promise<ShowMeRun[]> {
  return (await apiClient.get(`${base}/show-me`)).data;
}
export const showMeShotUrl = (id: string) => `${apiClient.defaults.baseURL}${base}/show-me/${id}/screenshot`;
