import { apiClient } from "./client";

/** Product Master - the global lists Cargora keeps (Super Admin): Duty Types and Notifications.
 *  See backend app/api/v1/product_master.py. */

export type DutyPart = "notification" | "serial" | "flag" | "type";
export const DUTY_PARTS: { key: DutyPart; label: string }[] = [
  { key: "notification", label: "Notification" },
  { key: "serial", label: "Serial no." },
  { key: "flag", label: "Flag" },
  { key: "type", label: "Type" },
];

export interface DutyType {
  code: string;
  name: string;
  description: string;
  parts: DutyPart[];
  sort_order: number;
  is_active: boolean;
  /** How many notifications in the list are used for it. */
  notifications: number;
}

export type NotificationStatus = "in_force" | "not_yet" | "ended";

export interface DutyNotification {
  id: string;
  number: string;
  issued_by: string;
  title: string;
  duty_types: string[];
  valid_from: string | null;
  valid_until: string | null;
  replaced_by_id: string | null;
  replaced_by: string;
  is_active: boolean;
  note: string;
  status: NotificationStatus;
  updated_at: string | null;
}

export interface NotificationInput {
  number: string;
  issued_by: string;
  title: string;
  duty_types: string[];
  valid_from: string | null;
  valid_until: string | null;
  note: string;
  is_active: boolean;
}

export interface NotificationChange {
  action: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  by_name: string;
  note: string;
  at: string;
}

/** A notification number live Fixed value skills set on jobs today. */
export interface InUseNumber {
  number: string;
  examples: string[];
  columns: string[];
  skills: number;
  companies: number;
  listed: boolean;
}

export interface UploadResult {
  add: number;
  change: number;
  same: number;
  skipped: { row: number; reason: string }[];
  skipped_count: number;
  examples_add: string[];
  examples_change: string[];
  applied: boolean;
}

const BASE = "/product-master";

export async function listDutyTypes() {
  return (await apiClient.get<DutyType[]>(`${BASE}/duty-types`)).data;
}
export async function addDutyType(body: Omit<DutyType, "notifications">) {
  return (await apiClient.post<DutyType>(`${BASE}/duty-types`, body)).data;
}
export async function editDutyType(code: string, body: Omit<DutyType, "notifications" | "code">) {
  return (await apiClient.put<DutyType>(`${BASE}/duty-types/${encodeURIComponent(code)}`, body)).data;
}

export async function listNotifications() {
  return (await apiClient.get<DutyNotification[]>(`${BASE}/notifications`)).data;
}
export async function addNotification(body: NotificationInput) {
  return (await apiClient.post<DutyNotification>(`${BASE}/notifications`, body)).data;
}
export async function editNotification(id: string, body: NotificationInput) {
  return (await apiClient.put<DutyNotification>(`${BASE}/notifications/${id}`, body)).data;
}
export async function endNotification(id: string, body: { valid_until: string; replaced_by_id: string | null; note: string }) {
  return (await apiClient.post<DutyNotification>(`${BASE}/notifications/${id}/end`, body)).data;
}
export async function notificationHistory(id: string) {
  return (await apiClient.get<NotificationChange[]>(`${BASE}/notifications/${id}/history`)).data;
}
export async function notificationsInUse() {
  return (await apiClient.get<InUseNumber[]>(`${BASE}/notifications/in-use`)).data;
}
export async function uploadNotifications(file: File, apply: boolean) {
  const f = new FormData();
  f.append("file", file);
  return (await apiClient.post<UploadResult>(`${BASE}/notifications/upload`, f, { params: { apply } })).data;
}
