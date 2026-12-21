import { apiClient } from "./client";

/** ERP Column Rules (backend: api/v1/erp_rules.py). */
export interface ErpRule {
  required?: boolean;
  length?: number;
  length_mode?: "exact" | "max";
  master?: "country" | "currency" | "unit";
  number?: boolean;
  pattern?: string;
  message?: string;
  uppercase?: boolean;
  off?: boolean;
  allowed?: string[];
  length_when?: { column: string; lengths: Record<string, number> };
}

export interface RuleTemplate { id: string; name: string; tenant: string; mode: string | null; rules_saved: number; suggestions: number }

export interface RuleColumn {
  key: string;
  sheet: string;
  header: string;
  field: string;
  fixed_value: string | null;
  builtin: (ErpRule & { builtin: true }) | null;
  builtin_text: string | null;
  rule: ErpRule | null;
  active_text: string | null;
}

export interface RuleCheckItem { display: string; where: string; sent: string[]; needs: string; fixable: boolean }

export async function listTemplates(): Promise<RuleTemplate[]> {
  const { data } = await apiClient.get<RuleTemplate[]>("/erp-rules/templates");
  return data;
}

export async function getColumns(groupId: string): Promise<{ id: string; name: string; columns: RuleColumn[]; suggestions: RuleSuggestion[]; masters: Record<string, string> }> {
  const { data } = await apiClient.get(`/erp-rules/${groupId}`);
  return data;
}

export async function saveRules(groupId: string, rules: Record<string, ErpRule>): Promise<{ saved: number }> {
  const { data } = await apiClient.put(`/erp-rules/${groupId}`, { rules });
  return data;
}

export async function copyFrom(groupId: string, otherId: string): Promise<{ copied: number; skipped: number }> {
  const { data } = await apiClient.post(`/erp-rules/${groupId}/copy-from/${otherId}`);
  return data;
}

export async function checkJob(groupId: string, reference: string): Promise<{ reference: string; items: RuleCheckItem[] }> {
  const { data } = await apiClient.get(`/erp-rules/${groupId}/check`, { params: { reference } });
  return data;
}

export interface RuleSuggestion {
  key: string; sheet: string; header: string; field: string;
  rule: ErpRule & { needs_list?: boolean };
  rule_text: string; erp_text: string | null; count: number; last_job: string | null; last_at: string | null;
}

export async function acceptSuggestion(groupId: string, key: string): Promise<void> {
  await apiClient.post(`/erp-rules/${groupId}/suggestions/accept`, { key });
}

export async function dismissSuggestion(groupId: string, key: string): Promise<void> {
  await apiClient.post(`/erp-rules/${groupId}/suggestions/dismiss`, { key });
}

/** P4 - what the ERP would refuse in the job's current values (GET /jobs/{id}/erp-check). */
export async function getJobErpCheck(jobId: string): Promise<{ checked: boolean; items: import("../types/jobs").ErpHelpItem[]; excel_edited: boolean }> {
  const { data } = await apiClient.get(`/jobs/${jobId}/erp-check`);
  return data;
}

/** The country / currency list for a code box's search dropdown - fetched once per list. */
export interface MasterEntry { code: string; name: string }
const masterCache: Record<string, Promise<MasterEntry[]>> = {};
/** "country_name": the same countries, but the value is the NAME ("CHINA") - for a box whose ERP
 *  columns take names (eRoyal, 5WAY); the code rides along as the label. */
export function getMasterList(kind: "country" | "country_name" | "currency"): Promise<MasterEntry[]> {
  if (!masterCache[kind]) {
    masterCache[kind] = apiClient.get<MasterEntry[]>(`/erp-rules/masters/${kind}`).then((r) => r.data)
      .catch((err) => { delete masterCache[kind]; throw err; });
  }
  return masterCache[kind];
}

