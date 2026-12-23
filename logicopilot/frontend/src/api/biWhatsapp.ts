import { apiClient } from "./client";

/** WhatsApp BI Snapshots (backend: api/v1/bi_whatsapp.py, core/bi_whatsapp.py). */
export interface WaSettings {
  tenant_id: string; tenant_name: string; allowed: boolean; daily_cap: number;
  ready: boolean; not_ready_reason: string;
  status: "off" | "starting" | "waiting_qr" | "connected" | "reconnecting" | "disconnecting" | "logged_out";
  phone: string; display_name: string; linked_at: string | null; last_connected_at: string | null; last_error: string;
  live_state: string; qr: string | null; test_mode: boolean; sent_today: number; waiting: number;
  max_groups: number; max_schedules: number; templates: string[] | null;
  max_people: number; people: number; cloud_ready: boolean; cloud_live: boolean; approved: string[];
}
export interface WaGroup { id: string; name: string; participants: number; ticked: boolean; present: boolean; last_synced_at: string | null }
export interface WaSend {
  id: string; group: string; kind: string; status: "queued" | "sent" | "delivered" | "read" | "failed"; error: string;
  caption: string; requested_by: string; created_at: string; sent_at: string | null; delivered_at: string | null;
  render_id: string; attempts: number;
  to: string; to_kind: "person" | "group"; to_detail: string; snapshot: string; status_at: string | null; read_at: string | null;
}

const t = (tenantId?: string) => (tenantId ? { tenant_id: tenantId } : {});

export const getSettings = (tenantId?: string) =>
  apiClient.get<WaSettings>("/bi/whatsapp/settings", { params: t(tenantId) }).then((r) => r.data);
export const setAllowed = (tenantId: string, allowed: boolean, dailyCap?: number) =>
  apiClient.put<WaSettings>("/bi/whatsapp/settings/allowed", { tenant_id: tenantId, allowed, daily_cap: dailyCap }).then((r) => r.data);
export const connect = (tenantId?: string) =>
  apiClient.post<WaSettings>("/bi/whatsapp/connect", t(tenantId)).then((r) => r.data);
export const disconnect = (tenantId?: string) =>
  apiClient.post<WaSettings>("/bi/whatsapp/disconnect", t(tenantId)).then((r) => r.data);
export const refreshGroups = (tenantId?: string) =>
  apiClient.post("/bi/whatsapp/groups/refresh", t(tenantId)).then((r) => r.data);
export const listGroups = (tenantId?: string, q = "") =>
  apiClient.get<WaGroup[]>("/bi/whatsapp/groups", { params: { ...t(tenantId), q } }).then((r) => r.data);
export const tickGroup = (id: string, ticked: boolean) =>
  apiClient.put<WaGroup>(`/bi/whatsapp/groups/${id}`, { ticked }).then((r) => r.data);
export const sendTest = (tenantId?: string) =>
  apiClient.post<{ queued: number }>("/bi/whatsapp/send-test", t(tenantId)).then((r) => r.data);
export const history = (tenantId?: string) =>
  apiClient.get<WaSend[]>("/bi/whatsapp/history", { params: t(tenantId) }).then((r) => r.data);

// ---------------------------------------------------------------- Batch 2: snapshots + schedules
export interface WaTemplate { key: string; name: string; description: string; allowed: boolean }
export type Frequency = "daily" | "weekly" | "monthly";
export interface WaSchedule {
  id: string; template: string; template_name: string; title: string; frequency: Frequency; send_time: string;
  weekday: number | null; monthday: number | null; timezone: string; active: boolean;
  destination_ids: string[]; groups: string[]; last_run_at: string | null; last_result: string; this_cycle_at: string;
}
export interface ScheduleInput {
  template: string; title: string; frequency: Frequency; send_time: string;
  weekday: number | null; monthday: number | null; destination_ids: string[]; active: boolean;
}
export interface Limits { daily_cap?: number; max_groups?: number; max_schedules?: number; max_people?: number; templates?: string[] }

export const listTemplates = (tenantId?: string) =>
  apiClient.get<WaTemplate[]>("/bi/whatsapp/templates", { params: t(tenantId) }).then((r) => r.data);
export const listSchedules = (tenantId?: string) =>
  apiClient.get<WaSchedule[]>("/bi/whatsapp/schedules", { params: t(tenantId) }).then((r) => r.data);
export const createSchedule = (body: ScheduleInput, tenantId?: string) =>
  apiClient.post<WaSchedule>("/bi/whatsapp/schedules", { ...body, ...t(tenantId) }).then((r) => r.data);
export const updateSchedule = (id: string, body: ScheduleInput) =>
  apiClient.put<WaSchedule>(`/bi/whatsapp/schedules/${id}`, body).then((r) => r.data);
