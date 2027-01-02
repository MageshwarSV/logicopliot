import { apiClient } from "./client";

/** Production Support (backend: api/v1/support.py). */
export interface SupportOverview {
  date_from: string;
  date_to: string;
  /** Every active customer, for the Dashboard's customer filter (22 Dec 2026). */
  customers?: { id: string; name: string }[];
  tiles: {
    total_jobs: number;
    pages: number;
    avg_pages: number | null;
    attachments: number;
    submitted: number;
    submitted_pct: number | null;
    auto_submitted: number;
    manual_submitted: number;
    auto_submitted_pct: number | null;
    manual_submitted_pct: number | null;
    auto_in_progress: number;
    manual_in_review: number;
    failed: number;
    failed_pct: number | null;
    delayed: number;
    delayed_pct: number | null;
    /** Copies of a job Cargora already has - not in any figure above. */
    duplicate_jobs: number;
    duplicate_archived: number;
    duplicate_waiting: number;
  };
  pipeline: { key: string; label: string; count: number }[];
  volume: { day: string; jobs: number; pages: number }[];
  attention: { key: string; label: string; count: number }[];
  attention_window_days: number;
  activity: SupportActivity[];
}

export type IssueTab = "all" | "extraction" | "erp" | "other";

export interface SupportIssue {
  job_id: string;
  reference: string;
  client: string;
  type: string;
  template: string;
  kind: "erp_failed" | "erp_slow" | "extraction_failed" | "extraction_slow" | "missing_documents";
  tenant_id: string;
  tab: Exclude<IssueTab, "all">;
  stage: string;
  pages: number;
  reason: string;
  since: string | null;
  age_minutes: number | null;
  can_retry_erp: boolean;
  /** Self-healing level 2: the kind of ERP failure and what to do. */
  failure_code?: string | null;
  failure_label?: string | null;
  failure_fix?: string | null;
  auto_retry?: boolean;
  can_retry_extraction: boolean;
  handled: boolean;
  handled_note: string | null;
  created_at: string | null;
  /** First time it was sent to the ERP - retries keep it. */
  first_erp_at: string | null;
  last_erp_at: string | null;
  since_first_erp_minutes: number | null;
}

export interface SupportIssues {
  counts: Record<IssueTab, number>;
  items: SupportIssue[];
}

export async function getOverview(date_from: string, date_to: string, tenant_id?: string): Promise<SupportOverview> {
  const { data } = await apiClient.get<SupportOverview>("/support/overview", { params: { date_from, date_to, tenant_id: tenant_id || undefined } });
  return data;
}

export async function getIssues(tab: IssueTab = "all", includeHandled = false, tenant_id?: string): Promise<SupportIssues> {
  const { data } = await apiClient.get<SupportIssues>("/support/issues", { params: { tab, include_handled: includeHandled, tenant_id: tenant_id || undefined } });
  return data;
}

export async function markHandled(jobId: string, text: string): Promise<void> {
  await apiClient.post(`/support/issues/${jobId}/handled`, { text });
}

export interface SupportActivity {
  id: string;
  kind: "note" | "customer_call" | "handled" | "retry_erp" | "retry_extraction" | "alert" | "auto_recover" | "auto_retry" | "fixed_job";
  text: string;
  at: string;
  by: string | null;
  client: string | null;
  job_id: string | null;
  reference: string | null;
}

export async function getActivity(params: { limit?: number; kind?: string; job_id?: string } = {}): Promise<SupportActivity[]> {
  const { data } = await apiClient.get<{ items: SupportActivity[] }>("/support/activity", { params });
  return data.items;
}

export async function addActivity(body: { kind: "note" | "customer_call"; text: string; tenant_id?: string | null; job_id?: string | null }): Promise<SupportActivity> {
  const { data } = await apiClient.post<SupportActivity>("/support/activity", body);
  return data;
}

