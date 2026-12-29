import { apiClient } from "./client";

/** Production Support - WhatsApp inbox (backend: api/v1/support_whatsapp.py). One login only. */
export type InboxStatus = "off" | "starting" | "waiting_qr" | "connected" | "reconnecting" | "disconnecting" | "logged_out";
export interface InboxLink {
  ready: boolean; why_not: string; status: InboxStatus; phone: string; name: string; qr: string; error: string;
  down_since: string | null; waiting: number; quiet_minutes: number;
}
export interface InboxGroup {
  jid: string; name: string; participants: number; present: boolean; watching: boolean;
  tenant_id: string | null; module: string; mode: "auto" | "ask";
}
export interface TeamMember { id: string; name: string }
export interface InboxReport {
  id: string; group: string; sender_id: string; sender: string; sent_at: string; text: string;
  result: "ticket" | "comment" | "draft" | "ignored" | "team" | "answer"; reason: string; photos: string[];
  item_id: string | null; item_key: string; item_title: string;
  draft_title: string; draft_details: string; draft_job: string; draft_comment_on: string;
}
/** Late ticket reminders to our own group (backend: app/core/support_reminders.py). */
export interface TeamReminders {
  jid: string; name: string; participants: number; hour: number; on: boolean;
  /** The first one was sent by hand; only then does it go by itself. */
  started: boolean;
  last: { at: number; by: string; status: "sending" | "sent" | "failed"; count: number; error: string } | null;
  people: { id: string; name: string; email: string; member: string }[];
  members: { id: string; phone: string }[];
  count: number; preview: string; untagged: string[];
}
const B = "/support/whatsapp";

let access: { key: string; answer: Promise<boolean> } | null = null;
/** May this login see the page? Asked once per login (the menu is drawn on every page). */
export function mayUseInbox(userId: string): Promise<boolean> {
  if (access?.key !== userId) {
    access = { key: userId, answer: apiClient.get<{ allowed: boolean }>(`${B}/access`).then((r) => r.data.allowed)
      .catch(() => { access = null; return false; }) };
  }
  return access.answer;
}
export const inboxLink = () => apiClient.get<InboxLink>(`${B}/status`).then((r) => r.data);
export const linkInbox = () => apiClient.post<InboxLink>(`${B}/connect`).then((r) => r.data);
export const unlinkInbox = () => apiClient.post<InboxLink>(`${B}/disconnect`).then((r) => r.data);
export const inboxGroups = () =>
  apiClient.get<{ groups: InboxGroup[]; team: TeamMember[] }>(`${B}/groups`).then((r) => r.data);
export const refreshInboxGroups = () => apiClient.post(`${B}/groups/refresh`);
export const saveInboxGroup = (g: Pick<InboxGroup, "jid" | "watching" | "tenant_id" | "module" | "mode">) =>
  apiClient.put<{ groups: InboxGroup[]; team: TeamMember[] }>(`${B}/groups`, g).then((r) => r.data);
export const setTeamMember = (id: string, name: string, on: boolean) =>
  apiClient.put<{ team: TeamMember[] }>(`${B}/team`, { id, name, on }).then((r) => r.data.team);
export const teamReminders = () => apiClient.get<TeamReminders>(`${B}/reminders`).then((r) => r.data);
export const saveTeamReminders = (body: { jid: string; hour: number; on: boolean; members: Record<string, string> }) =>
  apiClient.put<TeamReminders>(`${B}/reminders`, body).then((r) => r.data);
export const sendTeamReminder = () => apiClient.post<TeamReminders>(`${B}/reminders/send`).then((r) => r.data);
export const inboxReports = (result: string) =>
  apiClient.get<{ reports: InboxReport[]; drafts: number }>(`${B}/reports`, { params: { result } }).then((r) => r.data);
export const reportToTicket = (id: string) => apiClient.post<InboxReport>(`${B}/reports/${id}/ticket`).then((r) => r.data);
export const setReportAside = (id: string) => apiClient.post<InboxReport>(`${B}/reports/${id}/ignore`).then((r) => r.data);
export const inboxPhotoUrl = (messageId: string) => `${apiClient.defaults.baseURL ?? ""}${B}/photos/${messageId}`;
