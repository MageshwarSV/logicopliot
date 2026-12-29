import { apiClient } from "./client";

/** Super Admin > OOC Copy Automation: OOC's own mailboxes (not Mail intake) -> ICEGATE's final OOC copy ->
 *  matched ERP job -> the customer emails set for the job's ERP quotation name + branch (app/core/ooc_copies.py). */
/** ooc = import, the final OOC copy of a Bill of Entry; leo = export, the final LEO copy of a Shipping Bill. */
export type CopyKind = "ooc" | "leo";
export type OocMode = "watch" | "test" | "on" | "paused";

export interface OocMailbox {
  id: string; copy_kind: CopyKind; tenant_id: string; tenant: string; email: string; name: string; provider: string; mode: OocMode;
  start_from: string | null; live_from: string | null; check_every_minutes: number; last_check_at: string | null; last_error: string;
  test_email: string; changed_by: string; updated_at: string | null; counts: Record<string, number>;
  footer_on: boolean; footer_text: string; footer_default: string; footer_preview: string;
  /** own = from this mailbox; cargora = "<customer> via Cargora AI" (only once Cargora's sending account is set up). */
  /** LEO: how each branch's copies go out; a branch not in branch_how gets send_how. */
  send_how: SendHow; branch_how: Record<string, SendHow>; branches: string[];
  send_from: "own" | "cargora"; reply_to: string; cargora_sender_ready: boolean;
}
export interface OocCopy {
  id: string; received_at: string | null; checked_at: string | null; subject: string; be_no: string; be_date: string;
  port_code: string; mode: string; received_mode: string; last_checked_at: string | null; erp_job_no: string; party_name: string;
  quotation: string; quotation_branch: string; quotation_from: string; emails: string; status: string;
  reason: string; sent_at: string | null; test_sent_at: string | null;
  /** A reply-all copy: the mail conversation it goes into, why, and the others a person can pick. */
  reply: { why: string; chain: string; picked_by: string; chains: MailChain[] } | null;
}
/** reply = reply-all in the job's checklist / pre-alert mail; emails = the quotation's customer emails; off = not sent. */
export type SendHow = "reply" | "emails" | "off";
export interface MailChain {
  key: string; subject: string; mails: number; last_at: string; checklist: "sent" | "mentioned" | "";
  from: string; date: string; to: string[]; cc: string[];
}
/** One quotation name + branch of the customer (all are listed; only active ones are forwarded).
 *  saved: emails / note were set for it; waiting: OOC copies held for it. */
export interface QuotationEmail {
  id: string; quotation: string; branch: string; emails: string; note: string; in_master: boolean; updated_at: string | null;
  active: boolean; saved: boolean; waiting: number;
}
/** One pair of the customer's Quotation Master, to pick from. */
export interface MasterPair { quotation: string; branch: string; added: boolean; waiting: number }
export interface QuotationEmails { rows: QuotationEmail[]; master: MasterPair[]; waiting: number; active: number }

export async function listMailboxes(kind: CopyKind): Promise<OocMailbox[]> {
  const { data } = await apiClient.get<OocMailbox[]>("/ooc-copies/mailboxes", { params: { copy_kind: kind } });
  return data;
}

export async function addMailbox(body: {
  copy_kind: CopyKind; tenant_id: string; email: string; app_password: string; name: string; mode: OocMode;
  start_from: string | null; check_every_minutes: number; test_email: string;
}): Promise<OocMailbox> {
  const { data } = await apiClient.post<OocMailbox>("/ooc-copies/mailboxes", body);
  return data;
}

export async function updateMailbox(id: string, body: {
  name?: string; mode?: OocMode; start_from?: string | null; clear_start?: boolean; live_from?: string | null; clear_live_from?: boolean;
  check_every_minutes?: number; app_password?: string; test_email?: string; footer_on?: boolean; footer_text?: string;
  branch_how?: Record<string, SendHow>; send_from?: "own" | "cargora"; reply_to?: string;
}): Promise<OocMailbox> {
  const { data } = await apiClient.patch<OocMailbox>(`/ooc-copies/mailboxes/${id}`, body);
  return data;
}

export async function deleteMailbox(id: string): Promise<void> {
  await apiClient.delete(`/ooc-copies/mailboxes/${id}`);
}

export async function checkNow(id: string): Promise<Record<string, number>> {
  const { data } = await apiClient.post<{ counts: Record<string, number> }>(`/ooc-copies/mailboxes/${id}/check`);
  return data.counts;
}

/** statuses: only these; search: BE, job, party, quotation, branch or email; total = every match. */
export interface OocCopyList { counts: Record<string, number>; total: number; rows: OocCopy[] }

