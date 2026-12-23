import { apiClient } from "./client";
import type { Tenant } from "../types/tenant";

export async function listTenants(): Promise<Tenant[]> {
  const response = await apiClient.get<Tenant[]>("/tenants");
  return response.data;
}

export async function getTenant(tenantId: string): Promise<Tenant> {
  const response = await apiClient.get<Tenant>(`/tenants/${tenantId}`);
  return response.data;
}

/** Super Admin switches a customer off / back on: off = no sign-in, no mail read, no ERP
 *  logins, no platform fee while off. Nothing is deleted. */
export async function setTenantActive(tenantId: string, isActive: boolean): Promise<Tenant> {
  const response = await apiClient.patch<Tenant>(`/tenants/${tenantId}/active`, { is_active: isActive });
  return response.data;
}

export async function deleteTenant(tenantId: string): Promise<void> {
  await apiClient.delete(`/tenants/${tenantId}`);
}

/** "Generate Link" on the Super Admin dashboard - creates the tenant's IRN Pending key the
 *  first time this is called for them, or just returns the existing one on every call after
 *  that (never rotates it). */
export async function generateIrnPendingKey(tenantId: string): Promise<Tenant> {
  const response = await apiClient.post<Tenant>(`/tenants/${tenantId}/irn-pending-key`);
  return response.data;
}

/** Tenant Admin manages their own tenant's allowed_modes (the "Shipment Type" page); Super
 *  Admin can use it for any tenant. Empty array clears the restriction (unrestricted). */
export async function updateTenant(
  tenantId: string,
  payload: {
    allowed_modes?: string[];
    role_write_enabled?: Record<string, boolean>;
    gk2_required_by_mode?: Record<string, boolean>;
    /** Super Admin only (Edit tenant). */
    name?: string;
    hq_city?: string;
    billing_address?: string;
    billing_state_code?: string;
    party_master_scope?: "template" | "tenant";
  },
): Promise<Tenant> {
  const response = await apiClient.patch<Tenant>(`/tenants/${tenantId}`, payload);
  return response.data;
}

/** Pure reference data for the Super Admin's own records - what this tenant is billed for
 *  CARGORA itself (platform fee + two-tier AI page rate) and which TrackContainer.in plan
 *  they're on. Returns the standard published rates when nothing has been saved yet. */
/** A standard Cargora platform plan (backend app/core/billing.py PLATFORM_PLANS). */
export interface PlatformPlan {
  key: PlatformPlanKey; label: string; months: number; monthly_price: number; billed_amount: number; discount_percent: number;
}
export type PlatformPlanKey = "monthly" | "quarterly" | "semi_annual" | "annual";

export interface TenantBillingConfig {
  /** Which plan the customer is on. cargora_monthly_fee is the price PER MONTH on it (standard
   *  or negotiated); a longer plan bills fee x months, in advance, every `months` months. */
  platform_plan: PlatformPlanKey;
  platform_plans?: PlatformPlan[];
  cargora_monthly_fee: number;
  /** YYYY-MM-DD: the price above holds up to this date's month, then the plan's standard price. */
  special_price_until?: string | null;
  /** YYYY-MM-DD: when the current plan began (set when the plan changes); longer plans count
   *  their cycles from the later of this and the billing start date. */
  plan_start_date?: string | null;
  cargora_tier1_rate_per_page: number;
  cargora_tier1_page_limit: number;
  cargora_tier2_rate_per_page: number;
  /** A page never matched to any document ("Not Required") is billed at this flat rate
   *  instead of the Tier 1/2 rate above. */
  not_required_page_rate: number;
  /** OOC Copy Automation: charge per OOC copy sent to the customer (1.00 standard, 0 = free). */
  ooc_copy_rate?: number;
  /** Add-on billing: "off" (nothing extra) or "usage" - Ex-Bond ERP entries and Bond Documents
   *  pages billed at the rates below from addon_start_date (YYYY-MM-DD). */
  addon_billing?: "off" | "usage";
  addon_start_date?: string | null;
  exbond_entry_rate?: number;
  bond_page_rate?: number;
  trackcontainer_plan: "starter" | "professional" | null;
  trackcontainer_starter_price: number;
  trackcontainer_starter_container_limit: number;
  trackcontainer_professional_price: number;
  trackcontainer_professional_container_limit: number;
  gst_percent: number;
  /** YYYY-MM-DD go-live date, or null for no proration. The calendar month this falls in has
   *  its platform fee pro-rated to the days actually live; every month after bills in full. */
  billing_start_date: string | null;
}

