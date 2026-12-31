import { apiClient } from "./client";
import type { MailProvider } from "../types/auth";
import type { TableRunConfig } from "./mailTableRuns";

export interface ConnectedMailbox {
  id: string;
  provider: MailProvider;
  email: string;
  tenant_id: string | null;
  tenant_name: string | null;
  group_id: string | null;
  group_name: string | null;
  paused: boolean;
  /** Subjects of mails that are not pre-alerts (Ex-Bond) - never made into jobs. */
  exbond_subjects: string[];
  /** Attachment-name words that make a mail Ex-Bond when the subject decided nothing (FATP, MLB). */
  exbond_attachment_words: string[];
  /** Subjects that make a mail a pre-alert whatever is attached (checked before the words above). */
  prealert_subjects: string[];
  /** Senders whose mails to this mailbox never make a job: an address or a whole "@domain". */
  exception_senders: string[];
  /** Mail table → ERP setup for those mails; null = only set them aside. */
  table_run_config: TableRunConfig | null;
}

/** A mail set aside as Ex-Bond (no job made). */
export interface ExbondMail {
  sender: string | null;
  subject: string | null;
  note: string | null;
  seen_at: string | null;
}

/** Every mailbox connected anywhere on the platform - independent of any operator user. A
 *  freshly-connected mailbox has tenant_id/group_id both null ("Unassigned") until a Super
 *  Admin picks them here. */
export async function listMailboxes(): Promise<ConnectedMailbox[]> {
  const { data } = await apiClient.get<ConnectedMailbox[]>("/email-puller/mailboxes");
  return data;
}

/** Verified live via IMAP before being saved (same check as the old per-user mailbox
 *  connect) - rejects with a 400 (message in err.response.data.detail) if the credentials
 *  don't actually work. provider omitted lets it auto-detect Gmail vs. Zoho from the app
 *  password alone. Lands as Unassigned (tenant_id/group_id both null). */
export async function connectMailbox(payload: {
  email: string;
  app_password: string;
  provider?: MailProvider;
}): Promise<ConnectedMailbox> {
  const { data } = await apiClient.post<ConnectedMailbox>("/email-puller/mailboxes", payload);
  return data;
}

/** Partial update - pass only the fields changing. Setting tenant_id clears group_id
 *  automatically if the tenant actually changed (a template belongs to one tenant). */
export async function updateMailbox(
  mailboxId: string,
  payload: {
    tenant_id?: string | null; group_id?: string | null; paused?: boolean;
    exbond_subjects?: string[]; table_run_config?: TableRunConfig | null;
    exbond_attachment_words?: string[]; prealert_subjects?: string[];
    exception_senders?: string[];
  },
): Promise<ConnectedMailbox> {
  const { data } = await apiClient.patch<ConnectedMailbox>(`/email-puller/mailboxes/${mailboxId}`, payload);
  return data;
}

export async function disconnectMailbox(mailboxId: string): Promise<void> {
  await apiClient.delete(`/email-puller/mailboxes/${mailboxId}`);
}

/** The last 20 mails this mailbox set aside as Ex-Bond. */
export async function listExbondMails(mailboxId: string): Promise<ExbondMail[]> {
  const { data } = await apiClient.get<ExbondMail[]>(`/email-puller/mailboxes/${mailboxId}/exbond-mails`);
  return data;
}
