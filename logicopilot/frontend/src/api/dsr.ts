import { apiClient } from "./client";

/** One sheet of the DSR: which jobs go on it (first match wins) and its fixed values. Empty lists = any. */
export interface DsrSheet {
  name: string;
  importer_contains?: string[];
  also_contains?: string[];
  not_contains?: string[];
  consignee?: string;
  department?: string;
  delivery_place?: string;
  extra?: string[];
}

export interface DsrProfile {
  id?: string;
  name: string;
  enabled: boolean;
  run_time: string;
  customer: string;
  stream: string;
  branches: string[];
  jobs_from: string | null;
  cleared_from: string | null;
  sheets: DsrSheet[];
  cleared_sheet: string;
  changed_by?: string;
  updated_at?: string | null;
}

export interface DsrJob {
  ref: string;
  job_date: string | null;
  sheet: string;
  consignee: string;
  be_no: string;
  ooc_date: string;
  status: string;
  read_at: string | null;
  read_error: string;
}

export interface DsrRun {
  id: string;
  status: string;
  error: string;
  trigger: string;
  counts: Record<string, number>;
  created_at: string | null;
  finished_at: string | null;
}

export interface DsrState {
  profile: DsrProfile | null;
  defaults: DsrProfile;
  jobs: DsrJob[];
  counts: Record<string, number>;
  live?: number;
  read?: number;
  failed?: number;
  runs: DsrRun[];
}

export const getDsr = () => apiClient.get<DsrState>("/dsr").then((r) => r.data);
export const saveDsr = (p: DsrProfile) => apiClient.put<{ profile: DsrProfile }>("/dsr", p).then((r) => r.data.profile);
export const readNow = () => apiClient.post("/dsr/read-now").then((r) => r.data);

export async function downloadDsr(): Promise<void> {
  const r = await apiClient.get<Blob>("/dsr/excel", { responseType: "blob" });
  const cd = String(r.headers["content-disposition"] ?? "");
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? "DSR.xlsx";
  const url = URL.createObjectURL(r.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