export async function getTenantBillingConfig(tenantId: string): Promise<TenantBillingConfig> {
  const response = await apiClient.get<TenantBillingConfig>(`/tenants/${tenantId}/billing-config`);
  return response.data;
}

/** Only the fields included are changed - leave the rest out to keep them as they are. */
export async function updateTenantBillingConfig(
  tenantId: string,
  payload: Partial<TenantBillingConfig>,
): Promise<TenantBillingConfig> {
  const response = await apiClient.put<TenantBillingConfig>(`/tenants/${tenantId}/billing-config`, payload);
  return response.data;
}

/** This tenant's own extraction pause + OpenAI key routing, independent of every other
 *  tenant and of the platform-wide switches on Settings. "shared" = use the global OpenAI
 *  key pool (today's only behavior); "own" = use only this tenant's own keys below. */
export interface TenantExtractionConfig {
  extraction_paused: boolean;
  openai_key_mode: "shared" | "own";
}

export async function getTenantExtractionConfig(tenantId: string): Promise<TenantExtractionConfig> {
  const response = await apiClient.get<TenantExtractionConfig>(`/tenants/${tenantId}/extraction-config`);
  return response.data;
}

export async function updateTenantExtractionConfig(
  tenantId: string,
  payload: Partial<TenantExtractionConfig>,
): Promise<TenantExtractionConfig> {
  const response = await apiClient.put<TenantExtractionConfig>(
    `/tenants/${tenantId}/extraction-config`,
    payload,
  );
  return response.data;
}

export interface TenantOpenAIKey {
  id: string;
  label: string;
  is_active: boolean;
  sort_order: number;
}

export async function listTenantOpenAIKeys(tenantId: string): Promise<TenantOpenAIKey[]> {
  const response = await apiClient.get<TenantOpenAIKey[]>(`/tenants/${tenantId}/openai-key-pool`);
  return response.data;
}

export async function addTenantOpenAIKey(
  tenantId: string,
  label: string,
  apiKey: string,
): Promise<TenantOpenAIKey> {
  const response = await apiClient.post<TenantOpenAIKey>(`/tenants/${tenantId}/openai-key-pool`, {
    label,
    api_key: apiKey,
  });
  return response.data;
}

export async function setTenantOpenAIKeyActive(
  tenantId: string,
  keyId: string,
  isActive: boolean,
): Promise<TenantOpenAIKey> {
  const response = await apiClient.patch<TenantOpenAIKey>(
    `/tenants/${tenantId}/openai-key-pool/${keyId}`,
    { is_active: isActive },
  );
  return response.data;
}

export async function deleteTenantOpenAIKey(tenantId: string, keyId: string): Promise<void> {
  await apiClient.delete(`/tenants/${tenantId}/openai-key-pool/${keyId}`);
}

export interface ShipmentTypeUsage {
  shipment_type: string;
  jobs: number;
  pages: number;
}

/** The Billing & Usage page's headline figure for one calendar month. The current month is
 *  always live (is_finalized: false, no invoice fields set); any earlier month is a permanent,
 *  already-raised invoice's own frozen numbers. */
