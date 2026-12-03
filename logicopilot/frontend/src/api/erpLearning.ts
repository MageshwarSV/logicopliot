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
}

const base = "/erp-learning";

export async function getSummary(templateId = ""): Promise<LearningSummary> {
  return (await apiClient.get(`${base}/summary`, { params: { template_id: templateId } })).data;
}

export async function listCorrections(params: { template_id?: string; nature?: string; job_field?: string }): Promise<Correction[]> {
  return (await apiClient.get(`${base}/corrections`, { params })).data;
}
