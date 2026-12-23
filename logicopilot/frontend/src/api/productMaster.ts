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

// ---------------------------------------------------------------- phase 3: loading products in

export type ImportStatus = "mapping" | "reading" | "ready" | "applying" | "done" | "failed";
export type ImportOutcome = "add" | "update" | "same" | "conflict" | "skip" | "repeat" | "switch_off";
export type DutyOutcome = "duty_add" | "duty_same" | "duty_update" | "duty_conflict" | "duty_skip" | "duty_to_check";

export interface ImportSample {
  row?: number;
  part_code: string;
  description: string;
  cth: string;
  current?: string;
  reason?: string;
  changed?: string[];
  /** Duty value samples. */
  duty?: string;
  new?: string;
}

export interface ProductImport {
  id: string;
  kind: "dump" | "upload";
  group_id: string | null;
  file_name: string;
  status: ImportStatus;
  counts: Partial<Record<ImportOutcome | DutyOutcome | "rows" | "reorder", number>>;
  error: string;
  by_name: string;
  applied_by_name: string;
  created_at: string;
  updated_at: string;
  options: { importer?: string; on_conflict?: "keep" | "replace"; mapping_saved?: boolean; duty_verified?: boolean };
  /** Only on the single-import calls. */
  headers?: string[];
  mapping?: Record<string, string>;
  samples?: Partial<Record<ImportOutcome | DutyOutcome, ImportSample[]>> & { head?: string[][] };
  fields?: ImportField[];
}

export interface ImportField {
  key: string;
  label: string;
  group: "product" | "duty";
  duty_type?: string;
  part?: string;
}

export interface DumpInfo {
  group_id: string;
  name: string;
  mode: string;
  file_name: string;
  copied_at: string | null;
  changed_since_copy: boolean;
  last_counts: ProductImport["counts"] | null;
}

export interface ImportsOverview {
  counts: { active: number; inactive: number; importer_specific: number };
  groups: { id: string; name: string; mode: string }[];
  dumps: DumpInfo[];
  imports: ProductImport[];
}

export async function importsOverview(tenantId: string) {
  return (await apiClient.get<ImportsOverview>(`${BASE}/imports/overview`, { params: { tenant_id: tenantId } })).data;
}
export async function copyDump(tenantId: string, groupId: string) {
  return (await apiClient.post<ProductImport>(`${BASE}/imports/dump`, { tenant_id: tenantId, group_id: groupId })).data;
}
export async function uploadProducts(tenantId: string, file: File) {
  const f = new FormData();
  f.append("tenant_id", tenantId);
  f.append("file", file);
  return (await apiClient.post<ProductImport>(`${BASE}/imports/upload`, f)).data;
}
export async function getImport(id: string) {
  return (await apiClient.get<ProductImport>(`${BASE}/imports/${id}`)).data;
}
export type PreviewBody = { mapping: Record<string, string>; importer: string; on_conflict: "keep" | "replace"; duty_verified?: boolean };
export async function previewImport(id: string, body: PreviewBody) {
  return (await apiClient.post<ProductImport>(`${BASE}/imports/${id}/preview`, body)).data;
}
export async function applyImport(id: string) {
  return (await apiClient.post<ProductImport>(`${BASE}/imports/${id}/apply`)).data;
}

// ---------------------------------------------------------------- phase 4: the company's products (Tenant Admin)

export type NotnCheck = "ok" | "not_listed" | "ended" | "not_yet" | "other_duty";
export type ProductShow = "" | "company" | "importer" | "with_duties" | "no_duties" | "not_in_tariff" | "notification_problem" | "inactive";

export interface ProductDuty {
  id: string;
  duty_type: string;
  notification: string;
  notification_key: string;
  serial: string;
  flag: string;
  treatment_type: string;
  importer_key: string;
  origin_country: string;
  group_id: string | null;
  valid_from: string | null;
  valid_until: string | null;
  status: "active" | "inactive";
  verified: boolean;
  notification_check: NotnCheck;
  in_force: boolean;
  shipment_type: string;
  source: string;
  updated_by_name: string;
  updated_at: string;
}