export interface BillingUsage {
  /** Set for Today / This week (YYYY-MM-DD). */
  range_from?: string | null;
  range_to?: string | null;
  month: string; // YYYY-MM
  is_finalized: boolean;
  invoice_id: string | null;
  invoice_number: string | null;
  status: "unpaid" | "paid" | null;
  total_jobs: number;
  total_pages: number;
  by_shipment_type: ShipmentTypeUsage[];
  /** Of total_pages: first-time processing vs an explicit reclassify-triggered re-run. null on
   *  a finalized (past-month, from a stored Invoice) response - older invoices never recorded
   *  this breakdown. */
  pages_original: number | null;
  pages_rerun: number | null;
  /** Read live from current job/document state, not the permanent ledger, so this can drift
   *  slightly from pages_original if a page was deleted afterward without a matching rerun.
   *  null on a finalized response, same reason as above. */
  final_classified_pages: number | null;
  final_unclassified_pages: number | null;
  /** Of the jobs billed THIS period (by event date, not job creation date - a different
   *  scoping from total_jobs above), how many still exist vs have been hard-deleted since.
   *  null on a finalized response, same reason as above. */
  active_jobs_billed: number | null;
  deleted_jobs_billed: number | null;
  /** Original Pages minus whatever is still classified/unclassified live - a page billed once
   *  and later removed (a duplicate/wrong upload deleted, with no rerun to replace it) stays
   *  billed forever, but isn't counted as classified or unclassified anywhere any more. null on
   *  a finalized response, same reason as above. */
  deleted_pages: number | null;
  platform_fee: number;
  /** platform_fee_billed_days < platform_fee_month_days means this month's fee was pro-rated
   *  (a go-live date fell partway through it). Equal means a normal, full-month charge. */
  platform_fee_billed_days: number;
  platform_fee_month_days: number;
  /** The plan and the months the platform fee covers (YYYY-MM-DD); null on invoices from
   *  before plans existed (all monthly). */
  platform_plan?: PlatformPlanKey | null;
  platform_cycle_start?: string | null;
  platform_cycle_end?: string | null;
  tier1_rate: number;
  tier1_pages: number;
  tier1_amount: number;
  tier2_rate: number;
  tier2_pages: number;
  tier2_amount: number;
  /** Pages never matched to any document ("Not Required"), billed at this flat rate instead
   *  of Tier 1/2 - not counted in tier1_pages/tier2_pages above. */
  not_required_rate: number;
  not_required_pages: number;
  not_required_amount: number;
  /** OOC copies sent in the month, each at its rate - included in usage_charges. */
  ooc_copies?: number;
  ooc_rate?: number;
  ooc_amount?: number;
  /** Add-ons on "Usage based": Ex-Bond ERP entries and Bond Documents pages - in usage_charges. */
  exbond_entries?: number;
  exbond_rate?: number;
  exbond_amount?: number;
  bond_pages?: number;
  bond_page_rate?: number;
  bond_amount?: number;
  usage_charges: number;
  subtotal: number;
  gst_percent: number;
  gst_amount: number;
  total_amount: number;
  /** false before the customer's go-live date (or with none set) - nothing is billed. */
  billing_started?: boolean;
}

export interface Invoice {
  id: string;
  invoice_number: string;
  period_start: string;
  period_end: string;
  platform_fee: number;
  platform_fee_billed_days: number;
  platform_fee_month_days: number;
  /** The plan and the months the platform fee covers (YYYY-MM-DD); null on invoices from
   *  before plans existed (all monthly). */
  platform_plan?: PlatformPlanKey | null;
  platform_cycle_start?: string | null;
  platform_cycle_end?: string | null;
  total_jobs: number;
  total_pages: number;
  tier1_rate: number;
  tier1_pages: number;
  tier1_amount: number;
  tier2_rate: number;
  tier2_pages: number;
  tier2_amount: number;
  not_required_rate: number;
  not_required_pages: number;
  not_required_amount: number;
  /** OOC copies sent in the month, each at its rate - included in usage_charges. */
  ooc_copies?: number;
  ooc_rate?: number;
  ooc_amount?: number;
  /** Add-ons on "Usage based": Ex-Bond ERP entries and Bond Documents pages - in usage_charges. */
  exbond_entries?: number;
  exbond_rate?: number;
  exbond_amount?: number;
  bond_pages?: number;
  bond_page_rate?: number;
  bond_amount?: number;
  usage_charges: number;
  subtotal: number;
  gst_percent: number;
  gst_amount: number;
  total_amount: number;
  by_shipment_type: Record<string, { jobs: number; pages: number }>;
  status: "unpaid" | "paid";
  paid_at: string | null;
  created_at: string;
  /** Razorpay payment id when paid online with Pay now; null for bank transfer or unpaid. */
  payment_reference?: string | null;
}

