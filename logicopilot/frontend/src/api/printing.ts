import { apiClient } from "./client";

/** Office printing (backend: api/v1/printing.py, core/printing.py). */
export interface PrintSettings {
  tenant_id: string; tenant_name: string; allowed: boolean; auto_print_enabled: boolean; cover_sheet: boolean;
  cancelled?: number;
}
export interface PrintAgent {
  id: string; tenant_id: string; name: string; paired: boolean; online: boolean; revoked: boolean;
  last_seen_at: string | null; version: string; platform: string; pairing_pending: boolean;
  printers_seen: { name: string; status: string }[];
}
export interface OfficePrinter {
  id: string; tenant_id: string; agent_id: string; name: string; location: string; device: string;
  copies: number; duplex: boolean; tray: string; staple: boolean; active: boolean;
}
export type PrinterInput = Omit<OfficePrinter, "id" | "tenant_id">;
export interface PrintJobRow {
  id: string; printer_id: string; job_id: string | null; kind: string; status: string; title: string;
  pages: number; copies: number; attempts: number; error: string | null; possibly_duplicate: boolean;
  created_at: string; printed_at: string | null; expires_at: string | null;
}
export interface PrintProfile {
  auto_print: boolean; print_when: "ready_for_review" | "after_erp"; printer_id: string | null; desk: string;
  copies: number | null; hours_from: string; hours_to: string;
}
export interface PersonRow extends PrintProfile {
  key: string; name: string; email: string; role: string; active: boolean;
}
export interface AvailablePrinters {
  allowed: boolean; can_send: boolean; cover_sheet?: boolean;
  printers: { id: string; name: string; location: string; online: boolean }[];
  my_setting?: (PrintProfile & { auto_print_enabled: boolean }) | null;
  auto_print?: { status: string; kind: string; printer: string; created_at: string; printed_at: string | null; error: string | null } | null;
}
export const PRINT_WHEN_LABEL: Record<string, string> = {
  ready_for_review: "Ready for review", after_erp: "After ERP submitted",
};

const t = (tenantId?: string) => (tenantId ? { tenant_id: tenantId } : {});

export const getSettings = (tenantId?: string) =>
  apiClient.get<PrintSettings>("/printing/settings", { params: t(tenantId) }).then((r) => r.data);
export const setAllowed = (tenantId: string, allowed: boolean) =>
  apiClient.put<PrintSettings>("/printing/settings/allowed", { tenant_id: tenantId, allowed }).then((r) => r.data);
export const saveSettings = (body: { auto_print_enabled?: boolean; cover_sheet?: boolean }, tenantId?: string) =>
  apiClient.put<PrintSettings>("/printing/settings", { ...body, ...t(tenantId) }).then((r) => r.data);

export const listAgents = (tenantId?: string) =>
  apiClient.get<{ items: PrintAgent[] }>("/printing/agents", { params: t(tenantId) }).then((r) => r.data.items);
export const addAgent = (name: string, tenantId?: string) =>
  apiClient.post<{ agent: PrintAgent; pairing_code: string; valid_minutes: number }>("/printing/agents", { name, ...t(tenantId) })
    .then((r) => r.data);
export const newPairingCode = (agentId: string, tenantId?: string) =>
  apiClient.post<{ pairing_code: string; valid_minutes: number }>(`/printing/agents/${agentId}/pairing-code`, {}, { params: t(tenantId) })
    .then((r) => r.data);
export const revokeAgent = (agentId: string, tenantId?: string) =>
  apiClient.post<PrintAgent>(`/printing/agents/${agentId}/revoke`, {}, { params: t(tenantId) }).then((r) => r.data);

export const listPrinters = (tenantId?: string) =>
  apiClient.get<{ items: OfficePrinter[] }>("/printing/printers", { params: t(tenantId) }).then((r) => r.data.items);
export const addPrinter = (body: PrinterInput, tenantId?: string) =>
  apiClient.post<OfficePrinter>("/printing/printers", body, { params: t(tenantId) }).then((r) => r.data);
export const editPrinter = (id: string, body: Partial<PrinterInput>, tenantId?: string) =>
  apiClient.patch<OfficePrinter>(`/printing/printers/${id}`, body, { params: t(tenantId) }).then((r) => r.data);
export const removePrinter = (id: string, tenantId?: string) =>
  apiClient.delete<{ printer: OfficePrinter; cancelled: number }>(`/printing/printers/${id}`, { params: t(tenantId) }).then((r) => r.data);
export const testPrint = (id: string, tenantId?: string) =>
  apiClient.post<{ print_job: PrintJobRow; agent_online: boolean }>(`/printing/printers/${id}/test`, {}, { params: t(tenantId) })
    .then((r) => r.data);

export const listPrintJobs = (tenantId?: string, limit = 50) =>
  apiClient.get<{ items: PrintJobRow[] }>("/printing/jobs", { params: { ...t(tenantId), limit } }).then((r) => r.data.items);
export const cancelPrintJob = (id: string, tenantId?: string) =>
  apiClient.post<PrintJobRow>(`/printing/jobs/${id}/cancel`, {}, { params: t(tenantId) }).then((r) => r.data);
export const retryPrintJob = (id: string, tenantId?: string) =>
  apiClient.post<PrintJobRow>(`/printing/jobs/${id}/retry`, {}, { params: t(tenantId) }).then((r) => r.data);

export const availableForJob = (jobId: string) =>
  apiClient.get<AvailablePrinters>("/printing/available", { params: { job_id: jobId } }).then((r) => r.data);
export function sendJobToPrinter(jobId: string, printerId: string, pdf: Blob) {
  const form = new FormData();
  form.append("printer_id", printerId);
  form.append("file", pdf, "pages.pdf");
  return apiClient.post<{ print_job: PrintJobRow; printer: string; agent_online: boolean }>(
    `/printing/send-job/${jobId}`, form, { headers: { "Content-Type": "multipart/form-data" }, timeout: 180000 },
  ).then((r) => r.data);
}

export const listPeople = (tenantId?: string) =>
  apiClient.get<{ allowed: boolean; auto_print_enabled: boolean; rows: PersonRow[] }>("/printing/people", { params: t(tenantId) })
    .then((r) => r.data);
export const savePerson = (key: string, body: Partial<PrintProfile>, tenantId?: string) =>
  apiClient.put<PrintProfile & { key: string }>(`/printing/people/${key}`, { ...body, ...t(tenantId) }).then((r) => r.data);
export const savePeopleBulk = (keys: string[], body: Partial<Pick<PrintProfile, "auto_print" | "print_when" | "printer_id">>, tenantId?: string) =>
  apiClient.post<{ saved: number }>("/printing/people/bulk", { keys, ...body, ...t(tenantId) }).then((r) => r.data);

export interface PrintOverview {
  agents: { id: string; tenant_id: string; tenant_name: string; name: string; online: boolean; last_seen_at: string | null;
    version: string; printers: number; offline_minutes: number; problem: boolean }[];
  printed_today: number; failed_today: number; waiting_long: number; office_hours: boolean;
  failed: { id: string; tenant_id: string; tenant_name: string; title: string; printer: string; error: string | null;
    kind: string; job_id: string | null; updated_at: string; can_retry: boolean }[];
}
export const getOverview = () => apiClient.get<PrintOverview>("/printing/overview").then((r) => r.data);