export interface ProductChange {
  entity: string;
  action: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  by_name: string;
  note: string;
  at: string;
}

export interface ProductRow {
  id: string;
  part_code: string;
  description: string;
  cth: string;
  cth_in_tariff: boolean | null;
  /** The Customs Tariff's own text for the CTH ("" when not in the tariff). */
  tariff_description: string;
  /** No part code: the part number at the start of the description (shown only, not used to match). */
  part_from_description: string;
  general_description: string;
  end_use: string;
  importer: string;
  extra: Record<string, unknown>;
  status: "active" | "inactive";
  verified: boolean;
  source: string;
  source_ref: string;
  sources: string[];
  duties: ProductDuty[];
  updated_by_name: string;
  updated_at: string;
  history?: ProductChange[];
  /** Only on the single product: how a job line finds it, in words. */
  finding?: { tone: "ok" | "warn" | "info"; text: string }[];
}

export interface ProductInput {
  part_code: string;
  description: string;
  cth: string;
  general_description: string;
  end_use: string;
  importer: string;
  status: "active" | "inactive";
  verified: boolean;
}

export interface DutyInput {
  duty_type: string;
  notification: string;
  serial: string;
  flag: string;
  treatment_type: string;
  importer: string;
  origin_country: string;
  group_id: string | null;
  valid_from: string | null;
  valid_until: string | null;
  status: "active" | "inactive";
  verified: boolean;
}

export interface MyOverview {
  counts: Record<string, number>;
  duty_types: { code: string; name: string; parts: DutyPart[] }[];
  notifications: { number: string; issued_by: string; duty_types: string[]; status: NotificationStatus }[];
  shipment_types: { id: string; name: string; mode?: "off" | "shadow" | "on" }[];
  tariff_loaded: boolean;
}

export interface NotificationUse { number: string; duty_types: Record<string, number>; total: number; check: NotnCheck }
export interface ReplaceResult {
  count: number;
  products: number;
  skipped: number;
  sample: { part_code: string; description: string; duty_type: string; serial: string }[];
  to_check: NotnCheck;
  applied: boolean;
}