/** Omit `month` for the current, live month; pass "YYYY-MM" for an earlier, finalized one. */
/** `period` "today" / "week": usage for just that window (India time); the bill amounts in the
 *  reply stay the month's. */
export async function getBillingUsage(tenantId: string, month?: string, period?: "today" | "week"): Promise<BillingUsage> {
  const response = await apiClient.get<BillingUsage>(`/tenants/${tenantId}/billing/usage`, {
    params: period ? { period } : month ? { month } : undefined,
  });
  return response.data;
}

export async function listInvoices(tenantId: string): Promise<Invoice[]> {
  const response = await apiClient.get<Invoice[]>(`/tenants/${tenantId}/billing/invoices`);
  return response.data;
}

/** Super Admin or SaaS Finance - marks an invoice paid once payment is actually received
 *  outside the platform (there is no payment gateway integration yet). */
export async function markInvoicePaid(tenantId: string, invoiceId: string, paid = true): Promise<Invoice> {
  const response = await apiClient.post<Invoice>(
    `/tenants/${tenantId}/billing/invoices/${invoiceId}/mark-paid`,
    { paid },
  );
  return response.data;
}

export interface JobBillingRow {
  job_id: string;
  job_reference: string;
  shipment_type: string;
  /** A live Job.status value, or "deleted" if the job no longer exists. */
  status: string;
  started_at: string; // ISO 8601
  original_pages: number;
  rerun_pages: number;
  final_classified_pages: number;
  final_unclassified_pages: number;
  /** original_pages minus whatever is still classified/unclassified live - a page billed once
   *  (real OCR cost incurred) and later removed (a duplicate/wrong upload deleted, with no
   *  rerun to replace it) stays billed forever, but is no longer counted as classified or
   *  unclassified anywhere. Never negative. */
  deleted_pages: number;
  total_billed: number;
  /** A deleted job only, and sent to a Super Admin only: who deleted it (name and email, or
   *  what removed it when it was not a person) and when. Null otherwise - including for a job
   *  deleted before deletions were recorded. */
  deleted_by?: string | null;
  deleted_at?: string | null;
}

export interface JobBillingPage {
  items: JobBillingRow[];
  total: number;
  page: number;
  page_size: number;
}

/** Which StatCard was clicked on the Billing & Usage page - narrows the Job Details table to
 *  just the jobs that number is counting. Keep in sync with backend.billing.HIGHLIGHTS. */
export type JobBillingHighlight = "deleted_jobs" | "unclassified" | "deleted_pages" | "rerun";

export interface JobBillingFilters {
  month?: string;
  search?: string;
  shipmentType?: string;
  /** YYYY-MM-DD. Narrows within the selected month - omit for the full month. */
  dateFrom?: string;
  dateTo?: string;
  highlight?: JobBillingHighlight | null;
}

function billingJobsParams(filters: JobBillingFilters) {
  return {
    month: filters.month || undefined,
    search: filters.search || undefined,
    shipment_type: filters.shipmentType || undefined,
    date_from: filters.dateFrom || undefined,
    date_to: filters.dateTo || undefined,
    highlight: filters.highlight || undefined,
  };
}

