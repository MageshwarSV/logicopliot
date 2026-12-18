import { apiClient } from "./client";

/** One column of the mail's table and the script field it feeds. per_line = one value per
 *  line (Part No, quantity); otherwise one per group, taken from its first line (BE No). */
export interface TableRunColumn {
  column: string;
  field: string;
  per_line: boolean;
  /** Other headings the same column comes under in another customer's file. */
  also?: string[];
  /** Used when a file has no such column (or the cell is blank); the column is then optional. */
  default?: string;
  /** "May be missing": a file without this column is still read (value left blank). */
  optional?: boolean;
}

/** A mailbox's "Mail table → ERP" setup (Ex-Bond). See backend app/core/mail_table_runs.py. */
export interface TableRunConfig {
  enabled: boolean;
  name: string;
  script_id: string | null;
  group_by: string;
  columns: TableRunColumn[];
  result_column: string;
  result_capture: string;
  reply: boolean;
  /** Empty = reply to the sender; an address here gets every reply instead (testing). */
  reply_to: string;
  /** A group the mail already has a result for is not entered again (off = enter it anyway). */
  skip_existing: boolean;
  /** The reply goes by itself only when every group has its result; otherwise it waits. */
  reply_only_complete: boolean;
  dry_run: boolean;
  dry_run_before_step: number | null;
  workers: number;
  /** Only lines whose column holds one of these values are entered. */
  only_if?: { column: string; in: string[] } | null;
  /** The mailbox's rules in plain words: which groups to enter and on which branch. */
  rules?: string;
  /** No table has the configured headings: the AI reads the mail and says which table and which
   *  heading is each column (the values are still copied from the mail, never typed by the AI). */
  ai_read?: boolean;
  /** What the AI should know about these mails, in plain words. */
  ai_hint?: string;
}

export const DEFAULT_TABLE_RUN_CONFIG: TableRunConfig = {
  enabled: false,
  name: "Ex-Bond",
  script_id: null,
  group_by: "WH.BOE NO",
  columns: [
    { column: "WH.BOE NO", field: "BE No", per_line: false },
    { column: "WH.BOE Date", field: "WH.BOE Date", per_line: false },
    { column: "CHA", field: "CHA", per_line: false },
    { column: "Custom House", field: "Custom House", per_line: false },
    { column: "BOE PN", field: "Part No", per_line: true },
    { column: "Sum of Match Quantity", field: "Sum of Match Quantity", per_line: true },
  ],
  result_column: "EXBOND JOB NO",
  result_capture: "ERP_Job_No",
  reply: true,
  reply_to: "",
  skip_existing: true,
  reply_only_complete: true,
  dry_run: true,
  dry_run_before_step: null,
  workers: 3,
  only_if: null,
  rules: "",
  ai_read: false,
  ai_hint: "",
};

export interface TableRun {
  id: string;
  name: string;
  mailbox_id: string | null;
  sender: string | null;
  subject: string | null;
  status: string;
  groups_total: number;
  counts: Record<string, number>;
  stuck: number;
  note: string | null;
  dry_run: boolean;
  replied_at: string | null;
  reply_error: string | null;
  /** finished, reply not sent - waiting for every group's job number (or Send the reply now) */
  reply_waiting: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface TableRunItem {
  id: string;
  position: number;
  group_key: string;
  status: string;
  stuck: boolean;
  result: string | null;
  error: string | null;
  attempts: number;
  lines: number;
  values: Record<string, string>;
  rows: Record<string, string[]>;
  has_screenshot: boolean;
  started_at: string | null;
  finished_at: string | null;
}

export async function listTableRuns(): Promise<{ queue: { waiting: number; running: number; redis: boolean }; runs: TableRun[] }> {
  const { data } = await apiClient.get("/email-puller/table-runs");
  return data;
}

export async function getTableRun(id: string): Promise<TableRun & { items: TableRunItem[] }> {
  const { data } = await apiClient.get(`/email-puller/table-runs/${id}`);
  return data;
}

/** Failed or stuck groups back on the queue (all of them, or the ones named). */
export async function retryTableRun(id: string, itemIds?: string[]): Promise<{ queued: number }> {
  const { data } = await apiClient.post(`/email-puller/table-runs/${id}/retry`, { item_ids: itemIds ?? null });
  return data;
}

/** A mail whose table was not found (0 BOEs) read again with the mailbox's setup as it is now. */
export async function readTableRunAgain(id: string): Promise<{ run_id: string; status: string; groups_total: number; note: string | null }> {
  const { data } = await apiClient.post(`/email-puller/table-runs/${id}/read-again`);
  return data;
}

export async function resendTableRunReply(id: string): Promise<{ replied_at: string | null; reply_error: string | null }> {
  const { data } = await apiClient.post(`/email-puller/table-runs/${id}/send-reply`);
  return data;
}

/** The job number typed in by hand (read off the ERP) for a "check ERP" or failed group. */
export async function setTableRunItemResult(itemId: string, result: string): Promise<TableRunItem> {
  const { data } = await apiClient.post(`/email-puller/table-runs/items/${itemId}/result`, { result });
  return data;
}

/** The last screen of a group's run, as a blob URL to show. */
export async function tableRunScreenshot(itemId: string): Promise<string> {
  const { data } = await apiClient.get(`/email-puller/table-runs/items/${itemId}/screenshot`, { responseType: "blob" });
  return URL.createObjectURL(data);
}
