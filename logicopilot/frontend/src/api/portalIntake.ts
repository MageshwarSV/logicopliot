import { apiClient } from "./client";

/** Mail intake > Portals: a customer that puts its pre-alerts on its own web portal. The password goes in and never
 *  comes back out. Backend: app/api/v1/portal_intake.py. */
export type PortalMode = "watch" | "on" | "paused";
export type PortalStatus = "login_needed" | "logging_in" | "live";
export type ShipmentDecision = "sent" | "watch" | "queued" | "no_files" | "by_hand" | "old" | "error";

export interface Portal {
  id: string;
  tenant_id: string;
  tenant_name: string | null;
  name: string;
  kind: string;
  url: string;
  username: string;
  custom_house: string;
  /** S = Sea Import, A = Air Import */
  transport: "S" | "A";
  destination_mailbox_id: string;
  destination_email: string | null;
  mode: PortalMode;
  check_every_minutes: number;
  start_from: string;
  status: PortalStatus;
  status_note: string;
  live_since: string | null;
  /** A login under way: start (opening), captcha (type the picture's code), code (type the mailed code). */
  login_step: "" | "start" | "captcha" | "code";
  captcha_png: string | null;
  /** A typed code is on its way to the portal. */
  answer_waiting: boolean;
  last_check_at: string | null;
  last_error: string | null;
}

export interface PortalShipment {
  id: string;
  request_no: string;
  applied_at: string | null;
  house_bill: string;
  supplier: string;
  subject: string;
  files: string[];
  decision: ShipmentDecision;
  note: string;
  sent_at: string | null;
  updated_at: string;
}

export interface PortalForm {
  name: string;
  url: string;
  username: string;
  password?: string;
  custom_house: string;
  transport: "S" | "A";
  destination_mailbox_id: string;
  check_every_minutes: number;
  start_from: string;
}

const BASE = "/portal-intake";

export const listPortals = async (tenantId?: string) =>
  (await apiClient.get<Portal[]>(BASE, { params: tenantId ? { tenant_id: tenantId } : {} })).data;
export const addPortal = async (body: PortalForm & { tenant_id: string }) => (await apiClient.post<Portal>(BASE, body)).data;
export const changePortal = async (id: string, body: Partial<PortalForm> & { mode?: PortalMode }) =>
  (await apiClient.patch<Portal>(`${BASE}/${id}`, body)).data;
export const removePortal = async (id: string) => { await apiClient.delete(`${BASE}/${id}`); };
export const startLogin = async (id: string) => (await apiClient.post<Portal>(`${BASE}/${id}/login`)).data;
export const answerLogin = async (id: string, text: string) => (await apiClient.post<Portal>(`${BASE}/${id}/answer`, { text })).data;
export const cancelLogin = async (id: string) => (await apiClient.post<Portal>(`${BASE}/${id}/cancel-login`)).data;
export const listShipments = async (id: string) => (await apiClient.get<PortalShipment[]>(`${BASE}/${id}/shipments`)).data;
export const sendShipment = async (id: string, shipmentId: string) =>
  (await apiClient.post<PortalShipment>(`${BASE}/${id}/shipments/${shipmentId}/send`)).data;