/** The Billing & Usage page's own per-job table, server-paginated. */
export async function listBillingJobs(
  tenantId: string,
  filters: JobBillingFilters,
  page: number,
  pageSize: number,
): Promise<JobBillingPage> {
  const response = await apiClient.get<JobBillingPage>(`/tenants/${tenantId}/billing/jobs`, {
    params: { ...billingJobsParams(filters), page, page_size: pageSize },
  });
  return response.data;
}

/** Downloads the same rows listBillingJobs shows (same filters, no pagination) as a CSV blob -
 *  the caller turns this into an object-URL download. */
export async function exportBillingJobs(tenantId: string, filters: JobBillingFilters): Promise<Blob> {
  const response = await apiClient.get<Blob>(`/tenants/${tenantId}/billing/jobs/export`, {
    params: billingJobsParams(filters),
    responseType: "blob",
  });
  return response.data;
}

export interface DashboardFilters {
  /** YYYY-MM-DD, inclusive. Both default server-side to the current month so far. */
  dateFrom?: string;
  dateTo?: string;
  /** Comma-separated shipment modes (e.g. "Sea Import,Air Import"). Omit for every mode. */
  mode?: string;
  /** Processing time only: just the jobs that went into the ERP on their own, first time. */
  autoFirstTime?: boolean;
}

function dashboardParams(filters: DashboardFilters) {
  return {
    date_from: filters.dateFrom || undefined,
    date_to: filters.dateTo || undefined,
    mode: filters.mode || undefined,
    auto_first_time: filters.autoFirstTime || undefined,
  };
}

export interface DocTypeAccuracy {
  document_name: string;
  documents: number;
  fields_extracted: number;
  fields_edited: number;
  accuracy_pct: number | null;
}

export interface DashboardTrendPoint {
  day: string;
  accuracy_pct?: number | null;
  avg_total_tat_minutes?: number | null;
}

export interface JobAccuracy {
  job_id: string;
  reference: string;
  mode: string | null;
  completed_at: string | null;
  fields_extracted: number;
  fields_edited: number;
  accuracy_pct: number | null;
}

export interface AccuracyDashboard {
  documents_processed: number;
  fields_extracted_by_ai: number;
  fields_manually_edited: number;
  accuracy_pct: number | null;
  /** How many completed jobs this is computed over - same population as total_jobs on
   *  ProcessingTimeDashboard/WorkforceDashboard. Shown as "Total Completed Jobs". */
  jobs_completed: number;
  by_document_type: DocTypeAccuracy[];
  trend: DashboardTrendPoint[];
  /** One row per job in the window, newest-completed first - the drill-down table under the
   *  aggregate cards. */
  by_job: JobAccuracy[];
}

/** One completed job's own extraction/review/ERP-entry durations - shared drill-down row shape
 *  for both Job Processing Time and Workforce Productivity's "Jobs" table. */
export interface JobTiming {
  job_id: string;
  reference: string;
  mode: string | null;
  created_at: string | null;
  completed_at: string | null;
  extraction_minutes: number | null;
  review_minutes: number | null;
  erp_submission_minutes: number | null;
}

export interface ProcessingTimeDashboard {
  /** Jobs completed in range - shown as "Total Completed Jobs". */
  total_jobs: number;
  avg_total_tat_minutes: number | null;
  avg_extraction_minutes: number | null;
  avg_review_minutes: number | null;
  avg_erp_submission_minutes: number | null;
  trend: DashboardTrendPoint[];
  by_job: JobTiming[];
}

/** Executive Dashboard - Data Accuracy page. Scoped to completed jobs only (see
 *  app/core/dashboard_metrics.py's own module docstring for why). */
export async function getAccuracyDashboard(
  tenantId: string,
  filters: DashboardFilters,
): Promise<AccuracyDashboard> {
  const response = await apiClient.get<AccuracyDashboard>(`/tenants/${tenantId}/dashboard/accuracy`, {
    params: dashboardParams(filters),
  });
  return response.data;
}

