import { apiClient } from "./client";

/** One BOE of an Ex-Bond mail: its job number when done, else the exact reason (the same words
 *  the reply mail carries). See backend app/api/v1/exbond_jobs.py. */
export interface ExbondBoe {
  id: string;
  position: number;
  boe: string;
  status: "waiting" | "running" | "done" | "failed" | "check" | "skipped" | string;
  job_no: string | null;
  reason: string | null;
  finished_at: string | null;
}

/** One Ex-Bond mail the signed-in person sent. `note` says why when no BOE could be read. */
export interface ExbondMail {
  id: string;
  sender: string | null;
  subject: string | null;
  status: string;
  boes_total: number;
  counts: Record<string, number>;
  note: string | null;
  replied_at: string | null;
  created_at: string | null;
  items: ExbondBoe[];
}

export async function listExbondJobs(): Promise<ExbondMail[]> {
  const { data } = await apiClient.get<{ runs: ExbondMail[] }>("/exbond-jobs");
  return data.runs;
}

/** The sidebar badge: mails with a BOE that failed or needs checking. */
export async function exbondAttentionCount(): Promise<number> {
  const { data } = await apiClient.get<{ count: number }>("/exbond-jobs/count");
  return data.count;
}

/** Super Admin: switch the Ex-Bond Jobs page on / off for one person. */
export async function setExbondAccess(userId: string, enabled: boolean): Promise<boolean> {
  const { data } = await apiClient.put<{ exbond_access: boolean }>(`/exbond-jobs/access/${userId}`, { enabled });
  return data.exbond_access;
}
