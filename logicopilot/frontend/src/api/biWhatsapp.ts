import { apiClient } from "./client";

/** WhatsApp BI Snapshots (backend: api/v1/bi_whatsapp.py, core/bi_whatsapp.py). */
export interface WaSettings {
  tenant_id: string; tenant_name: string; allowed: boolean; daily_cap: number;
  ready: boolean; not_ready_reason: string;
  status: "off" | "starting" | "waiting_qr" | "connected" | "reconnecting" | "disconnecting" | "logged_out";
  phone: string; display_name: string; linked_at: string | null; last_connected_at: string | null; last_error: string;
  live_state: string; qr: string | null; test_mode: boolean; sent_today: number; waiting: number;
}
export interface WaGroup { id: string; name: string; participants: number; ticked: boolean; present: boolean; last_synced_at: string | null }
export interface WaSend {
  id: string; group: string; kind: string; status: "queued" | "sent" | "delivered" | "failed"; error: string;
  caption: string; requested_by: string; created_at: string; sent_at: string | null; delivered_at: string | null;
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