export const deleteSchedule = (id: string) => apiClient.delete(`/bi/whatsapp/schedules/${id}`).then((r) => r.data);
export const previewSchedule = (id: string) =>
  apiClient.post<{ render_id: string | null; label: string; headline?: string; message?: string }>(`/bi/whatsapp/schedules/${id}/preview`).then((r) => r.data);
export const sendScheduleNow = (id: string) => apiClient.post(`/bi/whatsapp/schedules/${id}/send-now`).then((r) => r.data);
export const renderUrl = (renderId: string) =>
  apiClient.get(`/bi/whatsapp/renders/${renderId}`, { responseType: "blob" }).then((r) => URL.createObjectURL(r.data as Blob));
export const setLimits = (tenantId: string, allowed: boolean, limits: Limits) =>
  apiClient.put<WaSettings>("/bi/whatsapp/settings/allowed", { tenant_id: tenantId, allowed, ...limits }).then((r) => r.data);

// ---------------------------------------------------------------- Cargora BI Snapshots (2026-12-23)
export interface Person {
  id: string; name: string; role: string; phone: string; phone_masked: string; active: boolean;
  agreed_at: string | null; agreed_by: string;
  last: { status: string; at: string | null; error: string } | null;
}
export interface PersonInput { name: string; role: string; phone: string; agreed: boolean; active: boolean }

export const listPeople = (tenantId?: string) =>
  apiClient.get<Person[]>("/bi/whatsapp/people", { params: t(tenantId) }).then((r) => r.data);
export const addPerson = (body: PersonInput, tenantId?: string) =>
  apiClient.post<Person>("/bi/whatsapp/people", { ...body, ...t(tenantId) }).then((r) => r.data);
export const editPerson = (id: string, body: PersonInput) =>
  apiClient.put<Person>(`/bi/whatsapp/people/${id}`, body).then((r) => r.data);
export const removePerson = (id: string) => apiClient.delete(`/bi/whatsapp/people/${id}`).then((r) => r.data);
export const sendTestToPerson = (id: string, template?: string) =>
  apiClient.post<{ ok: boolean; label: string }>(`/bi/whatsapp/people/${id}/send-test`, { template }).then((r) => r.data);

export type LibraryStatus = "requested" | "draft" | "testing" | "approved" | "off";
export interface LibraryItem {
  id: string; template_key: string | null; built: boolean; name: string; description: string; request: string;
  requested_tenant_id: string | null; requested_tenant_name: string; status: LibraryStatus;
  tenant_ids: string[]; tenants: string[]; notes: string; created_by: string; approved_by: string;
  approved_at: string | null; created_at: string; updated_at: string;
}
export interface Library {
  items: LibraryItem[]; free_templates: { key: string; name: string }[]; statuses: LibraryStatus[];
  customers: { id: string; name: string }[];
}
export interface LibraryInput {
  name: string; description: string; request: string; requested_tenant_id: string | null;
  template_key: string | null; status: LibraryStatus; tenant_ids: string[]; notes: string;
}
export const getLibrary = () => apiClient.get<Library>("/bi/whatsapp/library").then((r) => r.data);
export const addLibraryItem = (body: LibraryInput) => apiClient.post<Library>("/bi/whatsapp/library", body).then((r) => r.data);
export const editLibraryItem = (id: string, body: LibraryInput) =>
  apiClient.put<Library>(`/bi/whatsapp/library/${id}`, body).then((r) => r.data);
export const testLibraryItem = (id: string, tenantId: string, phone?: string) =>
  apiClient.post<{ render_id: string | null; label: string; headline?: string; message?: string; sent_to?: string | null }>(
    `/bi/whatsapp/library/${id}/test`, { tenant_id: tenantId, phone: phone || undefined }).then((r) => r.data);

/** One approved snapshot, outside any schedule: build it now (nothing sent), or send it now to chosen
 *  people - plus a new number, which is saved to People first. */
export interface SendNowResult { label: string; sent: string[]; failed: { name: string; error: string }[] }
export const previewTemplate = (key: string, tenantId?: string) =>
  apiClient.post<{ render_id: string | null; label: string; headline?: string; message?: string }>(
    `/bi/whatsapp/templates/${key}/preview`, t(tenantId)).then((r) => r.data);
export const sendTemplateNow = (key: string, personIds: string[], newPerson?: PersonInput | null, tenantId?: string) =>
  apiClient.post<SendNowResult>(`/bi/whatsapp/templates/${key}/send-now`,
    { ...t(tenantId), person_ids: personIds, new_person: newPerson ?? undefined }).then((r) => r.data);
