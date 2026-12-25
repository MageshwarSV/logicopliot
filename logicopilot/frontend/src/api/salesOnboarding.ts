/** Sales > Onboarding (backend app/api/v1/sales_onboarding.py) - one login only for now. */
import { apiClient } from "./client";

export type StepStatus = "ready" | "missing" | "confirm" | "not_needed";
export interface Step {
  key: string; title: string; todo: string; status: StepStatus; detail: string; can_confirm: boolean;
  confirmed: { at: string; by: string } | null;
}
export interface Onboarding {
  id: string; lead_id: string; company: string; erp: string; streams: string[]; tenant_id: string | null; nda_signed_on: string | null;
  erp_url: string; erp_username: string; has_password: boolean; account_in_use: boolean; read_only: boolean; live_customer: string | null; erp_branches: string[]; branch_read: { status?: "requested" | "running" | "done" | "failed"; at?: string; note?: string }; steps: Step[]; ready: number; total: number; checked_at: string | null;
}
export interface OnboardingList { rows: Onboarding[]; tenants: { id: string; name: string; live: boolean }[] }

const base = "/sales/onboarding";
const d = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export const getAccess = () => d(apiClient.get<{ allowed: boolean }>(`${base}/access`)).then((r) => r.allowed);
export const list = () => d(apiClient.get<OnboardingList>(base));
export const start = (lead_id: string) => d(apiClient.post<Onboarding>(base, { lead_id }));
export const edit = (id: string, b: Partial<Pick<Onboarding, "erp" | "streams" | "tenant_id" | "nda_signed_on">>) => d(apiClient.patch<Onboarding>(`${base}/${id}`, b));
export const saveLogin = (id: string, b: { url: string; username: string; password: string }) => d(apiClient.put<Onboarding>(`${base}/${id}/login`, b));
export const removeLogin = (id: string) => d(apiClient.delete<Onboarding>(`${base}/${id}/login`));
export const confirmStep = (id: string, key: string, done: boolean, signedOn?: string) => d(apiClient.put<Onboarding>(`${base}/${id}/confirm/${key}`, { done, signed_on: signedOn }));
export interface Source { id: string; name: string; customer: string; jobs: number }
export const setupChoices = (id: string) => d(apiClient.get<{ sources: Record<string, Source[]> }>(`${base}/${id}/setup`)).then((r) => r.sources);
export const setUp = (id: string, b: { name: string; templates: Record<string, string> }) => d(apiClient.post<Onboarding>(`${base}/${id}/setup`, b));
export const check = (id: string) => d(apiClient.post<Onboarding>(`${base}/${id}/check`));
export const get = (id: string) => d(apiClient.get<Onboarding>(`${base}/${id}`));

// Stage 1: what a first ERP entry needs
export const readBranches = (id: string) => d(apiClient.post<Onboarding>(`${base}/${id}/branches/read`));
export const typeBranches = (id: string, branches: string[]) => d(apiClient.put<Onboarding>(`${base}/${id}/branches`, { branches }));
export interface Loaded { onboarding: Onboarding; result: { added: number; already_there?: number; skipped?: number; parties?: number; jobs?: number; tables?: number } }
const send = <T,>(url: string, file: File) => { const f = new FormData(); f.append("file", file); return d(apiClient.post<T>(url, f)); };
export const upload = (id: string, what: "parties" | "job-report", file: File) => send<Loaded>(`${base}/${id}/${what}`, file);
export const fillCodes = (id: string) => d(apiClient.post<Loaded>(`${base}/${id}/codes`));
export interface ProductUpload { id: string; file_name: string; status: "mapping" | "reading" | "ready" | "applying" | "done" | "failed"; counts: Record<string, number>; error: string; columns: { field: string; heading: string }[] }
export const uploadProducts = (id: string, file: File) => send<ProductUpload>(`${base}/${id}/products`, file);
export const productUpload = (id: string, iid: string) => d(apiClient.get<ProductUpload>(`${base}/${id}/products/${iid}`));
export const applyProducts = (id: string, iid: string) => d(apiClient.post<ProductUpload>(`${base}/${id}/products/${iid}/apply`));
