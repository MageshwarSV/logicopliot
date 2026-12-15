import { apiClient } from "./client";

/** Super Admin > OOC Copy Automation: ICEGATE's final OOC copy -> matched ERP job -> the customer's
 *  email set for the job's ERP quotation (app/core/ooc_copies.py). */
export interface OocSource { id: string; email: string; name: string; mode: string; tenant_id: string; tenant: string }
export interface OocKind { kind: string; label: string; count: number }
export interface OocLatest { received_at: string | null; be_no: string; be_date: string; subject: string; sender: string }
export interface OocOverview {
  sources: OocSource[];
  source: OocSource | null;
  days: number;
  total: number;
  kinds: OocKind[];
  latest_ooc: OocLatest[];
}

export type OocMode = "off" | "watch" | "on";
export interface OocSetting {
  source_id: string; mode: OocMode; check_every_minutes: number; start_from: string | null;
  last_check_at: string | null; last_error: string; changed_by: string; updated_at: string | null;
}
export interface OocCopy {
  id: string; received_at: string | null; checked_at: string | null; subject: string; be_no: string; be_date: string;
  port_code: string; mode: string; mawb: string; hawb: string; erp_job_no: string; party_name: string;
  quotation: string; emails: string; status: string; reason: string; sent_at: string | null;
}
export interface QuotationEmail { id: string; quotation: string; emails: string; note: string; updated_at: string | null }

export async function getOverview(sourceId: string | null, days: number): Promise<OocOverview> {
  const { data } = await apiClient.get<OocOverview>("/ooc-copies/overview", {
    params: { ...(sourceId ? { source_id: sourceId } : {}), days },
  });
  return data;
}

export async function getSetting(sourceId: string): Promise<OocSetting | null> {
  const { data } = await apiClient.get<{ setting: OocSetting | null }>("/ooc-copies/settings", { params: { source_id: sourceId } });
  return data.setting;
}

export async function saveSetting(body: { source_id: string; mode: OocMode; start_from: string | null; check_every_minutes: number }): Promise<OocSetting> {
  const { data } = await apiClient.put<{ setting: OocSetting }>("/ooc-copies/settings", body);
  return data.setting;
}

export async function checkNow(sourceId: string): Promise<Record<string, number>> {
  const { data } = await apiClient.post<{ counts: Record<string, number> }>("/ooc-copies/check", { source_id: sourceId });
  return data.counts;
}

export async function listCopies(sourceId: string, status?: string): Promise<{ counts: Record<string, number>; rows: OocCopy[] }> {
  const { data } = await apiClient.get<{ counts: Record<string, number>; rows: OocCopy[] }>("/ooc-copies/copies", {
    params: { source_id: sourceId, ...(status ? { status } : {}) },
  });
  return data;
}

export async function sendCopy(id: string): Promise<OocCopy> {
  const { data } = await apiClient.post<OocCopy>(`/ooc-copies/copies/${id}/send`);
  return data;
}

export async function listQuotationEmails(tenantId: string): Promise<{ rows: QuotationEmail[]; missing: string[] }> {
  const { data } = await apiClient.get<{ rows: QuotationEmail[]; missing: string[] }>("/ooc-copies/quotation-emails", { params: { tenant_id: tenantId } });
  return data;
}

export async function addQuotationEmail(body: { tenant_id: string; quotation: string; emails: string; note: string }): Promise<QuotationEmail> {
  const { data } = await apiClient.post<QuotationEmail>("/ooc-copies/quotation-emails", body);
  return data;
}

export async function editQuotationEmail(id: string, body: { tenant_id: string; quotation: string; emails: string; note: string }): Promise<QuotationEmail> {
  const { data } = await apiClient.put<QuotationEmail>(`/ooc-copies/quotation-emails/${id}`, body);
  return data;
}

export async function deleteQuotationEmail(id: string): Promise<void> {
  await apiClient.delete(`/ooc-copies/quotation-emails/${id}`);
}
