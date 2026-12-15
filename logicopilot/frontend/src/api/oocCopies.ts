import { apiClient } from "./client";

/** Super Admin > OOC Copy Automation: OOC's own mailboxes (not Mail intake) -> ICEGATE's final OOC copy ->
 *  matched ERP job -> the customer emails set for the job's ERP quotation name + branch (app/core/ooc_copies.py). */
export type OocMode = "watch" | "on" | "paused";

export interface OocMailbox {
  id: string; tenant_id: string; tenant: string; email: string; name: string; provider: string; mode: OocMode;
  start_from: string | null; check_every_minutes: number; last_check_at: string | null; last_error: string;
  changed_by: string; updated_at: string | null; counts: Record<string, number>;
}
export interface OocCopy {
  id: string; received_at: string | null; checked_at: string | null; subject: string; be_no: string; be_date: string;
  port_code: string; mode: string; mawb: string; hawb: string; erp_job_no: string; party_name: string;
  quotation: string; quotation_branch: string; quotation_from: string; emails: string; status: string;
  reason: string; sent_at: string | null;
}
export interface QuotationEmail {
  quotation: string; branch: string; in_master: boolean; id: string | null; emails: string; note: string; waiting: number;
}

export async function listMailboxes(): Promise<OocMailbox[]> {
  const { data } = await apiClient.get<OocMailbox[]>("/ooc-copies/mailboxes");
  return data;
}

export async function addMailbox(body: {
  tenant_id: string; email: string; app_password: string; name: string; mode: OocMode;
  start_from: string | null; check_every_minutes: number;
}): Promise<OocMailbox> {
  const { data } = await apiClient.post<OocMailbox>("/ooc-copies/mailboxes", body);
  return data;
}

export async function updateMailbox(id: string, body: {
  name?: string; mode?: OocMode; start_from?: string | null; clear_start?: boolean;
  check_every_minutes?: number; app_password?: string;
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

export async function listCopies(mailboxId: string, status?: string): Promise<{ counts: Record<string, number>; rows: OocCopy[] }> {
  const { data } = await apiClient.get<{ counts: Record<string, number>; rows: OocCopy[] }>("/ooc-copies/copies", {
    params: { mailbox_id: mailboxId, ...(status ? { status } : {}) },
  });
  return data;
}

export async function sendCopy(id: string): Promise<OocCopy> {
  const { data } = await apiClient.post<OocCopy>(`/ooc-copies/copies/${id}/send`);
  return data;
}

export async function listQuotationEmails(tenantId: string): Promise<QuotationEmail[]> {
  const { data } = await apiClient.get<{ rows: QuotationEmail[] }>("/ooc-copies/quotation-emails", { params: { tenant_id: tenantId } });
  return data.rows;
}

/** Set the emails of one quotation name + branch; empty emails removes the setting. */
export async function setQuotationEmail(body: { tenant_id: string; quotation: string; branch: string; emails: string; note: string }): Promise<void> {
  await apiClient.put("/ooc-copies/quotation-emails", body);
}