/** R7 - ERP Field Configuration: one row per ERP Excel column (GET /erp-rules/{id}/config). */
export type MappingStatus = "configured" | "missing" | "invalid" | "not_used";
export interface ConfigRow {
  key: string;
  sheet: string;
  scope: string;
  column: string;
  header: string;
  erp_field: string;
  document: string;
  doc_field: string;
  per_line: boolean;
  fixed_value: string | null;
  mandatory: boolean;
  suggest_mandatory: boolean;
  suggest_strength: "strong" | "data" | null;
  mandatory_reasons: string[];
  rules: string[];
  rule: ErpRule | null;
  builtin: boolean;
  status: MappingStatus;
  problems: string[];
  excel_file: string;
  refused: number;
  refused_last: string | null;
  fill_pct: number | null;
  accepted_values: string[] | null;
}
export interface ConfigSummary {
  total: number; configured: number; missing: number; invalid: number; not_used: number;
  mandatory: number; suggested: number; suggested_strong: number; refused: number;
}
export interface FieldConfig {
  id: string; name: string; excel_file: string; rows: ConfigRow[]; summary: ConfigSummary;
  analysis: { at: string | null; jobs: number }; masters: Record<string, string>;
}

export async function getFieldConfig(groupId: string): Promise<FieldConfig> {
  const { data } = await apiClient.get<FieldConfig>(`/erp-rules/${groupId}/config`);
  return data;
}

export async function analyseJobs(groupId: string): Promise<{ jobs: number; columns: number }> {
  const { data } = await apiClient.post(`/erp-rules/${groupId}/analyse`);
  return data;
}

export async function setMandatory(groupId: string, keys: string[], required: boolean): Promise<{ changed: number }> {
  const { data } = await apiClient.post(`/erp-rules/${groupId}/mandatory`, { keys, required });
  return data;
}

/** The configuration by document and field - the operator's view (GET /erp-rules/{id}/fields). */
export interface FieldTarget {
  key: string; sheet: string; column: string; header: string; mandatory: boolean;
  rule: ErpRule | null; builtin: boolean; accepted_values: string[] | null; refused: number; fill_pct: number | null;
}
export interface FieldSuggestion { kind: "mandatory" | "rule" | "note" | "covered"; strong: boolean; text: string; keys: string[]; rule?: ErpRule }
export interface FieldItem {
  label: string; display: string; group: string; kind: "document" | "job" | "missing";
  documents: string[]; per_line: boolean; targets: FieldTarget[];
  mandatory: "all" | "some" | "none"; validation: string[]; issues: string[]; suggestions: FieldSuggestion[];
  status: MappingStatus; refused: number;
}
export interface FieldView {
  id: string; name: string; excel_file: string; fields: FieldItem[];
  fixed: { key: string; sheet: string; column: string; header: string; value: string | null }[];
  counts: { fields: number; with_issues: number; with_suggestions: number };
}

export async function getFieldView(groupId: string): Promise<FieldView> {
  const { data } = await apiClient.get<FieldView>(`/erp-rules/${groupId}/fields`);
  return data;
}

/** Self-healing level 3: a fix learned from a person's correction to a refused box. */
export interface ValueFix {
  id: string; field: string; from: string; to: string; status: "suggested" | "approved" | "retired";
  seen: number; note: string; example_job_id: string; decided_by: string; decided_at: string | null;
}

export async function listValueFixes(groupId: string): Promise<ValueFix[]> {
  const { data } = await apiClient.get<{ items: ValueFix[] }>(`/erp-rules/${groupId}/value-fixes`);
  return data.items;
}

/** approve | retire | suggest (back to waiting) - the SaaS Admin's decision. */
export async function decideValueFix(id: string, action: "approve" | "retire" | "suggest", to?: string): Promise<ValueFix> {
  const { data } = await apiClient.post<ValueFix>(`/erp-rules/value-fixes/${id}/${action}`, to ? { to } : {});
  return data;
}

/** Quotation skill: which ERP importer + branch code pairs went into the ERP / were not found. */
export interface QuotationStats {
  on: boolean; importer_box: string | null; branch_box: string | null;
  rows: { importer: string; branch: string; worked: number; failed: number }[];
}

export async function getQuotationStats(groupId: string): Promise<QuotationStats> {
  const { data } = await apiClient.get<QuotationStats>(`/erp-rules/${groupId}/quotations`);
  return data;
}

export async function setQuotationCheck(groupId: string, on: boolean): Promise<{ on: boolean }> {
  const { data } = await apiClient.post<{ on: boolean }>(`/erp-rules/${groupId}/quotations/switch`, { on });
  return data;
}