export interface HealthBox { key: string; label: string; status: "ok" | "warn" | "down" | "unknown"; detail: string }
export interface SupportHealth {
  status: HealthBox["status"];
  components: HealthBox[];
  queues: { name: string; label: string; waiting: number; running: number; oldest_wait_seconds: number | null; stale: boolean }[];
  servers: { host: string; role: string; seen_seconds_ago: number; mail_workers?: number; extract_workers?: number; erp_workers?: number }[];
  checked_at: string;
}

export async function getHealth(): Promise<SupportHealth> {
  const { data } = await apiClient.get<SupportHealth>("/support/health");
  return data;
}

export interface StagePerf { key: string; label: string; sla: number; measured: number; avg: number | null; p90: number | null; over_sla: number; ok: boolean }
export interface SupportPerformance {
  stages: StagePerf[];
  delayed: { job_id: string; reference: string; client: string; created_at: string; stages: { stage: string; minutes: number; sla: number }[] }[];
  delayed_count: number;
  jobs: number;
  note: string;
}

export async function getPerformance(date_from: string, date_to: string, tenant_id?: string): Promise<SupportPerformance> {
  const { data } = await apiClient.get<SupportPerformance>("/support/performance", { params: { date_from, date_to, tenant_id: tenant_id || undefined } });
  return data;
}

export interface MonitoredJob {
  job_id: string; reference: string; client: string; type: string; template: string;
  stage: string; stage_label: string; pages: number; created_at: string;
  timings: Record<"email_to_ai" | "queue_wait" | "extraction" | "erp", number | null>;
  delayed: boolean;
  user: string | null;
  user_how: string | null;
  auto: boolean;
  /** Duplicate jobs only: the first job it copies, and whether it is archived. */
  duplicate_of: string | null;
  duplicate_of_id: string | null;
  archived: boolean;
  archived_note: string | null;
}
export interface SupportJobs {
  total: number;
  items: MonitoredJob[];
  stages: { key: string; label: string }[];
  views: { key: string; label: string }[];
  customers: { id: string; name: string }[];
}

export async function getJobs(params: { date_from: string; date_to: string; tenant_id?: string; stage?: string; view?: string; q?: string; limit?: number }): Promise<SupportJobs> {
  const { data } = await apiClient.get<SupportJobs>("/support/jobs", { params });
  return data;
}

export interface CustomerRow { tenant_id: string; name: string; jobs: number; submitted: number; failed: number; in_progress: number; last_job_at: string | null; open_issues: number }

export async function getCustomers(date_from: string, date_to: string): Promise<CustomerRow[]> {
  const { data } = await apiClient.get<{ items: CustomerRow[] }>("/support/customers", { params: { date_from, date_to } });
  return data.items;
}

export interface ManagerMail { mode: "off" | "test" | "on"; cc: string[] }

export interface SupportSettings {
  sla: Record<string, number>;
  alert_emails: string[];
  defaults: Record<string, number>;
  labels: Record<string, string>;
  email_configured: boolean;
  /** Self-healing level 1: the customers the stuck-job watchdog acts for. */
  auto_recover_tenants: string[];
  /** Self-healing level 2: customers whose temporary ERP failures retry by themselves. */
  auto_retry_tenants: string[];
  /** Duplicate jobs whose first job is fine are archived by themselves. */
  auto_archive_duplicates: boolean;
  /** Customers whose mail-made jobs without an invoice / waybill / packing list are archived, not kept under Missing Documents. */
  archive_missing_docs_tenants: string[];
  /** Alert mails to a customer's own managers ("Looks after"), per customer id. A customer not here is off. */
  manager_mail: Record<string, ManagerMail>;
  customers: { id: string; name: string }[];
}

export async function getSettings(): Promise<SupportSettings> {
  const { data } = await apiClient.get<SupportSettings>("/support/settings");
  return data;
}

