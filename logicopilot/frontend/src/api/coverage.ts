import { apiClient } from "./client";
import type { RegisterSummary } from "./erpRegister";

/** The ERP coverage report: the register's summary plus by client, by day and what reached Cargora. */
export interface Coverage extends Omit<RegisterSummary, "latest"> {
  by_client: { name: string; erp: number; cargora: number; gap: number }[];
  clients_total: number; clients_never: number; clients_never_jobs: number;
  by_day: { day: string; erp: number; cargora: number }[];
  cargora_received: number; cargora_with_erp_no: number;
  typed_although_in_cargora: { erp_job_no: string; job_date: string | null; stream: string; branch: string; party_name: string; cargora_job_id: string }[];
  typed_although_in_cargora_count: number;
  last_read: string | null; latest: string | null;
  /** Filter choices (every branch / shipment type in these dates) and whether a filter is on. */
  branches: string[]; streams: string[]; filtered: boolean;
}
export const getCoverage = (tenantId?: string, from?: string, to?: string, branch?: string, stream?: string) =>
  apiClient.get<Coverage>("/coverage", { params: { tenant_id: tenantId || undefined, date_from: from || undefined, date_to: to || undefined,
    branch: branch || undefined, stream: stream || undefined } }).then((r) => r.data);
export const getCoverageTenants = () =>
  apiClient.get<{ tenants: { id: string; name: string; rows: number }[] }>("/coverage/tenants").then((r) => r.data.tenants);
