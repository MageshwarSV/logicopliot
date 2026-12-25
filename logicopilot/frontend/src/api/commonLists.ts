import { apiClient } from "./client";

// Common lists - port, customs house, unit, currency ... codes once for the whole platform
// (backend app/api/v1/common_lists.py). No job or template reads them yet.
const BASE = "/common-lists";

export interface CommonList {
  key: string;
  title: string;
  about: string;
  headers: string[];
  in_templates: boolean;
  active: number;
  inactive: number;
}

export interface CommonRow {
  id: string;
  code: string;
  name: string;
  extra: string;
  note: string;
  source: string;
  is_active: boolean;
}

export interface ListPreview {
  total: number;
  active_now: number;
  added: number;
  changed: number;
  reactivated: number;
  deactivated: number;
  examples_added: string[];
  examples_deactivated: string[];
  skipped: number;
  examples_skipped: { value: string; reason: string }[];
  large_removal: boolean;
}

export interface ListChange {
  id: string;
  source: string;
  by: string | null;
  at: string | null;
  total: number;
  added: number;
  changed: number;
  deactivated: number;
  reactivated: number;
  skipped: number;
}

export interface TemplateCompare {
  template: string;
  tenant: string;
  field: string;
  rows: number;
  same: number;
  only_template: number;
  examples_only_template: string[];
  only_common: number;
  examples_only_common: string[];
  name_differs: number;
  examples_name_differs: string[];
}

export async function getLists(): Promise<CommonList[]> {
  return (await apiClient.get<{ lists: CommonList[] }>(BASE)).data.lists;
}

export async function searchList(key: string, params: { q?: string; include_inactive?: boolean; page: number; page_size: number }): Promise<{ total: number; rows: CommonRow[] }> {
  return (await apiClient.get<{ total: number; rows: CommonRow[] }>(`${BASE}/${key}/rows`, { params })).data;
}

export async function getHistory(key: string): Promise<ListChange[]> {
  return (await apiClient.get<{ changes: ListChange[] }>(`${BASE}/${key}/history`)).data.changes;
}

export async function compareTemplates(key: string): Promise<TemplateCompare[]> {
  return (await apiClient.get<{ templates: TemplateCompare[] }>(`${BASE}/${key}/compare`)).data.templates;
}

/** From the approved templates (no file), or from a file. `save` false only shows what would change. */
export async function updateList(key: string, file: File | null, save: boolean): Promise<ListPreview> {
  const body = file ? new FormData() : undefined;
  if (file) body?.append("file", file);
  return (await apiClient.post<ListPreview>(`${BASE}/${key}/${file ? "upload" : "templates"}${save ? "" : "/preview"}`, body)).data;
}

export async function downloadList(key: string): Promise<void> {
  const { data } = await apiClient.get<Blob>(`${BASE}/${key}/download`, { responseType: "blob" });
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${key}.xlsx`;
  a.click();
  URL.revokeObjectURL(url);
}
