import { apiClient } from "./client";

/** The company mailbox the checklist-for-approval mail is sent from, the CC lists and the one common mail. */
export interface MailSettings {
  enabled: boolean; from_email: string; from_name: string; smtp_host: string; smtp_port: number;
  imap_host: string; imap_port: number; username: string; has_password: boolean;
  cc_default: string[]; cc_by_branch: Record<string, string[]>; subject_template: string; body_template: string;
  last_test_at: string | null; last_test_result: string; placeholders: string[];
}
export interface ApprovalContact { id: string; client: string; branch: string; stream: string; to: string[]; cc: string[]; source: string; updated_at: string | null }
export interface ChecklistSend { id: string; erp_job_no: string; client: string; to: string[]; cc: string[]; status: string; error: string; sent_at: string | null; sent_by: string; reply_status: string }
export interface Preview { facts: Record<string, string | null>; to: string[]; cc: string[]; needs_contact: boolean; subject: string; body: string; ready: boolean }
export interface TimingSummary { jobs: number; in_erp: number; sent: number; median_to_erp_min: number | null; median_to_sent_min: number | null; within_target: number; within_target_pct: number }
export interface TimingJob { id: string; reference: string; erp_job_no: string; client: string; owner: string; came_in: string | null; to_erp_min: number | null; to_sent_min: number | null }
export interface TimingReport { from: string; to: string; target_min: number; overall: TimingSummary; by_operator: (TimingSummary & { owner: string })[]; jobs: TimingJob[] }

const B = "/checklist-approval";
export const getMailSettings = () => apiClient.get<MailSettings>(`${B}/settings`).then((r) => r.data);
export const saveMailSettings = (s: Partial<MailSettings> & { password?: string }) => apiClient.put<MailSettings>(`${B}/settings`, s).then((r) => r.data);
export const testMail = (to: string) => apiClient.post<{ ok: boolean; result: string }>(`${B}/settings/test`, { to }).then((r) => r.data);
export const getContacts = () => apiClient.get<{ contacts: ApprovalContact[] }>(`${B}/contacts`).then((r) => r.data.contacts);
export const saveContact = (c: { id?: string; client: string; branch: string; stream: string; to: string; cc: string }) =>
  apiClient.post<ApprovalContact>(`${B}/contacts`, c).then((r) => r.data);
export const deleteContact = (id: string) => apiClient.delete(`${B}/contacts/${id}`).then((r) => r.data);
export const uploadContacts = (file: File) => {
  const f = new FormData();
  f.append("file", file);
  return apiClient.post<{ saved: number; problems: string[] }>(`${B}/contacts/upload`, f).then((r) => r.data);
};
export const getPreview = (erpJobNo: string) => apiClient.get<Preview>(`${B}/preview`, { params: { erp_job_no: erpJobNo } }).then((r) => r.data);
export const sendChecklist = (erpJobNo: string, file: File, to: string, cc: string, remember: boolean) => {
  const f = new FormData();
  f.append("erp_job_no", erpJobNo);
  f.append("file", file);
  if (to) f.append("to", to);
  if (cc) f.append("cc", cc);
  f.append("remember", String(remember));
  return apiClient.post<{ id: string; to: string[]; cc: string[]; subject: string }>(`${B}/send`, f).then((r) => r.data);
};
export const getSends = () => apiClient.get<{ sends: ChecklistSend[] }>(`${B}/sends`).then((r) => r.data.sends);
export const getTimingReport = (from: string, to: string) =>
  apiClient.get<TimingReport>(`${B}/report`, { params: { date_from: from || undefined, date_to: to || undefined } }).then((r) => r.data);
