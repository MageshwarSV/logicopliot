import { apiClient } from "./client";

/** Reports -> User Job Summary (backend: GET /jobs/user-summary in api/v1/jobs.py). */
export interface UserJobSummaryRow {
  user_id: string | null;
  name: string;
  avatar_url: string | null;
  /** Production Support, all customers: whose user this is ("" otherwise). */
  customer?: string;
  total: number;
  completed: number;
  /** The red "Failed" badge's jobs - counted on their own, never in pending. */
  failed: number;
  pending: number;
}

export interface UserJobSummary {
  modes: string[];
  mode: string | null;
  /** ERP branches seen in this operation and period; `branch` = the one picked, null = all. */
  branches: string[];
  branch: string | null;
  /** Production Support only. */
  customers?: { id: string; name: string }[];
  customer_id?: string | null;
  date_from: string;
  date_to: string;
  users: UserJobSummaryRow[];
  totals: { total: number; completed: number; failed: number; pending: number };
}

export interface UserJobSummaryParams {
  mode?: string;
  branch?: string;
  /** Production Support only: one customer, or none = all customers. */
  tenant_id?: string;
  date_from: string;
  date_to: string;
}

export async function getUserJobSummary(params: UserJobSummaryParams): Promise<UserJobSummary> {
  const { data } = await apiClient.get<UserJobSummary>("/jobs/user-summary", { params });
  return data;
}

export async function getSupportUserJobSummary(params: UserJobSummaryParams): Promise<UserJobSummary> {
  const { data } = await apiClient.get<UserJobSummary>("/support/user-summary", { params });
  return data;
}

export function downloadSupportUserJobSummary(params: UserJobSummaryParams): Promise<void> {
  return download("/support/user-summary/export", params);
}

export function downloadUserJobSummary(params: UserJobSummaryParams): Promise<void> {
  return download("/jobs/user-summary/export", params);
}

async function download(path: string, params: UserJobSummaryParams): Promise<void> {
  const { data, headers } = await apiClient.get<Blob>(path, { params, responseType: "blob" });
  const match = /filename="?([^"]+)"?/.exec(String(headers["content-disposition"] ?? ""));
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? "User_Job_Summary.xlsx";
  a.click();
  URL.revokeObjectURL(url);
}
