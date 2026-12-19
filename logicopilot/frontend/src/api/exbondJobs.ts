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
  /** The ERP screen the robot last saw for this BOE can be opened. */
  has_screenshot: boolean;
  /** The robot's step-by-step log of the last ERP run can be opened. */
  has_log: boolean;
  finished_at: string | null;
}

/** One Ex-Bond mail the signed-in person sent. `note` says why when no BOE could be read. */
export interface ExbondMail {
  id: string;
  sender: string | null;
  /** Sent by the signed-in person. */
  mine: boolean;
  subject: string | null;
  status: string;
  boes_total: number;
  counts: Record<string, number>;
  note: string | null;
  replied_at: string | null;
  created_at: string | null;
  items: ExbondBoe[];
}

/** "mine" = the mails the signed-in person sent; "all" = every one of their company's. */
export async function listExbondJobs(scope: "mine" | "all" = "mine"): Promise<ExbondMail[]> {
  const { data } = await apiClient.get<{ runs: ExbondMail[] }>("/exbond-jobs", { params: { scope } });
  return data.runs;
}

/** Run a mail's failed BOEs again - all of them, or just the ones named. A named "Check ERP" BOE
 *  only with includeCheck, after the person confirmed it is NOT in the ERP. */
export async function retryExbond(runId: string, itemIds?: string[], includeCheck = false): Promise<number> {
  const { data } = await apiClient.post<{ queued: number }>(`/exbond-jobs/${runId}/retry`,
    { item_ids: itemIds ?? null, include_check: includeCheck });
  return data.queued;
}

/** Save job no: the job number read off the ERP for a "Check ERP" / failed BOE - it becomes done. */
export async function saveExbondJobNo(itemId: string, jobNo: string): Promise<void> {
  await apiClient.put(`/exbond-jobs/items/${itemId}/job-no`, { job_no: jobNo });
}

/** The robot's step-by-step log of a BOE's last ERP run. */
export async function exbondLog(itemId: string): Promise<string> {
  const { data } = await apiClient.get<{ log: string }>(`/exbond-jobs/items/${itemId}/log`);
  return data.log;
}

/** Send the mail's reply again - to the person who sent the mail. Returns the address it went to. */
export async function sendExbondReply(runId: string): Promise<string> {
  const { data } = await apiClient.post<{ sent_to: string }>(`/exbond-jobs/${runId}/send-reply`);
  return data.sent_to;
}

/** The ERP screen the robot last saw for a BOE, as a blob URL to show. */
export async function exbondScreenshot(itemId: string): Promise<string> {
  const { data } = await apiClient.get(`/exbond-jobs/items/${itemId}/screenshot`, { responseType: "blob" });
  return URL.createObjectURL(data);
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
