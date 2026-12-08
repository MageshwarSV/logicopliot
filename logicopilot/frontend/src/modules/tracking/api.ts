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

export type TrackingGroup = "igm" | "inward" | "port" | "cfs" | "done" | "attention" | "stopped";
export interface TrackedBox { container_no: string; size_type: string; stage: string }
export interface ShipmentRow {
  id: string; erp_job_no: string; party_name: string; mbl_no: string; hbl_no: string; pod_code: string;
  vessel: string; source: string; eta: string | null; eta_source: string; stage: string; status: string;
  group: TrackingGroup; containers: TrackedBox[]; igm_no: string; igm_date: string | null; line_no: string;
  last_checked_at: string | null; next_check_at: string | null; created_at: string | null;
  be_no: string; be_date: string | null; needs_be: boolean;
  be_status: string; be_status_at: string | null; erp_status: string; igm_note: string;
}
export interface ShipmentList {
  total: number; all: number; counts: Record<TrackingGroup | "no_be", number>; rows: ShipmentRow[];
}
export interface TrackEvent {
  type: string; at: string | null; igm_no: string; line_no: string; cfs_code: string; cfs_name: string;
  terminal: string; site: string;
}
export interface ShipmentDetail extends Omit<ShipmentRow, "containers"> {
  containers: (TrackedBox & {
    active: boolean; terminal: string; last_checked_at: string | null; next_check_at: string | null;
    fail_count: number; events: TrackEvent[];
  })[];
  writebacks: { field: string; value: string; status: string }[];
  be_events: { kind: string; at: string | null; transaction: string; text: string; error_code: string }[];
}
export interface ShipmentIn {
  erp_job_no: string; mbl_no: string; hbl_no: string; containers: string[]; eta: string; pod_code: string;
  party_name: string;
}
export interface JobFields {
  tenant_id: string; job_fields: Record<string, string[]>; defaults: Record<string, string[]>; customised: boolean;
}

export const listShipments = (p: { group?: string; q?: string; page?: number; page_size?: number }) =>
  apiClient.get<ShipmentList>("/tracking/shipments", { params: p }).then((r) => r.data);
export const getShipment = (id: string) =>
  apiClient.get<ShipmentDetail>(`/tracking/shipments/${id}`).then((r) => r.data);
export const checkNow = (id: string) =>
  apiClient.post<ShipmentDetail>(`/tracking/shipments/${id}/check`).then((r) => r.data);
export const stopTracking = (id: string) =>
  apiClient.post<ShipmentDetail>(`/tracking/shipments/${id}/stop`).then((r) => r.data);
export const addShipment = (body: ShipmentIn) =>
  apiClient.post<{ id: string }>("/tracking/shipments", body).then((r) => r.data);
export const uploadList = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return apiClient.post<{ rows: number; added: number; skipped: number; errors: string[] }>(
    "/tracking/shipments/upload", form).then((r) => r.data);
};
export const getJobFields = () => apiClient.get<JobFields>("/tracking/settings/job-fields").then((r) => r.data);
export const setJobFields = (job_fields: Record<string, string[]> | null) =>
  apiClient.put<JobFields>("/tracking/settings/job-fields", { job_fields }).then((r) => r.data);

export interface WritebackSettings {
  tenant_id: string; targets: Record<string, string[]>; date_format: string;
  defaults: { targets: Record<string, string[]>; date_format: string }; customised: boolean;
}
export const getWriteback = () => apiClient.get<WritebackSettings>("/tracking/settings/writeback").then((r) => r.data);
export const setWriteback = (targets: Record<string, string[]> | null, date_format: string) =>
  apiClient.put<WritebackSettings>("/tracking/settings/writeback", { targets, date_format }).then((r) => r.data);

export interface SiteHealth {
  site: string; checks: number; found: number; not_yet: number; errors: number; avg_seconds: number;
  state: "ok" | "slow" | "down" | "idle"; last_ok_at: string | null; last_error: string; last_error_at: string | null;
}
export interface TrackingHealth {
  sites: SiteHealth[];
  worker: { last_check_at: string | null; active: number; overdue: number };
  customer?: {
    shipments: number; by_source: Record<string, number>; by_group: Record<string, number>;
    writebacks: Record<string, number>; without_container_no: number; without_erp_job_no: number;
  };
}
export const getHealth = (tenantId?: string) =>
  apiClient.get<TrackingHealth>("/tracking/health", { params: t(tenantId) }).then((r) => r.data);

/** BE status from the ERP (T12): the customer's switch (SaaS Admin) and its last read. */
export interface BeReader {
  tenant_id: string; on: boolean; branch: string; last_run?: string | null; last_try?: string | null;
  last_result?: { messages?: number; new_events?: number; status_changed?: number; seconds?: number; error?: string } | null;
}
export const getBeReader = (tenantId?: string) =>
  apiClient.get<BeReader>("/tracking/settings/be-reader", { params: t(tenantId) }).then((r) => r.data);
export const setBeReader = (tenantId: string, on: boolean, branch: string) =>
  apiClient.put<BeReader>("/tracking/settings/be-reader", { tenant_id: tenantId, on, branch }).then((r) => r.data);
