import { apiClient } from "./client";

/** One column: key = a value filled by itself (DsrList.sources), any other key = typed by the staff;
 *  value = the same text on every row. */
export interface DsrColumn {
  key: string;
  label: string;
  value?: string;
}

/** One sheet of the DSR: which jobs go on it (first match wins) and its fixed values. Empty lists = any. */
export interface DsrSheet {
  name: string;
  importer_contains?: string[];
  also_contains?: string[];
  not_contains?: string[];
  consignee?: string;
  department?: string;
  delivery_place?: string;
  extra?: string[];
  /** Its own columns; empty = the DSR's. */
  columns?: DsrColumn[];
  /** Lists every job of the DSR again (SEG's Duty sheet). */
  every_job?: boolean;
}

export type MailMode = "off" | "review" | "auto";

export interface DsrProfile {
  id?: string;
  format: string;
  name: string;
  enabled: boolean;
  run_time: string;
  match_by: "customer" | "importer" | "quotation";
  customer: string;
  stream: string;
  branches: string[];
  jobs_from: string | null;
  cleared_from: string | null;
  sheets: DsrSheet[];
  columns: DsrColumn[];
  cleared_sheet: string;
  cleared_columns: DsrColumn[];
  mail_mode: MailMode;
  mailbox_id: string;
  mail_to: string;
  mail_cc: string;
  send_time: string;
  send_days: number[];
  mail_subject: string;
  mail_body: string;
  hold_after_hours: number;
  /** Also look for a job's MBL / containers in the customer's mailboxes. */
  mail_search: "off" | "free" | "ai";
  changed_by?: string;
  updated_at?: string | null;
}

export interface DsrRun {
  id: string;
  status: string;
  error: string;
  trigger: string;
  counts: Record<string, number>;
  created_at: string | null;
  finished_at: string | null;
}

export interface DsrList {
  profiles: DsrProfile[];
  formats: { key: string; label: string; start: DsrProfile }[];
  sources: Record<string, string>;
  mail_defaults: { subject: string; body: string };
  mailboxes: { id: string; email: string }[];
  runs: DsrRun[];
}

export type DsrRow = Record<string, string | number | null>;

export interface DsrJob {
  ref: string;
  sheet: string;
  cleared: boolean;
  read_at: string | null;
  read_error: string;
}

export interface DsrMail {
  id: string;
  created_at: string | null;
  automatic: boolean;
  status: string;
  reason: string;
  from: string;
  to: string;
  cc: string;
  subject: string;
  file_name: string;
  jobs: number;
  sent_by: string;
  sent_at: string | null;
}

export interface DsrDetail {
  profile: DsrProfile;
  sheets: { name: string; columns: string[]; heads: Record<string, string>; rows: DsrRow[] }[];
  typed: Record<string, Record<string, string>>;
  jobs: DsrJob[];
  editable: string[];
  live: number;
  cleared: number;
  read: number;
  failed: number;
  mail_log: DsrMail[];
  mail_not_ready: string;
}

export const listDsrs = () => apiClient.get<DsrList>("/dsr").then((r) => r.data);
export const getDsr = (id: string) => apiClient.get<DsrDetail>(`/dsr/${id}`).then((r) => r.data);
export const saveDsr = (p: DsrProfile) =>
  (p.id ? apiClient.put<{ profile: DsrProfile }>(`/dsr/${p.id}`, p) : apiClient.post<{ profile: DsrProfile }>("/dsr", p)).then((r) => r.data.profile);
export const deleteDsr = (id: string) => apiClient.delete(`/dsr/${id}`).then((r) => r.data);
export const typeCell = (id: string, job: string, column: string, value: string) =>
  apiClient.put(`/dsr/${id}/cell`, { job, column, value }).then((r) => r.data);
export const readNow = (id: string) => apiClient.post(`/dsr/${id}/read-now`).then((r) => r.data);
/** hold = the ERP values are old or the last read failed: nothing was sent; ask again with anyway. */
export const sendDsr = (id: string, anyway = false) =>
  apiClient.post<{ status: string; reason?: string; hold: string }>(`/dsr/${id}/send`, { anyway }).then((r) => r.data);

export async function downloadDsr(id: string): Promise<void> {
  const r = await apiClient.get<Blob>(`/dsr/${id}/excel`, { responseType: "blob" });
  const cd = String(r.headers["content-disposition"] ?? "");
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? "DSR.xlsx";
  const url = URL.createObjectURL(r.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
