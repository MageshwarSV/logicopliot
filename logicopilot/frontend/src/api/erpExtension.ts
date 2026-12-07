import { apiClient } from "./client";

/** Cargora ERP extension admin (backend: api/v1/erp_extension.py). */
export interface ExtOverview {
  tenant_id: string; tenant_name: string; enabled: boolean;
  devices: { id: string; user: string; label: string; version: string; last_seen_at: string | null; revoked: boolean }[];
  saves_today: number; saves_total: number; cargora_jobs_today: number;
}
const t = (tenantId?: string) => (tenantId ? { tenant_id: tenantId } : {});
export const getOverview = (tenantId?: string) =>
  apiClient.get<ExtOverview>("/ext-admin/overview", { params: t(tenantId) }).then((r) => r.data);
export const setEnabled = (tenantId: string, enabled: boolean) =>
  apiClient.put<ExtOverview>("/ext-admin/enabled", { tenant_id: tenantId, enabled }).then((r) => r.data);
export const revokeDevice = (id: string) => apiClient.post(`/ext-admin/devices/${id}/revoke`).then((r) => r.data);
