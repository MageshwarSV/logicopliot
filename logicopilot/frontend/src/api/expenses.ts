/** Finance > Expenses (16 Dec 2026): Cargora's own spending - see backend app/api/v1/expenses.py. */
import { apiClient } from "./client";

export type PaymentMode = "bank" | "card" | "upi" | "cash" | "other";
export const PAYMENT_MODES: { key: PaymentMode; label: string }[] = [
  { key: "bank", label: "Bank transfer" }, { key: "card", label: "Card" }, { key: "upi", label: "UPI" },
  { key: "cash", label: "Cash" }, { key: "other", label: "Other" },
];

export interface ExpenseCategory { id: string; name: string; kind: "salary" | "ai" | "ai_sit" | "other"; active: boolean }
export interface SalaryParts { gross: number; pf: number; esi: number; tds: number; pt: number; other: number; net: number }
export interface Expense {
  id: string; paid_on: string; month: string; category_id: string; category: string; payee: string; description: string;
  amount: number; gst_amount: number; total: number; payment_mode: PaymentMode; status: "paid" | "pending";
  source: "manual" | "recurring" | "ai" | "ai_sit" | "salary"; staff_id: string | null; staff: string; salary: SalaryParts | null;
  has_bill: boolean; bill_name: string; note: string; created_by: string;
}
export interface ExpensePage {
  total: number; page: number; page_size: number; from: string; to: string;
  summary: { spent: number; gst: number; count: number; pending: number }; rows: Expense[]; categories: ExpenseGroup[];
}
/** One category of the list: its paid expenses added up, and what is still to confirm. */
export interface ExpenseGroup { id: string; name: string; count: number; pending: number; amount: number; gst: number; pending_amount: number }
export interface ExpenseIn {
  paid_on: string; category_id: string; payee: string; description: string; amount: number; gst_amount: number;
  payment_mode: PaymentMode; note: string;
}
export interface Recurring {
  id: string; category_id: string; category: string; payee: string; description: string; amount: number; gst_amount: number;
  payment_mode: PaymentMode; day_of_month: number; start_month: string; every_months: number; next_month: string; active: boolean;
  next_due: string | null; payments_left: number | null; is_laptop: boolean; person: string;
}
export type DueWhen = "overdue" | "today" | "week" | "month" | "later";
export interface Due {
  recurring_id: string; month: string; due: string; days_left: number; when: DueWhen; payee: string; description: string; category: string;
  every_months: number; amount: number; gst_amount: number; total: number; is_laptop: boolean; person: string; payment_mode: PaymentMode;
}
export interface DueList { rows: Due[]; people: string[] }
export const REPEAT_EVERY: { months: number; label: string }[] = [
  { months: 1, label: "Monthly" }, { months: 3, label: "3 months" }, { months: 6, label: "6 months" },
  { months: 12, label: "1 year" }, { months: 36, label: "3 years" },
];
export type RecurringIn = Omit<Recurring, "id" | "category" | "next_month" | "next_due">;
export interface StaffRow {
  id: string; name: string; role_title: string; monthly_gross: number; joined_on: string | null; active: boolean; note: string;
  salary: (SalaryParts & { expense_id: string; paid_on: string; payment_mode: PaymentMode }) | null;
}
export interface StaffList { month: string; rows: StaffRow[]; summary: { staff: number; paid: number; gross: number; net: number } }
export interface StaffIn { name: string; role_title: string; monthly_gross: number; joined_on: string | null; active: boolean; note: string }
export interface SalaryIn {
  month: string; gross: number; pf: number; esi: number; tds: number; pt: number; other: number; paid_on: string;
  payment_mode: PaymentMode; note: string;
}
export interface PnlMonth { month: string; invoiced: number; invoiced_usage: number; invoiced_other: number; income_manual: number; collected: number; spent: number; profit: number; by_category: Record<string, number> }
export interface CustomerProfit { tenant_id: string; name: string; invoiced: number; ai_cost: number; pages: number; profit: number; margin: number | null }
export interface Report {
  from: string; to: string; months: PnlMonth[];
  totals: { invoiced: number; invoiced_usage: number; invoiced_other: number; usage_live?: number; income_manual: number; collected: number; spent: number; profit: number; gst_paid: number; margin: number | null };
  categories: { id: string; name: string; amount: number; count: number; share: number }[];
  runway: { cash: number | null; as_of: string | null; monthly_burn: number; burn_months: string[]; months: number | null };
  customers: CustomerProfit[]; category_names: Record<string, string>;
}

