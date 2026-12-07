import { apiClient } from "../../api/client";

/** Container Tracking module API (logicopilot/tracking, mounted at /api/v1/tracking). */
export interface TrackingStatus {
  tenant_id: string; tenant_name: string; ready: boolean; not_ready_reason: string; enabled: boolean;
}
const t = (tenantId?: string) => (tenantId ? { tenant_id: tenantId } : {});
export const getStatus = (tenantId?: string) =>
  apiClient.get<TrackingStatus>("/tracking/status", { params: t(tenantId) }).then((r) => r.data);
export const setEnabled = (tenantId: string, enabled: boolean) =>
  apiClient.put<TrackingStatus>("/tracking/settings/enabled", { tenant_id: tenantId, enabled }).then((r) => r.data);