export async function saveSettings(body: { sla?: Record<string, number>; alert_emails?: string[]; auto_recover_tenants?: string[]; auto_retry_tenants?: string[]; auto_archive_duplicates?: boolean; archive_missing_docs_tenants?: string[]; manager_mail?: Record<string, ManagerMail> }): Promise<SupportSettings> {
  const { data } = await apiClient.put<SupportSettings>("/support/settings", body);
  return data;
}

export async function testAlert(): Promise<{ sent_to: string[] }> {
  const { data } = await apiClient.post<{ sent_to: string[] }>("/support/alerts/test");
  return data;
}

/** An archived duplicate job back on the customer's Jobs lists (still flagged). */
export async function restoreDuplicate(jobId: string): Promise<void> {
  await apiClient.post(`/support/jobs/${jobId}/restore`);
}

/** Archive every flagged duplicate job whose first job is fine; the rest stay for a person. */
export async function archiveWaitingDuplicates(): Promise<{ archived: number; references: string[]; left: { reference: string; why: string }[] }> {
  const { data } = await apiClient.post("/support/duplicates/archive-waiting");
  return data;
}

/** Retry = the job's own existing endpoints; the server allows Support only on a failed job. */
export async function retryErp(jobId: string): Promise<void> {
  await apiClient.post(`/jobs/${jobId}/gk2/approve`);
}

export async function retryExtraction(jobId: string): Promise<void> {
  await apiClient.post(`/jobs/${jobId}/extract`);
}

export interface FailureCount { code: string; label: string; temporary: boolean; fix: string; count: number }

/** Self-healing level 2: ERP failures per kind in the last `days` days, most first. */
export async function getFailureCodes(days = 7, tenant_id?: string): Promise<FailureCount[]> {
  const { data } = await apiClient.get<{ items: FailureCount[] }>("/support/failure-codes", { params: { days, tenant_id: tenant_id || undefined } });
  return data.items;
}

/** The Dashboard's Mail intake card (18 Dec 2026): last poll cycle, today's mails that did not
 *  become a job, mails waiting to be routed, duplicates held. */
export interface MailIntake {
  status: "ok" | "warn" | "down";
  last_cycle_at: string | null;
  last_cycle_stale: boolean;
  mailboxes_total: number;
  mailboxes_ok: number;
  mailbox_errors: string[];
  today_received: number;
  today_jobs: number;
  today_not_jobs: { key: string; label: string; count: number }[];
  recent_problems: { at: string | null; sender: string; subject: string; reason: string; note: string }[];
  waiting_route: number;
  waiting_route_since: string | null;
  held_duplicates: number;
  held_duplicates_since: string | null;
}

export async function getMailIntake(): Promise<MailIntake> {
  const { data } = await apiClient.get<MailIntake>("/support/mail-intake");
  return data;
}

export interface WrongMailTest {
  entry: string; days: number; would_stop: number; sent_on: number;
  real_jobs: { reference: string; subject: string }[]; examples: { reference: string; subject: string }[];
}
export interface WrongMailInfo {
  sender: string; subject: string; domain: string; mailbox: string | null; rule: string; suggestion: WrongMailTest | null;
}

/** The mail behind a job and the safest words to stop similar mails with. Read-only. */
export async function getWrongMail(jobId: string): Promise<WrongMailInfo> {
  const { data } = await apiClient.get<WrongMailInfo>(`/support/jobs/${jobId}/wrong-mail`);
  return data;
}

/** What these words would have stopped in the mailbox's last 30 days. Read-only. */
export async function testWrongMail(jobId: string, entry: string): Promise<WrongMailTest> {
  const { data } = await apiClient.post<WrongMailTest>(`/support/jobs/${jobId}/wrong-mail/test`, { entry });
  return data;
}

/** Archive the job as a wrong mail and, with `entry`, make its customer mailbox ignore similar mails. */
export async function markWrongMail(jobId: string, entry: string | null): Promise<{ mailbox: string | null; entry: string | null }> {
  const { data } = await apiClient.post(`/support/jobs/${jobId}/wrong-mail`, { entry });
  return data;
}