export async function listExpenses(p: { from: string; to: string; category?: string; status?: string; q?: string; page: number; pageSize: number }): Promise<ExpensePage> {
  const { data } = await apiClient.get<ExpensePage>("/expenses", {
    params: { from_month: p.from, to_month: p.to, category_id: p.category || undefined, status_: p.status || undefined,
              q: p.q || undefined, page: p.page, page_size: p.pageSize },
  });
  return data;
}
export async function addExpense(body: ExpenseIn): Promise<string> {
  const { data } = await apiClient.post<{ id: string }>("/expenses", body);
  return data.id;
}
export async function changeExpense(id: string, body: ExpenseIn): Promise<void> { await apiClient.patch(`/expenses/${id}`, body); }
export async function deleteExpense(id: string): Promise<void> { await apiClient.delete(`/expenses/${id}`); }
export async function markPaid(id: string, body: { paid_on?: string; amount?: number }): Promise<void> {
  await apiClient.post(`/expenses/${id}/paid`, body);
}
export async function uploadBill(id: string, file: File): Promise<void> {
  const form = new FormData();
  form.append("file", file);
  await apiClient.post(`/expenses/${id}/bill`, form);
}
export async function openBill(id: string): Promise<void> {
  const { data } = await apiClient.get<Blob>(`/expenses/${id}/bill`, { responseType: "blob" });
  window.open(URL.createObjectURL(data), "_blank", "noopener");
}

export async function listCategories(): Promise<ExpenseCategory[]> {
  const { data } = await apiClient.get<ExpenseCategory[]>("/expenses/categories/list");
  return data;
}
export async function addCategory(name: string): Promise<void> { await apiClient.post("/expenses/categories/list", { name, active: true }); }
export async function changeCategory(id: string, name: string, active: boolean): Promise<void> {
  await apiClient.patch(`/expenses/categories/list/${id}`, { name, active });
}

export async function listRecurring(): Promise<Recurring[]> {
  const { data } = await apiClient.get<Recurring[]>("/expenses/recurring/list");
  return data;
}
export async function saveRecurring(id: string | null, body: RecurringIn): Promise<void> {
  if (id) await apiClient.patch(`/expenses/recurring/list/${id}`, body);
  else await apiClient.post("/expenses/recurring/list", body);
}

export async function listDue(): Promise<DueList> {
  const { data } = await apiClient.get<DueList>("/expenses/due/list");
  return data;
}
export async function madePayment(body: { recurring_id: string; month: string; paid_on: string; amount: number; gst_amount: number }): Promise<void> {
  await apiClient.post("/expenses/due/made", body);
}

export async function listStaff(month: string): Promise<StaffList> {
  const { data } = await apiClient.get<StaffList>("/expenses/staff/list", { params: { month } });
  return data;
}
export async function saveStaff(id: string | null, body: StaffIn): Promise<void> {
  if (id) await apiClient.patch(`/expenses/staff/list/${id}`, body);
  else await apiClient.post("/expenses/staff/list", body);
}
export async function recordSalary(staffId: string, body: SalaryIn): Promise<void> {
  await apiClient.post(`/expenses/staff/list/${staffId}/salary`, body);
}

export async function getReport(from: string, to: string): Promise<Report> {
  const { data } = await apiClient.get<Report>("/expenses/report/pnl", { params: { from_month: from, to_month: to } });
  return data;
}
export async function setCash(amount: number, asOf: string): Promise<void> {
  await apiClient.put("/expenses/report/cash", { amount, as_of: asOf });
}
export async function exportExcel(from: string, to: string): Promise<void> {
  const { data, headers } = await apiClient.get<Blob>("/expenses/report/export", {
    responseType: "blob", params: { from_month: from, to_month: to },
  });
  const match = /filename="?([^"]+)"?/.exec(String(headers["content-disposition"] ?? ""));
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? "cargora-expenses.xlsx";
  a.click();
  URL.revokeObjectURL(url);
}

// One-off income typed in by Finance (22 Dec 2026) - any customer, counted on the day received.
export interface Income {
  id: string; received_on: string; customer: string; description: string; amount: number; gst_amount: number;
  total: number; payment_mode: PaymentMode; note: string; created_by: string;
}
export type IncomeIn = Pick<Income, "received_on" | "customer" | "description" | "amount" | "gst_amount" | "payment_mode" | "note">;
export interface IncomeList { from: string; to: string; rows: Income[]; summary: { count: number; amount: number; gst: number; total: number } }
export async function listIncome(from: string, to: string): Promise<IncomeList> {
  const { data } = await apiClient.get<IncomeList>("/expenses/income/list", { params: { from_month: from, to_month: to } });
  return data;
}
export async function saveIncome(id: string | null, body: IncomeIn): Promise<void> {
  if (id) await apiClient.patch(`/expenses/income/list/${id}`, body);
  else await apiClient.post("/expenses/income/list", body);
}
export async function deleteIncome(id: string): Promise<void> { await apiClient.delete(`/expenses/income/list/${id}`); }