export async function listCopies(mailboxId: string, opts: { statuses?: string[]; search?: string; page: number; pageSize: number }): Promise<OocCopyList> {
  const { data } = await apiClient.get<OocCopyList>("/ooc-copies/copies", {
    params: { mailbox_id: mailboxId, status: opts.statuses?.join(",") || undefined, search: opts.search || undefined,
      limit: opts.pageSize, offset: (opts.page - 1) * opts.pageSize },
  });
  return data;
}

export async function sendCopy(id: string): Promise<OocCopy> {
  const { data } = await apiClient.post<OocCopy>(`/ooc-copies/copies/${id}/send`);
  return data;
}

/** Forward one OOC copy to the mailbox's test email only ("[TEST]"), never to the customer. */
export async function testCopy(id: string): Promise<OocCopy> {
  const { data } = await apiClient.post<OocCopy>(`/ooc-copies/copies/${id}/test`);
  return data;
}

/** A person chooses the conversation this copy replies to. Sends nothing. */
export async function pickChain(id: string, chain: string): Promise<OocCopy> {
  const { data } = await apiClient.post<OocCopy>(`/ooc-copies/copies/${id}/pick-chain`, { chain });
  return data;
}

export async function listQuotationEmails(tenantId: string, kind: CopyKind): Promise<QuotationEmails> {
  const { data } = await apiClient.get<QuotationEmails>("/ooc-copies/quotation-emails", { params: { tenant_id: tenantId, copy_kind: kind } });
  return data;
}

/** Set the emails, note and active flag of one quotation name + branch; no emails, no note = back to not set. */
export async function setQuotationEmail(body: { copy_kind: CopyKind; tenant_id: string; quotation: string; branch: string; emails: string; note: string; active?: boolean }): Promise<void> {
  await apiClient.put("/ooc-copies/quotation-emails", body);
}

/** "Read quotation now": the quotation read robot reads this copy's job from Live IMPEX at its next turn. */
export async function readQuotationNow(copyId: string): Promise<void> {
  await apiClient.post(`/ooc-copies/copies/${copyId}/read-quotation`);
}

/** "Check again": match the waiting copies (No ERP job / No quotation / No customer email) now. */
export async function rematchNow(mailboxId: string): Promise<Record<string, number>> {
  const { data } = await apiClient.post<{ counts: Record<string, number> }>(`/ooc-copies/mailboxes/${mailboxId}/rematch`);
  return data.counts;
}

/** "Test from date": the copies since the date that are ready now go to the TEST email only, 15 a press. */
export async function testSince(mailboxId: string, dateFrom: string): Promise<{ done: Record<string, number>; left: number }> {
  const { data } = await apiClient.post<{ done: Record<string, number>; left: number }>(
    `/ooc-copies/mailboxes/${mailboxId}/test-since`, { date_from: dateFrom });
  return data;
}

/** Sent log: every OOC copy mail sent or tried (live or test), newest first. */
export interface OocSendLogRow {
  id: string; kind: "live" | "test"; from_email: string; to_emails: string; would_go_to: string; subject: string;
  attachments: string; be_no: string; erp_job_no: string; quotation: string; quotation_branch: string;
  message_id: string; ok: boolean; error: string; ooc_copy_id: string; sent_at: string;
}
export interface OocSendLog {
  total: number; page: number; page_size: number;
  summary: { live: number; test: number; failed: number; all: number; ok: number; today: number; week: number }; rows: OocSendLogRow[];
}
type LogSource = string | { tenantId: string; kind: CopyKind };
type SendLogFilters = { kind?: string; result?: string; q?: string; dateFrom?: string; dateTo?: string };
const sendLogParams = (source: LogSource, f: SendLogFilters) => ({
  tenant_id: typeof source === "string" ? undefined : source.tenantId,
  copy_kind: typeof source === "string" ? undefined : source.kind, kind: f.kind || undefined, result: f.result || undefined,
  q: f.q || undefined, date_from: f.dateFrom || undefined, date_to: f.dateTo || undefined,
});
const sendLogUrl = (source: LogSource) =>
  typeof source === "string" ? `/ooc-copies/mailboxes/${source}/send-log` : "/ooc-copies/send-log";
/** The filtered Sent log as an Excel file. */
export async function exportSendLog(source: LogSource, f: SendLogFilters, fileName: string): Promise<void> {
  const { data } = await apiClient.get<Blob>(sendLogUrl(source), { responseType: "blob", params: { ...sendLogParams(source, f), export: true } });
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  a.click();
  URL.revokeObjectURL(url);
}
/** The Sent log of one mailbox (Super Admin), or of all one customer's mailboxes ({ tenantId }: Tenant Admin too). */
export async function getSendLog(source: LogSource, opts: SendLogFilters & { page: number; pageSize: number }): Promise<OocSendLog> {
  const { data } = await apiClient.get<OocSendLog>(sendLogUrl(source), {
    params: { ...sendLogParams(source, opts), page: opts.page, page_size: opts.pageSize },
  });
  return data;
}