/** This tenant's own first-ever completed job's date, in YYYY-MM-DD - what the Executive
 *  Dashboard's "All time" quick filter actually means. Null when the tenant has none yet. */
export async function getEarliestCompletedJobDate(tenantId: string): Promise<string | null> {
  const response = await apiClient.get<{ date: string | null }>(
    `/tenants/${tenantId}/dashboard/earliest-completed-job`,
  );
  return response.data.date;
}

/** Executive Dashboard - Job Processing Time page. */
export async function getProcessingTimeDashboard(
  tenantId: string,
  filters: DashboardFilters,
): Promise<ProcessingTimeDashboard> {
  const response = await apiClient.get<ProcessingTimeDashboard>(`/tenants/${tenantId}/dashboard/processing-time`, {
    params: dashboardParams(filters),
  });
  return response.data;
}

export interface EmployeeReviewRow {
  user_id: string;
  name: string;
  jobs_reviewed: number;
  review_hours: number;
  avg_minutes_per_job: number | null;
}

export interface WorkforceDashboard {
  employee_requirement_fte: number | null;
  avg_review_minutes_per_job: number | null;
  /** Jobs completed in range - shown as "Total Completed Jobs". */
  total_jobs: number;
  human_review_hours: number;
  jobs_with_recorded_review: number;
  by_employee: EmployeeReviewRow[];
  by_job: JobTiming[];
}

/** Executive Dashboard - Workforce Productivity page. Only covers jobs with a real recorded
 *  "Approved and Proceed" timestamp - jobs_with_recorded_review says how many of total_jobs
 *  that is. */
export async function getWorkforceDashboard(
  tenantId: string,
  filters: DashboardFilters,
): Promise<WorkforceDashboard> {
  const response = await apiClient.get<WorkforceDashboard>(`/tenants/${tenantId}/dashboard/workforce`, {
    params: dashboardParams(filters),
  });
  return response.data;
}

export type TenantReportType = "monthly-usage" | "billing-summary" | "revenue-trend" | "outstanding-payments";

/** A tenant-scoped report row set, trailing 12 months (except outstanding-payments, which is
 *  every unpaid invoice regardless of month). Keys vary by report type - render generically
 *  off Object.keys(rows[0]), same pattern the SaaS Finance reports page already uses. */
export async function getTenantReport(
  tenantId: string,
  reportType: TenantReportType,
  month?: string,
): Promise<Record<string, string | number>[]> {
  const response = await apiClient.get<Record<string, string | number>[]>(
    `/tenants/${tenantId}/reports/${reportType}`,
    { params: { month: month || undefined } },
  );
  return response.data;
}

export async function exportTenantReport(
  tenantId: string,
  reportType: TenantReportType,
  format: "csv" | "xlsx",
  month?: string,
): Promise<void> {
  const response = await apiClient.get(`/tenants/${tenantId}/reports/${reportType}/export`, {
    params: { format, ...(month ? { month } : {}) },
    responseType: "blob",
  });
  const url = window.URL.createObjectURL(new Blob([response.data]));
  const link = document.createElement("a");
  link.href = url;
  const disposition = response.headers["content-disposition"] as string | undefined;
  const match = disposition?.match(/filename="(.+)"/);
  link.download = match?.[1] ?? `${reportType}.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}

export async function createTenant(payload: {
  name: string;
  region?: string;
  currency?: string;
  hq_city?: string;
  billing_state_code?: string;
  /** Transport modes this client is licensed for. Omit/empty = unrestricted. */
  allowed_modes?: string[];
  admin_full_name?: string;
  admin_email?: string;
  admin_password?: string;
}): Promise<Tenant> {
  const response = await apiClient.post<Tenant>("/tenants", payload);
  return response.data;
}
