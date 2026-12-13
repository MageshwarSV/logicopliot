import { apiClient } from "./client";

/** Master Data > Fixed value skills: "for these jobs, this field is always this value"
 *  (backend app/api/v1/fixed_value_skills.py). */

const BASE = "/fixed-value-skills";

export type Target = "field" | "excel" | "erp";
export type Mode = "always" | "if_empty";

export interface FixedValueSkill {
  id: string;
  tenant_id: string | null;
  level: "customer" | "trade";
  customer: string;
  direction: string;
  group_id: string | null;
  template: string;
  shipment_type: string;
  branch: string;
  client: string;
  target: Target;
  field: string;
  field_display: string;
  excel_sheet: string;
  excel_column: string;
  value: string;
  mode: Mode;
  note: string;
  status: "draft" | "live" | "stopped";
  /** "stopped" = Cargora stopped it. (pending / confirmed: the SaaS Admin's final approval, removed 13 Dec 2026.) */
  review: "" | "pending" | "confirmed" | "stopped";
  created_by: string;
  approved_by: string;
  approved_at: string | null;
  reviewed_by: string;
  reviewed_at: string | null;
  updated_at: string | null;
  /** When it last set a job's value (null = never yet). */
  last_used_at: string | null;
  /** Jobs it has set a value on. */
  jobs: number;
}

export interface SkillInput {
  tenant_id?: string | null;
  direction: string;
  group_id: string | null;
  branch: string;
  client: string;
  target: Target;
  field: string;
  field_display: string;
  excel_sheet: string;
  excel_column: string;
  value: string;
  mode: Mode;
  note: string;
  approve?: boolean;
}

/** lines: an item-line field - a skill on it sets every line. */
export interface TemplateField { field: string; display: string; tab: string; lines?: boolean }
/** A field only the ERP screen shows: the ERP script types it, the Excel does not carry it. */
export interface ErpScreenField { field: string; display: string; on_screen: boolean; lines: boolean; script: string }
export interface ExcelColumn { sheet: string; column: string; field: string; on_screen: boolean; now: string }
export interface Choices {
  templates: { id: string; name: string; shipment_type: string }[];
  fields: TemplateField[];
  excel_columns: ExcelColumn[];
  erp_fields: ErpScreenField[];
  branches: string[];
}
export interface HistoryEntry {
  action: string;
  by: string;
  role: string;
  at: string;
  before: Partial<SkillInput> | null;
  after: Partial<SkillInput> & { status?: string } | null;
  note: string;
}
export interface ImportResult { created: number; changed: number; errors: { row: number; error: string }[]; jobs_updated: number }

export async function listSkills(params: { tenant_id?: string; review?: string } = {}) {
  const { data } = await apiClient.get<{ skills: FixedValueSkill[]; can_review: boolean }>(BASE, { params });
  return data;
}

export async function getChoices(params: { tenant_id?: string; group_id?: string }) {
  const { data } = await apiClient.get<Choices>(`${BASE}/choices`, { params });
  return data;
}

export async function getClients(params: { tenant_id?: string; group_id?: string; q?: string }) {
  const { data } = await apiClient.get<{ name: string; jobs: number }[]>(`${BASE}/clients`, { params });
  return data;
}

export async function createSkill(body: SkillInput) {
  const { data } = await apiClient.post<{ id: string; jobs_updated: number }>(BASE, body);
  return data;
}

export async function editSkill(id: string, body: SkillInput) {
  const { data } = await apiClient.put<{ id: string; jobs_updated: number }>(`${BASE}/${id}`, body);
  return data;
}

export async function act(id: string, action: "approve" | "stop", note = "") {
  const { data } = await apiClient.post<{ id: string; jobs_updated?: number }>(`${BASE}/${id}/${action}`, { note });
  return data;
}

export async function deleteSkill(id: string) {
  const { data } = await apiClient.delete<{ id: string; jobs_updated: number }>(`${BASE}/${id}`);
  return data;
}

/** A "field = value" skill still in Skills (taught, or made before 13 Dec 2026) - moved here or set aside. */
export interface ToMove {
  id: string; title: string; field: string; field_display: string; client: string; value: string;
  template: string; status: "live" | "stopped" | "draft"; created_at: string | null;
}

export async function listToMove(tenant_id?: string) {
  const { data } = await apiClient.get<{ skills: ToMove[] }>(`${BASE}/to-move`, { params: { tenant_id } });
  return data;
}

export async function moveSkill(ruleId: string) {
  const { data } = await apiClient.post<{ id: string; existing: boolean; status: string }>(`${BASE}/to-move/${ruleId}/move`);
  return data;
}

export async function setAsideSkill(ruleId: string) {
  const { data } = await apiClient.post<{ id: string }>(`${BASE}/to-move/${ruleId}/set-aside`);
  return data;
}

export async function getHistory(id: string) {
  const { data } = await apiClient.get<HistoryEntry[]>(`${BASE}/${id}/history`);
  return data;
}

export async function downloadSheet(tenant_id?: string) {
  const { data } = await apiClient.get<Blob>(`${BASE}/export`, { params: { tenant_id }, responseType: "blob" });
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = "fixed-value-skills.xlsx";
  a.click();
  URL.revokeObjectURL(url);
}

export async function uploadSheet(file: File, approve: boolean, tenant_id?: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("approve", approve ? "true" : "false");
  if (tenant_id) form.append("tenant_id", tenant_id);
  const { data } = await apiClient.post<ImportResult>(`${BASE}/import`, form);
  return data;
}

/** A value people keep putting in by hand for one client, offered as a ready-made skill. */
export interface Suggestion {
  key: string;
  group_id: string;
  template: string;
  shipment_type: string;
  client: string;
  target: Target;
  field: string;
  field_display: string;
  excel_sheet: string;
  excel_column: string;
  value: string;
  jobs: number;
  share: number;
  /** operators (typed on the job screen) / erp (changed in the ERP) / checklist -> how many times */
  sources: Record<string, number>;
  examples: string[];
  other_values: { value: string; times: number }[];
}

export async function listSuggestions(tenant_id?: string) {
  const { data } = await apiClient.get<{ suggestions: Suggestion[]; need_customer: boolean }>(`${BASE}/suggestions`, { params: { tenant_id } });
  return data;
}

export async function hideSuggestion(key: string, tenant_id?: string) {
  await apiClient.post(`${BASE}/suggestions/hide`, { key, tenant_id });
}
