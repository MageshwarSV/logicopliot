import { apiClient } from "./client";

/** ERP Screen Map (backend: api/v1/erp_screen_map.py). Where things are in a customer's ERP,
 *  filled by a read-only explorer. Nothing here connects to the ERP. */
export type Safety = "safe" | "blocked" | "unknown" | "";

export interface ScreenMap {
  id: string;
  erp_name: string;
  site_label: string;
  tenant_id: string | null;
  tenant_name: string;
  streams: string[];
  modules: string[];
  notes: string;
  created_by_name: string;
  created_at: string | null;
  screens: number;
  last_visit_at?: string | null;
}

export interface ScreenRow {
  id: string;
  key: string;
  module: string;
  menu_path: string[];
  title: string;
  screen_type: string;
  parent_id: string | null;
  streams: string[];
  needs_job_data: boolean;
  meaning: string;
  status: string;
  position: number;
  last_seen_at: string | null;
  elements: number;
  fields: number;
  mandatory: number;
  actions: number;
  blocked: number;
  mapped: number;
  reviewed: number;
}

export interface MapRun {
  id: string;
  source: string;
  scope: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  counts: Record<string, number>;
  blocked_skipped: number;
  error: string;
  started_by_name: string;
}

export interface MapDetail extends ScreenMap {
  screen_list: ScreenRow[];
  runs: MapRun[];
}

export interface MapElement {
  id: string;
  key: string;
  kind: string;
  label: string;
  section: string;
  input_type: string;
  mandatory: boolean;
  read_only: boolean;
  options: string[];
  locator: Record<string, string>;
  position: number;
  standard_field: string;
  meaning: string;
  action_safety: Safety;
  status: string;
  review_note: string;
  reviewed_by_name: string | null;
}

export interface ScreenLinkRow { screen_id: string; title: string; action: string; label: string }

export interface ScreenDetail {
  id: string;
  map_id: string;
  key: string;
  module: string;
  menu_path: string[];
  title: string;
  screen_type: string;
  url_pattern: string;
  parent_id: string | null;
  parent_title: string;
  streams: string[];
  needs_job_data: boolean;
  meaning: string;
  status: string;
  first_seen_at: string | null;
  last_seen_at: string | null;
  review_note: string;
  reviewed_by_name: string | null;
  has_screenshot: boolean;
  elements: MapElement[];
  leads_to: ScreenLinkRow[];
  comes_from: ScreenLinkRow[];
}

export interface MapMeta {
  screen_types: string[];
  element_kinds: string[];
  safety: string[];
  standard_fields: Record<string, string>;
  customers: { id: string; name: string }[];
}

const base = "/erp-screen-map";

/** The explorer's screenshot (cookie-authenticated, so a plain <img src> works). */
export function screenshotUrl(screenId: string): string {
  return `${apiClient.defaults.baseURL ?? "/api/v1"}${base}/screens/${screenId}/screenshot`;
}

export async function getMeta(): Promise<MapMeta> {
  return (await apiClient.get(`${base}/meta`)).data;
}
export async function listMaps(): Promise<ScreenMap[]> {
  return (await apiClient.get(`${base}/maps`)).data.maps;
}
export async function createMap(body: {
  erp_name: string; site_label: string; tenant_id: string | null; streams: string[]; modules: string[]; notes?: string;
}): Promise<ScreenMap> {
  return (await apiClient.post(`${base}/maps`, body)).data;
}
export async function getMap(id: string): Promise<MapDetail> {
  return (await apiClient.get(`${base}/maps/${id}`)).data;
}
export async function loadSnapshot(id: string, snapshot: unknown): Promise<{ run_id: string; counts: Record<string, number> }> {
  return (await apiClient.post(`${base}/maps/${id}/snapshot`, snapshot)).data;
}
export async function getScreen(id: string): Promise<ScreenDetail> {
  return (await apiClient.get(`${base}/screens/${id}`)).data;
}
export async function patchScreen(id: string, body: { meaning?: string; review_note?: string; reviewed?: boolean; needs_job_data?: boolean }): Promise<ScreenDetail> {
  return (await apiClient.patch(`${base}/screens/${id}`, body)).data;
}
export async function patchElement(id: string, body: {
  meaning?: string; standard_field?: string; review_note?: string; reviewed?: boolean; action_safety?: "safe" | "blocked";
}): Promise<MapElement> {
  return (await apiClient.patch(`${base}/elements/${id}`, body)).data;
}

/** Copy a map to another Cargora server (SIT -> production): the whole map as one .zip. */
export async function exportMap(mapId: string): Promise<{ blob: Blob; filename: string }> {
  const r = await apiClient.get(`${base}/maps/${mapId}/export`, { responseType: "blob" });
  const cd = String(r.headers["content-disposition"] ?? "");
  const m = /filename="([^"]+)"/.exec(cd);
  return { blob: r.data as Blob, filename: m ? m[1] : "erp-map.zip" };
}
export interface ImportResult {
  map_id: string; replaced: boolean; customer: string; customer_missing: boolean;
  counts: { screens: number; elements: number; links: number; work_paths: number; screenshots: number };
}
/** Load a map exported from another server. Same ERP + site + customer here = its contents are replaced. */
export async function importMap(file: File): Promise<ImportResult> {
  const form = new FormData();
  form.append("file", file);
  return (await apiClient.post(`${base}/import`, form, { timeout: 300000 })).data;
}
