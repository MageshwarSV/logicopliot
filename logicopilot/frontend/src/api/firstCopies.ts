import { apiClient } from "./client";

/** Super Admin > Bond first copies: ICEGATE's "first copy of BoE" mails -> the ERP job -> the bonded warehouse ->
 *  the values of the job's Bond Documents pack (app/core/boe_first_copy.py). */
export type FirstCopyMode = "off" | "watch" | "on";

export interface FirstCopyMailbox {
  id: string; email: string; name: string; tenant_id: string; tenant: string; mode: string;
  first_copy_mode: FirstCopyMode; last_check_at: string | null; counts: Record<string, number>;
}
export interface FirstCopy {
  id: string; tenant_id: string; mailbox_id: string; subject: string; received_at: string | null;
  be_no: string; be_date: string; importer_name: string; read: Record<string, string>;
  job_id: string | null; job_reference: string; erp_job_no: string; warehouse_code: string;
  status: string; reason: string;
  /** Pack box -> the value put there (watch: the value that would be put there). */
  filled: Record<string, string>;
  /** Pack box -> what a person had typed, left as it is. */
  kept: Record<string, string>;
  mode: string; created_at: string | null; last_checked_at: string | null;
}
export interface FirstCopyTry {
  read: Record<string, string>; status: string; reason: string; job_reference: string; erp_job_no: string;
  warehouse_code: string; filled: Record<string, string>; kept: Record<string, string>;
}

export async function listFirstCopyMailboxes(): Promise<FirstCopyMailbox[]> {
  const { data } = await apiClient.get<FirstCopyMailbox[]>("/ooc-copies/first-copies/mailboxes");
  return data;
}

export async function listFirstCopies(mailboxId: string): Promise<FirstCopy[]> {
  const { data } = await apiClient.get<FirstCopy[]>("/ooc-copies/first-copies", { params: { mailbox_id: mailboxId, limit: 1000 } });
  return data;
}

export async function setFirstCopyMode(mailboxId: string, mode: FirstCopyMode): Promise<FirstCopyMailbox> {
  const { data } = await apiClient.put<FirstCopyMailbox>(`/ooc-copies/first-copies/mailboxes/${mailboxId}`, { mode });
  return data;
}

export async function recheckFirstCopy(id: string): Promise<FirstCopy> {
  const { data } = await apiClient.post<FirstCopy>(`/ooc-copies/first-copies/${id}/recheck`);
  return data;
}

/** Checks one first copy by its subject. Nothing is saved: the page never sends "apply". */
export async function tryFirstCopy(tenantId: string, subject: string, jobRef: string): Promise<FirstCopyTry> {
  const form = new FormData();
  form.append("tenant_id", tenantId);
  form.append("subject", subject);
  form.append("job_ref", jobRef);
  const { data } = await apiClient.post<FirstCopyTry>("/ooc-copies/first-copies/try", form);
  return data;
}
