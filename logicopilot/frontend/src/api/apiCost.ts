import apiClient from "./client";

export interface CustomerPages {
  tenant_id: string;
  tenant_name: string | null;
  pages_billed: number;
  original_pages: number;
  rerun_pages: number;
  classified_pages?: number;
  unclassified_pages?: number;
  total_jobs: number;
}

export interface CostRow {
  usage_date: string;
  project_id: string;
  project_name: string | null;
  cost_usd: number;
  cost_inr: number | null;
  usd_inr_rate: number | null;
  rate_source: string | null;
  input_tokens: number;
  output_tokens: number;
  requests: number;
  pages_billed: number;
  original_pages: number;
  rerun_pages: number;
  classified_pages: number;
  unclassified_pages: number;
  total_jobs: number;
  cost_per_page_usd: number | null;
  cost_per_page_inr: number | null;
  /** OpenAI money that went on our own tests: part of the cost, left out of the cost per page. */
  test_usd?: number;
  test_inr?: number | null;
  status: "provisional" | "final" | "failed";
  fetched_at: string | null;
  reconciled_at: string | null;
  customers?: CustomerPages[];
}

export interface TestSpend { id: string; usage_date: string; amount_usd: number; note: string; by_name: string }

export interface CostTotals {
  test_usd: number;
  test_inr: number;
  cost_usd: number;
  cost_inr: number;
  pages_billed: number;
  original_pages: number;
  rerun_pages: number;
  classified_pages: number;
  unclassified_pages: number;
  total_jobs: number;
  input_tokens: number;
  output_tokens: number;
  requests: number;
  cost_per_page_usd: number | null;
  cost_per_page_inr: number | null;
  provisional_days: number;
  failed_days: number;
}

export interface MonthRow extends CostTotals {
  month: string;
  days_recorded: number;
  customers: CustomerPages[];
}

export interface DayDetail {
  day: string;
  projects: CostRow[];
  runs: { kind: string; status: string; error: string | null; triggered_by: string | null; started_at: string; finished_at: string | null }[];
}

export async function getDaily(month: string) {
  const { data } = await apiClient.get<{ month: string; days: CostRow[]; totals: CostTotals }>("/api-cost/daily", { params: { month } });
  return data;
}

export async function getMonthly() {
  const { data } = await apiClient.get<{ months: MonthRow[] }>("/api-cost/monthly");
  return data;
}

export async function getDay(day: string) {
  const { data } = await apiClient.get<DayDetail>(`/api-cost/day/${day}`);
  return data;
}

export async function runDays(date_from: string, date_to?: string) {
  const { data } = await apiClient.post<{ started: boolean; days: number }>("/api-cost/run", { date_from, date_to: date_to || null });
  return data;
}

/** Fetch OpenAI's real cost for these days now (and save them as daily records). */
export async function live(date_from: string, date_to: string) {
  const { data } = await apiClient.post<{ date_from: string; date_to: string; days: CostRow[]; totals: CostTotals; test_spend: TestSpend[]; fetched_at: string }>(
    "/api-cost/live", { date_from, date_to }, { timeout: 120000 });
  return data;
}

export async function addTestSpend(usage_date: string, amount_usd: number, note: string) {
  await apiClient.post("/api-cost/test-spend", { usage_date, amount_usd, note });
}

export async function removeTestSpend(id: string) {
  await apiClient.delete(`/api-cost/test-spend/${id}`);
}

export interface CreditStatus {
  left_usd: number | null; days_left: number | null; since: string | null; usual_day_usd: number | null; today_usd: number;
  low_days: number; day_limit_usd: number | null; warn_above_usd: number | null; low: boolean; spike: boolean; read_at: string | null;
  entries: { id: string; kind: "balance" | "topup"; amount_usd: number; at: string; by_name: string }[];
}

export async function getCredit() {
  const { data } = await apiClient.get<CreditStatus>("/api-cost/balance");
  return data;
}

/** Notes what OpenAI shows, or what was paid there. No money moves. */
export async function addCredit(kind: "balance" | "topup", amount_usd: number) {
  const { data } = await apiClient.post<CreditStatus>("/api-cost/balance", { kind, amount_usd }, { timeout: 120000 });
  return data;
}

export async function saveCreditAlerts(low_days: number, day_limit_usd: number | null) {
  const { data } = await apiClient.put<CreditStatus>("/api-cost/balance/alerts", { low_days, day_limit_usd });
  return data;
}