const MY = `${BASE}/my`;
async function saveBlob(path: string, fallback: string) {
  const r = await apiClient.get<Blob>(path, { responseType: "blob" });
  const name = /filename="([^"]+)"/.exec(String(r.headers["content-disposition"] ?? ""))?.[1] ?? fallback;
  const url = URL.createObjectURL(r.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
/** The empty Excel template (every duty notification column, examples, how to fill). */
export const downloadTemplate = () => saveBlob(`${MY}/template`, "Cargora_Product_Master_Template.xlsx");
/** The company's active products in the template layout - change and upload again. */
export const downloadMyProducts = () => saveBlob(`${MY}/download`, "Product_Master.xlsx");
export async function myUploads() {
  return (await apiClient.get<ProductImport[]>(`${MY}/imports`)).data;
}
export async function myUploadProducts(file: File) {
  const f = new FormData();
  f.append("file", file);
  return (await apiClient.post<ProductImport>(`${MY}/imports/upload`, f)).data;
}
export async function myGetImport(id: string) {
  return (await apiClient.get<ProductImport>(`${MY}/imports/${id}`)).data;
}
export async function myPreviewImport(id: string, body: PreviewBody) {
  return (await apiClient.post<ProductImport>(`${MY}/imports/${id}/preview`, body)).data;
}
export async function myApplyImport(id: string) {
  return (await apiClient.post<ProductImport>(`${MY}/imports/${id}/apply`)).data;
}
export async function myOverview() {
  return (await apiClient.get<MyOverview>(`${MY}/overview`)).data;
}
export async function listProducts(params: { q?: string; show?: ProductShow; duty_type?: string; page: number; page_size: number }) {
  return (await apiClient.get<{ total: number; rows: ProductRow[] }>(`${MY}/products`, { params })).data;
}
export async function getProduct(id: string) {
  return (await apiClient.get<ProductRow>(`${MY}/products/${id}`)).data;
}
export async function addProduct(body: ProductInput) {
  return (await apiClient.post<ProductRow>(`${MY}/products`, body)).data;
}
export async function editProduct(id: string, body: ProductInput) {
  return (await apiClient.put<ProductRow>(`${MY}/products/${id}`, body)).data;
}
export async function addDuty(productId: string, body: DutyInput) {
  return (await apiClient.post<ProductRow>(`${MY}/products/${productId}/duties`, body)).data;
}
export async function editDuty(id: string, body: DutyInput) {
  return (await apiClient.put<ProductRow>(`${MY}/duties/${id}`, body)).data;
}
export async function notificationsUsed() {
  return (await apiClient.get<NotificationUse[]>(`${MY}/duties/notifications`)).data;
}
export async function replaceNotification(body: { from_number: string; to_number: string; duty_type: string; new_serial: string; effective_from: string; apply: boolean }) {
  return (await apiClient.post<ReplaceResult>(`${MY}/duties/replace`, body)).data;
}

// ---------------------------------------------------------------- phase 5: the lookup engine (Super Admin)

export interface LineDuty {
  notification: string;
  serial: string;
  [key: string]: unknown;
}
export interface LineAnswer {
  cth: string;
  matched_on: string;
  scope: "importer" | "company" | "";
  product_id: string | null;
  duties: Record<string, LineDuty>;
}
export interface TryResult {
  new: LineAnswer;
  old: { ready: boolean; cth?: string; matched_on?: string } | null;
  product: { part_code: string; description: string; importer: string; verified: boolean } | null;
  outputs: { sheet: string; column: string; slot: string; label: string; value: string }[];
}
export interface TryLineIn {
  tenant_id: string;
  group_id?: string;
  part_code?: string;
  description?: string;
  importer?: string;
  origin?: string;
  on?: string;
}
export type CheckOutcome = "same" | "different" | "new_only" | "old_only" | "none";
export interface CheckSample {
  row: number;
  part_code: string;
  description: string;
  old: string;
  old_on: string;
  new: string;
  new_on: string;
}
export interface LookupCheck {
  id: string;
  group_id: string;
  status: "running" | "done" | "failed";
  counts: Partial<Record<CheckOutcome | "rows", number>>;
  samples?: Partial<Record<CheckOutcome, CheckSample[]>>;
  error: string;
  by_name: string;
  created_at: string;
  updated_at: string;
}

export async function tryLine(body: TryLineIn) {
  return (await apiClient.post<TryResult>(`${BASE}/lookup/try`, body)).data;
}
export async function startCheck(tenantId: string, groupId: string) {
  return (await apiClient.post<LookupCheck>(`${BASE}/lookup/checks`, { tenant_id: tenantId, group_id: groupId })).data;
}
export async function listChecks(tenantId: string, kind: "dump" | "jobs" = "dump") {
  return (await apiClient.get<LookupCheck[]>(`${BASE}/lookup/checks`, { params: { tenant_id: tenantId, kind } })).data;
}
export async function getCheck(id: string) {
  return (await apiClient.get<LookupCheck>(`${BASE}/lookup/checks/${id}`)).data;
}

// ---------------------------------------------------------------- phase 6: where the answers go (Super Admin)

export interface OutputSlot {
  duty_type: string;
  part: string;
  label: string;
  duty_name: string;
  part_label: string;
}
export interface ExcelColumn {
  sheet: string;
  column: string;
  field: string;
  on_screen: boolean;
  now: string;
  fixed_skills: number;
}
export type OutputTarget = { sheet: string; column: string };
export interface OutputsInfo {
  slots: OutputSlot[];
  columns: ExcelColumn[];
  mapping: Record<string, OutputTarget>;
  suggested: Record<string, OutputTarget>;
  mode: "off" | "shadow" | "on";
}

export async function getOutputs(tenantId: string, groupId: string) {
  return (await apiClient.get<OutputsInfo>(`${BASE}/outputs`, { params: { tenant_id: tenantId, group_id: groupId } })).data;
}
export async function saveOutputs(tenantId: string, groupId: string, mapping: Record<string, OutputTarget>) {
  return (await apiClient.put<{ mapping: Record<string, OutputTarget> }>(`${BASE}/outputs`, { tenant_id: tenantId, group_id: groupId, mapping })).data;
}

// ---------------------------------------------------------------- phase 7: against past jobs (Super Admin)

export type JobOutcome = "same" | "different" | "pm_blank" | "pm_only";
export interface JobSample {
  job: string;
  job_id: string;
  sheet: string;
  line: number;
  part_code: string;
  description: string;
  slot: string;
  label: string;
  sent: string;
  final: string;
  new: string;
}
export interface JobCheckCounts {
  jobs?: number;
  jobs_no_excel?: number;
  lines?: number;
  values?: number;
  team_changed?: number;
  pm_had_it?: number;
  same?: number;
  different?: number;
  pm_blank?: number;
  pm_only?: number;
  slots?: Record<string, Record<JobOutcome, number>>;
  no_product_columns?: string[];
}
export interface JobCheck {
  id: string;
  group_id: string;
  kind: "jobs";
  status: "running" | "done" | "failed";
  counts: JobCheckCounts;
  samples?: Partial<Record<JobOutcome | "team_changed", JobSample[]>>;
  options: { limit?: number; date_from?: string | null; date_to?: string | null };
  error: string;
  by_name: string;
  created_at: string;
}

export async function startJobCheck(body: { tenant_id: string; group_id: string; limit?: number; date_from?: string; date_to?: string }) {
  return (await apiClient.post<JobCheck>(`${BASE}/lookup/job-checks`, body)).data;
}
export async function listJobChecks(tenantId: string) {
  return (await apiClient.get<JobCheck[]>(`${BASE}/lookup/checks`, { params: { tenant_id: tenantId, kind: "jobs" } })).data;
}
export async function getJobCheck(id: string) {
  return (await apiClient.get<JobCheck>(`${BASE}/lookup/checks/${id}`)).data;
}

// ---------------------------------------------------------------- CTH phase 2: the switch and the Shadow results (Super Admin)

export type SwitchMode = "off" | "shadow" | "on";
export interface SwitchRow {
  group_id: string;
  name: string;
  mode: SwitchMode;
  changed_by_name: string;
  changed_at: string | null;
}
export async function listSwitches(tenantId: string) {
  return (await apiClient.get<{ switches: SwitchRow[]; settable_modes: SwitchMode[] }>(`${BASE}/switches`, { params: { tenant_id: tenantId } })).data;
}
export async function setSwitch(tenantId: string, groupId: string, mode: SwitchMode) {
  return (await apiClient.put<{ group_id: string; mode: SwitchMode }>(`${BASE}/switches`, { tenant_id: tenantId, group_id: groupId, mode })).data;
}

export type ShadowOutcome = "same" | "different" | "dump_only" | "master_only" | "candidates_differ" | "neither";
export interface ShadowGroup {
  group_id: string;
  jobs: number;
  lines: number;
  outcomes: Partial<Record<ShadowOutcome, number>>;
  last_at: string | null;
}
export interface ShadowLine {
  job_id: string;
  job: string;
  field: string;
  line: string;
  part: string;
  description: string;
  dump_cth: string;
  master_cth: string;
  outcome: ShadowOutcome;
  at: string | null;
}
export async function shadowResults(tenantId: string, days: number, groupId?: string) {
  return (await apiClient.get<{ days: number; groups: ShadowGroup[]; lines?: ShadowLine[] }>(`${BASE}/shadow`, {
    params: { tenant_id: tenantId, days, ...(groupId ? { group_id: groupId } : {}) },
  })).data;
}
