/** Finance > Expenses (16 Dec 2026): Cargora's own money going out, next to the invoices coming in.
 *  Renamed Income & Expense on 22 Dec 2026.
 *  Tabs: Overview (income and expense for a period at a glance) / Income (one-off income typed in, any customer) / Expenses (entry + bill, categories) / Repeating (rent, servers, subscriptions - added each month as
 *  pending) / Salaries (staff, a month's pay with deductions) / Reports (P&L by month, by category, runway,
 *  profit per customer, Excel for the CA). The AI cost is added by itself each month. Counted on the paid date. */
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ArrowRight, BarChart3, HandCoins, Bot, CalendarClock, CheckCircle2, Download, FileText, LayoutDashboard, Landmark, Paperclip, Pencil,
  Plus, Receipt, Repeat, Tags, Trash2, TrendingUp, Users, Wallet,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import { Modal } from "../../components/ui/Modal";
import { Toggle } from "../../components/ui/Toggle";
import { Pagination } from "../../components/ui/Pagination";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/expenses";
import { apiError } from "../../api/onboardingTemplate";
import { formatInr, monthLabel } from "./financeFormat";

type Notify = { onError: (s: string) => void; onInfo: (s: string) => void };
const today = () => new Date().toISOString().slice(0, 10);
const thisMonth = () => today().slice(0, 7);
const addMonths = (m: string, n: number) => {
  const [y, mm] = m.split("-").map(Number);
  const d = new Date(y, mm - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};
const day = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
const modeLabel = (m: string) => api.PAYMENT_MODES.find((x) => x.key === m)?.label ?? m;
const SOURCE: Record<string, { label: string; tone: Tone }> = {
  manual: { label: "Entered", tone: "slate" }, recurring: { label: "Repeating", tone: "brand" },
  ai: { label: "AI cost (auto)", tone: "violet" }, salary: { label: "Salary", tone: "accent" },
};

const TABS = [
  { key: "overview", label: "Overview", icon: <LayoutDashboard className="h-4 w-4" /> },
  { key: "income", label: "Income", icon: <HandCoins className="h-4 w-4" /> },
  { key: "expenses", label: "Expenses", icon: <Receipt className="h-4 w-4" /> },
  { key: "repeating", label: "Repeating", icon: <Repeat className="h-4 w-4" /> },
  { key: "salaries", label: "Salaries", icon: <Users className="h-4 w-4" /> },
  { key: "reports", label: "Reports", icon: <BarChart3 className="h-4 w-4" /> },
];

export function SaasFinanceExpensesPage() {
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.key === params.get("tab")) ? params.get("tab")! : "overview";
  const adding = params.get("add") === "1";
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [categories, setCategories] = useState<api.ExpenseCategory[]>([]);
  const onError = useCallback((s: string) => { setError(s); if (s) setInfo(""); }, []);
  const onInfo = useCallback((s: string) => { setInfo(s); setError(""); }, []);
  const loadCategories = useCallback(() => {
    api.listCategories().then(setCategories).catch((e) => onError(apiError(e, "Could not load the categories.")));
  }, [onError]);
  useEffect(() => { loadCategories(); }, [loadCategories]);

  return (
    <AppShell title="Income & Expense" icon={<Wallet className="h-6 w-6" />}
      subtitle="Cargora's income - invoices and other income - against its own spending: salaries, AI, servers, rent and the rest.">
      <div className="flex flex-col gap-5">
        <Tabs items={TABS} value={tab} onChange={(k) => { setParams({ tab: k }, { replace: true }); setError(""); setInfo(""); }} />
        {error && <Alert>{error}</Alert>}
        {info && <Card className="border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">{info}</Card>}
        {tab === "overview" && <OverviewTab onError={onError} go={(k, add) => { setParams(add ? { tab: k, add: "1" } : { tab: k }); setError(""); setInfo(""); }} />}
        {tab === "income" && <IncomeTab onError={onError} onInfo={onInfo}
          startAdding={adding} onStarted={() => setParams({ tab: "income" }, { replace: true })} />}
        {tab === "expenses" && <ExpensesTab categories={categories} reloadCategories={loadCategories} onError={onError} onInfo={onInfo}
          startAdding={adding} onStarted={() => setParams({ tab: "expenses" }, { replace: true })} />}
        {tab === "repeating" && <RepeatingTab categories={categories} onError={onError} onInfo={onInfo} />}
        {tab === "salaries" && <SalariesTab onError={onError} onInfo={onInfo} />}
        {tab === "reports" && <ReportsTab onError={onError} onInfo={onInfo} />}
      </div>
    </AppShell>
  );
}

// --- Overview ------------------------------------------------------------------------------------------------

const fyStart = (m: string) => { const [y, mm] = m.split("-").map(Number); return `${mm >= 4 ? y : y - 1}-04`; };
const PERIODS = [
  { key: "this", label: "This month" }, { key: "last", label: "Last month" }, { key: "3", label: "Last 3 months" },
  { key: "6", label: "Last 6 months" }, { key: "fy", label: "This financial year" }, { key: "custom", label: "Custom" },
];
function periodRange(key: string): [string, string] {
  const now = thisMonth();
  if (key === "last") return [addMonths(now, -1), addMonths(now, -1)];
  if (key === "3") return [addMonths(now, -2), now];
  if (key === "6") return [addMonths(now, -5), now];
  if (key === "fy") return [fyStart(now), now];
  return [now, now];
}
const monthEnd = (m: string) => { const [y, mm] = m.split("-").map(Number); return `${m}-${String(new Date(y, mm, 0).getDate()).padStart(2, "0")}`; };
const money = (n: number) => (n < 0 ? `-${formatInr(-n)}` : formatInr(n));
const shortDay = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });

function OverviewTab({ onError, go }: { onError: (s: string) => void; go: (tab: string, add?: boolean) => void }) {
  const [period, setPeriod] = useState("this");
  const [custom, setCustom] = useState<[string, string]>([thisMonth(), thisMonth()]);
  const [from, to] = period === "custom" ? custom : periodRange(period);
  const [data, setData] = useState<api.Report | null>(null);
  const [latest, setLatest] = useState<api.Expense[]>([]);
  useEffect(() => {
    api.getReport(from, to).then(setData).catch((e) => onError(apiError(e, "Could not load the figures.")));
    api.listExpenses({ from, to, status: "paid", page: 1, pageSize: 10 }).then((p) => setLatest(p.rows))
      .catch((e) => onError(apiError(e, "Could not load the latest expenses.")));
  }, [from, to, onError]);
  const t = data?.totals;
  const live = t?.usage_live ?? 0;                     // this month so far - no invoice until the month ends
  const usage = (t?.invoiced_usage ?? 0) + live;
  const income = (t?.invoiced ?? 0) + live;
  const other = (t?.invoiced_other ?? 0) + (t?.income_manual ?? 0);
  const net = income - (t?.spent ?? 0);
  const usageShare = income ? Math.round((usage * 100) / income) : 0;
  const maxCat = Math.max(1, ...(data?.categories ?? []).map((c) => c.amount));
  const label = `${day(`${from}-01`)} – ${day(monthEnd(to))}`;

  const spent = t?.spent ?? 0;
  const flow = income + spent;
  const PERIOD_LABEL = PERIODS.find((p) => p.key === period)?.label;
  const Figure = ({ icon, label: l, value, note, tone, onClick }: {
    icon: ReactNode; label: string; value: string; note: ReactNode; tone: "brand" | "cyan" | "accent" | "ink"; onClick?: () => void;
  }) => {
    const chip = { brand: "bg-brand-50 text-brand-600", cyan: "bg-cyan-50 text-cyan-600", accent: "bg-accent-50 text-accent-600", ink: "bg-slate-100 text-ink" }[tone];
    const bar = { brand: "bg-brand-600", cyan: "bg-cyan-500", accent: "bg-accent-500", ink: "bg-ink" }[tone];
    return (
      <Card className={`relative overflow-hidden px-5 py-4 ${onClick ? "cursor-pointer transition hover:-translate-y-0.5 hover:shadow-md" : ""}`} onClick={onClick}>
        <span className={`absolute inset-x-0 top-0 h-1 ${bar}`} aria-hidden />
        <div className="flex items-center gap-3">
          <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${chip}`}>{icon}</span>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{l}</p>
        </div>
        <p className="mt-3 text-2xl font-bold tabular-nums text-ink">{value}</p>
        <div className="mt-1 text-xs text-slate-500">{note}</div>
      </Card>
    );
  };

  return (
    <>
      <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <Tabs items={PERIODS} value={period} onChange={setPeriod} />
          {period === "custom" && (
            <div className="flex items-end gap-2">
              <div className="w-36"><Input label="From" type="month" value={custom[0]} max={custom[1]}
                onChange={(e) => setCustom([e.target.value || custom[0], custom[1]])} /></div>
              <div className="w-36"><Input label="To" type="month" value={custom[1]} min={custom[0]}
                onChange={(e) => setCustom([custom[0], e.target.value || custom[1]])} /></div>
            </div>
          )}
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => go("income", true)}><HandCoins className="h-4 w-4" /> Add income</Button>
          <Button onClick={() => go("expenses", true)}><Plus className="h-4 w-4" /> Add expense</Button>
        </div>
      </Card>

      <div className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-ink via-brand-900 to-brand-700 px-6 py-6 text-white shadow-lg shadow-brand-900/20">
        <span className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-cyan-500/20 blur-3xl" aria-hidden />
        <span className="pointer-events-none absolute -bottom-20 left-1/3 h-48 w-48 rounded-full bg-accent-500/15 blur-3xl" aria-hidden />
        <div className="relative flex flex-wrap items-end justify-between gap-6">
          <div>
            <p className="text-sm text-brand-100">{PERIOD_LABEL} · {label}</p>
            <p className="mt-1 text-xs font-semibold uppercase tracking-widest text-cyan-300">Net - income minus expense</p>
            <p className="mt-1 text-4xl font-bold tabular-nums">{money(net)}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
              {t?.margin != null && income > 0 && (
                <span className={`rounded-full px-2.5 py-1 font-semibold ${net >= 0 ? "bg-sun-500 text-ink" : "bg-rose-500 text-white"}`}>
                  {Math.round((net * 100) / income)}% margin</span>)}
              {live > 0 && <span className="rounded-full bg-white/10 px-2.5 py-1 text-brand-100">Includes {formatInr(live)} this month so far, not invoiced yet</span>}
              <span className="text-brand-200">Before GST</span>
            </div>
          </div>
          <div className="w-full max-w-md">
            <div className="flex justify-between text-sm">
              <span><span className="mr-2 inline-block h-2.5 w-2.5 rounded-full bg-cyan-400" />Income <b className="tabular-nums">{formatInr(income)}</b></span>
              <span><span className="mr-2 inline-block h-2.5 w-2.5 rounded-full bg-accent-500" />Expense <b className="tabular-nums">{formatInr(spent)}</b></span>
            </div>
            <div className="mt-2 flex h-3 overflow-hidden rounded-full bg-white/10">
              <div className="h-full bg-cyan-400" style={{ width: `${flow ? (income * 100) / flow : 0}%` }} />
              <div className="h-full bg-accent-500" style={{ width: `${flow ? (spent * 100) / flow : 0}%` }} />
            </div>
            <p className="mt-2 text-xs text-brand-200">Collected (with GST): {formatInr(t?.collected ?? 0)}</p>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Figure tone="brand" icon={<FileText className="h-4 w-4" />} label="Usage income" value={formatInr(usage)}
          note={live > 0 ? `${formatInr(live)} this month, not invoiced yet` : "Monthly usage bills"} />
        <Figure tone="cyan" icon={<HandCoins className="h-4 w-4" />} label="Other income" value={formatInr(other)} onClick={() => go("income")}
          note={<span className="inline-flex items-center gap-1">{(t?.income_manual ?? 0) > 0 ? `Added ${formatInr(t!.income_manual)} · invoices ${formatInr(t?.invoiced_other ?? 0)}` : "Manual invoices + added income"} <ArrowRight className="h-3 w-3" /></span>} />
        <Figure tone="ink" icon={<TrendingUp className="h-4 w-4" />} label="Total income" value={formatInr(income)}
          note={income ? `${usageShare}% from usage` : "Before GST"} />
        <Figure tone="accent" icon={<Wallet className="h-4 w-4" />} label="Total expense" value={formatInr(spent)} onClick={() => go("expenses")}
          note={<span className="inline-flex items-center gap-1">{data?.categories.length ?? 0} types · before GST <ArrowRight className="h-3 w-3" /></span>} />
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Card className="px-5 py-4">
          <SectionHeading icon={<Tags className="h-5 w-5" />} title="Expense by type"
            actions={<Button size="sm" variant="secondary" onClick={() => go("reports")}>View all</Button>} />
          <div className="grid gap-4">
            {(data?.categories ?? []).map((c, i) => (
              <div key={c.id} className="flex items-center gap-3">
                <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-xs font-bold ${i === 0 ? "bg-accent-500 text-white" : "bg-accent-50 text-accent-700"}`}>{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-3 text-sm">
                    <span className="truncate"><span className="font-semibold text-ink">{c.name}</span>
                      <span className="text-slate-500"> · {c.count} {c.count === 1 ? "entry" : "entries"} · {c.share}%</span></span>
                    <span className="font-semibold tabular-nums text-ink">{formatInr(c.amount)}</span>
                  </div>
                  <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100">
                    <div className="h-full rounded-full bg-gradient-to-r from-accent-500 to-sun-500" style={{ width: `${(c.amount / maxCat) * 100}%` }} />
                  </div>
                </div>
              </div>))}
            {!data?.categories.length && <p className="text-sm text-slate-500">No expenses in this period.</p>}
          </div>
        </Card>
        <Card className="px-5 py-4">
          <SectionHeading icon={<Receipt className="h-5 w-5" />} title="Latest expenses"
            actions={<span className="text-xs text-slate-500">Last 10 in period</span>} />
          <div className="divide-y divide-slate-100">
            {latest.map((r) => (
              <div key={r.id} className="flex items-center gap-3 py-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-50 text-sm font-bold text-brand-700">
                  {(r.payee || r.category).trim().charAt(0).toUpperCase()}</span>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold text-ink" title={r.payee || r.category}>{r.payee || r.category}</p>
                  <p className="truncate text-xs text-slate-500" title={r.description}>
                    {shortDay(r.paid_on)} · {r.category}{r.description ? ` · ${r.description}` : ""}</p>
                </div>
                <span className="shrink-0 font-semibold tabular-nums text-accent-700">-{formatInr(r.total)}</span>
              </div>))}
            {!latest.length && <p className="py-3 text-sm text-slate-500">No paid expenses in this period.</p>}
          </div>
          {latest.length > 0 && <Button size="sm" variant="ghost" className="mt-2" onClick={() => go("expenses")}>All expenses <ArrowRight className="h-4 w-4" /></Button>}
        </Card>
      </div>
    </>
  );
}

// --- Income (one-off, typed in) -------------------------------------------------------------------------------

type IncomeDraft = api.IncomeIn & { id: string | null };
const emptyIncome = (): IncomeDraft => ({ id: null, received_on: today(), customer: "", description: "", amount: 0, gst_amount: 0, payment_mode: "bank", note: "" });

function IncomeTab({ onError, onInfo, startAdding = false, onStarted }: Notify & { startAdding?: boolean; onStarted?: () => void }) {
  const [from, setFrom] = useState(thisMonth());
  const [to, setTo] = useState(thisMonth());
  const [data, setData] = useState<api.IncomeList | null>(null);
  const [draft, setDraft] = useState<IncomeDraft | null>(null);
  const load = useCallback(() => {
    api.listIncome(from, to).then(setData).catch((e) => onError(apiError(e, "Could not load the income.")));
  }, [from, to, onError]);
  useEffect(() => { load(); }, [load]);
  // Opened from the Overview: open the form ONCE - re-running it on every render reset what was typed (the date).
  const opened = useRef(false);
  useEffect(() => {
    if (!startAdding) { opened.current = false; return; }
    if (opened.current) return;
    opened.current = true;
    setDraft(emptyIncome());
    onStarted?.();
  }, [startAdding, onStarted]);

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!draft) return;
    try {
      const { id, ...body } = draft;
      await api.saveIncome(id, body);
      onInfo(`Saved: ${draft.customer} - ${formatInr(draft.amount + draft.gst_amount)}.`);
      setDraft(null); load();
    } catch (e) { onError(apiError(e, "Could not save the income.")); }
  };
  const columns: Column<api.Income>[] = [
    { header: "Received on", render: (r) => <span className="whitespace-nowrap text-sm text-slate-700">{day(r.received_on)}</span> },
    { header: "Customer / description", render: (r) => (
      <div className="max-w-80"><p className="truncate font-medium text-ink" title={r.customer}>{r.customer}</p>
        <p className="truncate text-xs text-slate-500" title={r.description}>{r.description}</p></div>) },
    { header: "Amount", className: "text-right tabular-nums", render: (r) => formatInr(r.amount) },
    { header: "GST", className: "text-right tabular-nums", render: (r) => r.gst_amount ? formatInr(r.gst_amount) : <span className="text-slate-300">—</span> },
    { header: "Total", className: "text-right tabular-nums", render: (r) => <span className="font-semibold text-emerald-700">{formatInr(r.total)}</span> },
    { header: "Received by", render: (r) => <span className="text-sm text-slate-600">{modeLabel(r.payment_mode)}</span> },
    { header: "", render: (r) => (
      <div className="flex justify-end gap-1">
        <Button size="sm" variant="secondary" title="Change" onClick={() => setDraft({ id: r.id, received_on: r.received_on, customer: r.customer,
          description: r.description, amount: r.amount, gst_amount: r.gst_amount, payment_mode: r.payment_mode, note: r.note })}><Pencil className="h-4 w-4" /></Button>
        <Button size="sm" variant="secondary" title="Remove" onClick={() => {
          if (window.confirm(`Remove ${r.customer} - ${formatInr(r.total)}?`))
            api.deleteIncome(r.id).then(() => { onInfo("Removed."); load(); }).catch((e) => onError(apiError(e, "Could not remove.")));
        }}><Trash2 className="h-4 w-4" /></Button>
      </div>) },
  ];
  const sm = data?.summary;
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
        <StatCard tinted tone="emerald" icon={<HandCoins className="h-5 w-5" />} label="Income (before GST)" value={formatInr(sm?.amount ?? 0)}
          valueCaption={from === to ? monthLabel(from) : `${monthLabel(from)} – ${monthLabel(to)}`} />
        <StatCard tinted tone="violet" icon={<Landmark className="h-5 w-5" />} label="GST received" value={formatInr(sm?.gst ?? 0)} />
        <StatCard tinted tone="brand" icon={<Receipt className="h-5 w-5" />} label="Entries" value={sm?.count ?? 0} />
      </div>
      <FilterBar>
        <div className="w-40"><Input label="From month" type="month" value={from} onChange={(e) => setFrom(e.target.value || thisMonth())} /></div>
        <div className="w-40"><Input label="To month" type="month" value={to} min={from} onChange={(e) => setTo(e.target.value || thisMonth())} /></div>
      </FilterBar>
      <Card className="px-5 py-4">
        <SectionHeading icon={<HandCoins className="h-5 w-5" />} title={`Other income (${sm?.count ?? 0})`}
          actions={<Button size="sm" onClick={() => setDraft(emptyIncome())}><Plus className="h-4 w-4" /> Add income</Button>} />
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id} emptyMessage="No income added in these months." />
      </Card>
      <InfoNote>
        For one-off income from any customer - a Cargora customer or not - that is not on a usage or manual invoice.
        It counts as income on the day it was received, in the Overview, Reports and the Excel for the CA.
      </InfoNote>

      <Modal open={draft !== null} onClose={() => setDraft(null)} title={draft?.id ? "Change income" : "Add income"} maxWidth="max-w-xl">
        {draft && (
          <form className="grid gap-4" onSubmit={save}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Input label="Received on" type="date" required value={draft.received_on} onChange={(e) => setDraft({ ...draft, received_on: e.target.value })} />
              <Select label="Received by" value={draft.payment_mode} onChange={(e) => setDraft({ ...draft, payment_mode: e.target.value as api.PaymentMode })}>
                {api.PAYMENT_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
              </Select>
            </div>
            <Input label="Customer" required value={draft.customer} placeholder="Type the customer's name"
              onChange={(e) => setDraft({ ...draft, customer: e.target.value })} />
            <Input label="Description" value={draft.description} placeholder="What it was for"
              onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            <div className="grid gap-4 sm:grid-cols-2">
              <Input label="Amount before GST (₹)" type="number" step="0.01" min="0.01" required value={draft.amount || ""}
                onChange={(e) => setDraft({ ...draft, amount: Number(e.target.value) || 0 })} />
              <Input label="GST (₹)" type="number" step="0.01" min="0" value={draft.gst_amount || ""}
                onChange={(e) => setDraft({ ...draft, gst_amount: Number(e.target.value) || 0 })} />
            </div>
            <Input label="Note" value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} />
            <p className="text-sm text-slate-600">Total received: <span className="font-semibold text-ink">{formatInr(draft.amount + draft.gst_amount)}</span></p>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setDraft(null)}>Cancel</Button>
              <Button type="submit">Save</Button>
            </div>
          </form>
        )}
      </Modal>
    </>
  );
}

// --- Expenses ------------------------------------------------------------------------------------------------

type Draft = api.ExpenseIn & { id: string | null };
const emptyDraft = (cat = ""): Draft => ({
  id: null, paid_on: today(), category_id: cat, payee: "", description: "", amount: 0, gst_amount: 0, payment_mode: "bank", note: "",
});

function ExpensesTab({ categories, reloadCategories, onError, onInfo, startAdding = false, onStarted }: Notify & {
  categories: api.ExpenseCategory[]; reloadCategories: () => void; startAdding?: boolean; onStarted?: () => void;
}) {
  const [from, setFrom] = useState(thisMonth());
  const [to, setTo] = useState(thisMonth());
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [per, setPer] = useState(50);
  const [data, setData] = useState<api.ExpensePage | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [bill, setBill] = useState<File | null>(null);
  const [cats, setCats] = useState(false);
  const fileFor = useRef<string>("");
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.listExpenses({ from, to, category, status, q, page, pageSize: per })
      .then(setData).catch((e) => onError(apiError(e, "Could not load the expenses.")));
  }, [from, to, category, status, q, page, per, onError]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const t = window.setTimeout(() => { setQ(typed); setPage(1); }, 400); return () => window.clearTimeout(t); }, [typed]);
  useEffect(() => { setPage(1); }, [from, to, category, status, per]);

  const usable = categories.filter((c) => c.active && c.kind !== "salary" && c.kind !== "ai");
  // Overview's "Add expense" opens the form here once the categories are in.
  // Open the form ONCE - re-running it on every render reset what was typed (the date went back to today).
  const opened = useRef(false);
  useEffect(() => {
    if (!startAdding) { opened.current = false; return; }
    if (opened.current || !usable.length) return;
    opened.current = true;
    setBill(null);
    setDraft(emptyDraft(usable[0].id));
    onStarted?.();
  }, [startAdding, usable, onStarted]);
  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!draft) return;
    try {
      const { id, ...body } = draft;
      const saved = id ? (await api.changeExpense(id, body), id) : await api.addExpense(body);
      if (bill) await api.uploadBill(saved, bill);
      onInfo(`Saved: ${draft.payee || "expense"} - ${formatInr(draft.amount + draft.gst_amount)}.`);
      setDraft(null); setBill(null); load();
    } catch (e) { onError(apiError(e, "Could not save the expense.")); }
  };
  const act = async (fn: () => Promise<void>, done: string) => {
    try { await fn(); onInfo(done); load(); } catch (e) { onError(apiError(e, "That did not work.")); }
  };

  const columns: Column<api.Expense>[] = [
    { header: "Paid on", render: (r) => <span className="whitespace-nowrap text-sm text-slate-700">{day(r.paid_on)}</span> },
    { header: "Category", render: (r) => <Pill tone="brand">{r.category}</Pill> },
    { header: "Payee / description", render: (r) => (
      <div className="max-w-72"><p className="truncate font-medium text-ink" title={r.payee}>{r.payee || "-"}</p>
        <p className="truncate text-xs text-slate-500" title={r.description}>{r.description}</p></div>) },
    { header: "Amount", className: "text-right tabular-nums", render: (r) => formatInr(r.amount) },
    { header: "GST", className: "text-right tabular-nums", render: (r) => r.gst_amount ? formatInr(r.gst_amount) : <span className="text-slate-300">—</span> },
    { header: "Total", className: "text-right tabular-nums", render: (r) => <span className="font-semibold text-ink">{formatInr(r.total)}</span> },
    { header: "Paid by", render: (r) => <span className="text-sm text-slate-600">{modeLabel(r.payment_mode)}</span> },
    { header: "Status", render: (r) => (
      <div className="flex flex-col items-start gap-1">
        {r.status === "pending" ? <Pill tone="amber">To confirm</Pill> : <Pill tone="emerald"><CheckCircle2 className="h-3.5 w-3.5" /> Paid</Pill>}
        <Pill tone={SOURCE[r.source].tone}>{SOURCE[r.source].label}</Pill>
      </div>) },
    { header: "Bill", render: (r) => r.has_bill
      ? <Button size="sm" variant="ghost" title={r.bill_name} onClick={() => void api.openBill(r.id).catch((e) => onError(apiError(e, "Could not open the bill.")))}><FileText className="h-4 w-4" /> Open</Button>
      : r.source === "ai" ? <span className="text-slate-300">—</span>
        : <Button size="sm" variant="ghost" onClick={() => { fileFor.current = r.id; fileInput.current?.click(); }}><Paperclip className="h-4 w-4" /> Attach</Button> },
    { header: "", render: (r) => (
      <div className="flex justify-end gap-1">
        {r.status === "pending" && (
          <Button size="sm" onClick={() => void act(() => api.markPaid(r.id, {}), `${r.payee || r.category}: paid.`)}>Mark paid</Button>
        )}
        {(r.source === "manual" || r.source === "recurring") && (
          <Button size="sm" variant="secondary" title="Change" onClick={() => setDraft({ id: r.id, paid_on: r.paid_on, category_id: r.category_id, payee: r.payee,
            description: r.description, amount: r.amount, gst_amount: r.gst_amount, payment_mode: r.payment_mode, note: r.note })}><Pencil className="h-4 w-4" /></Button>
        )}
        {r.source !== "ai" && r.source !== "salary" && (
          <Button size="sm" variant="secondary" title="Remove" onClick={() => {
            if (window.confirm(r.source === "recurring" ? "Skip this month's repeating expense?" : "Remove this expense?"))
              void act(() => api.deleteExpense(r.id), "Removed.");
          }}><Trash2 className="h-4 w-4" /></Button>
        )}
      </div>) },
  ];

  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard tinted tone="brand" icon={<Wallet className="h-5 w-5" />} label="Spent (before GST)" value={formatInr(data?.summary.spent ?? 0)}
          valueCaption={from === to ? monthLabel(from) : `${monthLabel(from)} – ${monthLabel(to)}`} />
        <StatCard tinted tone="violet" icon={<Landmark className="h-5 w-5" />} label="GST paid" value={formatInr(data?.summary.gst ?? 0)} />
        <StatCard tinted tone="emerald" icon={<Receipt className="h-5 w-5" />} label="Expenses" value={data?.summary.count ?? 0} />
        <StatCard tinted tone="amber" icon={<CalendarClock className="h-5 w-5" />} label="To confirm" value={data?.summary.pending ?? 0}
          valueCaption="Repeating, added this month" onClick={() => setStatus(status === "pending" ? "" : "pending")} active={status === "pending"} />
      </div>
      <FilterBar onReset={category || status || typed ? () => { setCategory(""); setStatus(""); setTyped(""); } : undefined}>
        <div className="w-40"><Input label="From month" type="month" value={from} onChange={(e) => setFrom(e.target.value || thisMonth())} /></div>
        <div className="w-40"><Input label="To month" type="month" value={to} min={from} onChange={(e) => setTo(e.target.value || thisMonth())} /></div>
        <FilterField label="Category">
          <FilterSelect value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All</option>{categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </FilterSelect>
        </FilterField>
        <FilterField label="Status" width="w-36">
          <FilterSelect value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option><option value="paid">Paid</option><option value="pending">To confirm</option>
          </FilterSelect>
        </FilterField>
        <div className="min-w-56 flex-1"><Input label="Search" value={typed} placeholder="Payee, description, note" onChange={(e) => setTyped(e.target.value)} /></div>
      </FilterBar>
      <Card className="px-5 py-4">
        <SectionHeading icon={<Receipt className="h-5 w-5" />} title={`Expenses (${data?.total ?? 0})`} actions={
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" onClick={() => setCats(true)}><Tags className="h-4 w-4" /> Categories</Button>
            <Button size="sm" onClick={() => { setBill(null); setDraft(emptyDraft(usable[0]?.id)); }}><Plus className="h-4 w-4" /> Add expense</Button>
          </div>} />
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id} emptyMessage="No expenses in these months yet." />
        {data && data.total > 0 && (
          <div className="mt-3"><Pagination page={page} pageSize={per} total={data.total} onPageChange={setPage} noun="expenses"
            extra={<label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
              <FilterSelect value={per} onChange={(e) => setPer(Number(e.target.value))} className="py-1">
                {[25, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}</FilterSelect></label>} /></div>
        )}
      </Card>
      <InfoNote>
        Salaries are recorded under Salaries, and the AI cost is added by itself each month from API Cost & Usage. Repeating
        expenses (rent, servers, subscriptions) appear here each month as "To confirm" - press Mark paid when they are paid.
        Everything counts on the day it was paid.
      </InfoNote>

      <input ref={fileInput} type="file" className="hidden" accept=".pdf,.png,.jpg,.jpeg,.webp" onChange={(e) => {
        const f = e.target.files?.[0];
        e.target.value = "";
        if (f && fileFor.current) void act(() => api.uploadBill(fileFor.current, f), `Bill attached: ${f.name}.`);
      }} />
      <Modal open={draft !== null} onClose={() => setDraft(null)} title={draft?.id ? "Change expense" : "Add expense"} maxWidth="max-w-xl">
        {draft && (
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={save}>
            <Input label="Paid on" type="date" value={draft.paid_on} required onChange={(e) => setDraft({ ...draft, paid_on: e.target.value })} />
            <Select label="Category" value={draft.category_id} required onChange={(e) => setDraft({ ...draft, category_id: e.target.value })}>
              <option value="">Choose</option>{usable.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
            <Input label="Paid to" value={draft.payee} placeholder="e.g. Landlord, AWS, Airtel" onChange={(e) => setDraft({ ...draft, payee: e.target.value })} />
            <Select label="Paid by" value={draft.payment_mode} onChange={(e) => setDraft({ ...draft, payment_mode: e.target.value as api.PaymentMode })}>
              {api.PAYMENT_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
            </Select>
            <Input label="Amount before GST (₹)" type="number" min={0} step="0.01" required value={draft.amount || ""}
              onChange={(e) => setDraft({ ...draft, amount: Number(e.target.value) || 0 })} />
            <Input label="GST on the bill (₹)" type="number" min={0} step="0.01" value={draft.gst_amount || ""}
              onChange={(e) => setDraft({ ...draft, gst_amount: Number(e.target.value) || 0 })} />
            <div className="sm:col-span-2"><Input label="Description" value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></div>
            <div className="sm:col-span-2"><Input label="Note (optional)" value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} /></div>
            <div className="flex flex-col gap-1.5 sm:col-span-2">
              <span className="text-sm font-medium text-slate-700">Bill (PDF or photo, optional)</span>
              <input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" className="text-sm text-slate-600" onChange={(e) => setBill(e.target.files?.[0] ?? null)} />
            </div>
            <p className="text-sm text-slate-600 sm:col-span-2">Total: <b className="text-ink">{formatInr(draft.amount + draft.gst_amount)}</b></p>
            <div className="flex justify-end gap-2 sm:col-span-2">
              <Button type="button" variant="secondary" onClick={() => setDraft(null)}>Cancel</Button>
              <Button type="submit">Save</Button>
            </div>
          </form>
        )}
      </Modal>
      <Modal open={cats} onClose={() => setCats(false)} title="Expense categories" maxWidth="max-w-lg">
        {cats && <CategoryEditor categories={categories} reload={reloadCategories} onError={onError} />}
      </Modal>
    </>
  );
}

function CategoryEditor({ categories, reload, onError }: { categories: api.ExpenseCategory[]; reload: () => void; onError: (s: string) => void }) {
  const [name, setName] = useState("");
  const run = async (fn: () => Promise<void>) => { try { await fn(); reload(); } catch (e) { onError(apiError(e, "Could not save the category.")); } };
  return (
    <div className="flex flex-col gap-4">
      <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
        {categories.map((c) => (
          <li key={c.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
            <span className={c.active ? "text-ink" : "text-slate-400"}>{c.name}{c.kind !== "other" && <span className="ml-2 text-xs text-slate-500">(added by the system)</span>}</span>
            <div className="flex items-center gap-2">
              <Button size="sm" variant="ghost" title="Rename" onClick={() => {
                const n = window.prompt("New name", c.name);
                if (n && n.trim()) void run(() => api.changeCategory(c.id, n.trim(), c.active));
              }}><Pencil className="h-4 w-4" /></Button>
              <Toggle checked={c.active} disabled={c.kind !== "other"} label={c.active ? "Switch off" : "Switch on"}
                onChange={() => void run(() => api.changeCategory(c.id, c.name, !c.active))} />
            </div>
          </li>))}
      </ul>
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void run(async () => { await api.addCategory(name.trim()); setName(""); }); }}>
        <div className="flex-1"><Input label="New category" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Insurance" /></div>
        <Button type="submit" disabled={!name.trim()}><Plus className="h-4 w-4" /> Add</Button>
      </form>
    </div>
  );
}

// --- Repeating -----------------------------------------------------------------------------------------------

type RecDraft = api.RecurringIn & { id: string | null };

function RepeatingTab({ categories, onError, onInfo }: Notify & { categories: api.ExpenseCategory[] }) {
  const [rows, setRows] = useState<api.Recurring[] | null>(null);
  const [draft, setDraft] = useState<RecDraft | null>(null);
  const load = useCallback(() => { api.listRecurring().then(setRows).catch((e) => onError(apiError(e, "Could not load."))); }, [onError]);
  useEffect(() => { load(); }, [load]);
  const usable = categories.filter((c) => c.active && c.kind === "other");
  const monthly = (rows ?? []).filter((r) => r.active).reduce((a, r) => a + r.amount, 0);
  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!draft) return;
    try { const { id, ...body } = draft; await api.saveRecurring(id, body); onInfo(`Saved: ${draft.payee || "repeating expense"}.`); setDraft(null); load(); }
    catch (e) { onError(apiError(e, "Could not save.")); }
  };
  const columns: Column<api.Recurring>[] = [
    { header: "Paid to", render: (r) => <div><p className="font-medium text-ink">{r.payee || "-"}</p><p className="text-xs text-slate-500">{r.description}</p></div> },
    { header: "Category", render: (r) => <Pill tone="brand">{r.category}</Pill> },
    { header: "Every month on", render: (r) => <span className="text-sm text-slate-700">Day {r.day_of_month}</span> },
    { header: "Amount", className: "text-right tabular-nums", render: (r) => formatInr(r.amount) },
    { header: "GST", className: "text-right tabular-nums", render: (r) => r.gst_amount ? formatInr(r.gst_amount) : <span className="text-slate-300">—</span> },
    { header: "From", render: (r) => <span className="text-sm text-slate-600">{monthLabel(r.start_month)}</span> },
    { header: "Status", render: (r) => r.active ? <Pill tone="emerald">Active</Pill> : <Pill>Stopped</Pill> },
    { header: "", render: (r) => <div className="flex justify-end"><Button size="sm" variant="secondary" title="Change" onClick={() => setDraft({ ...r })}><Pencil className="h-4 w-4" /></Button></div> },
  ];
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <StatCard tinted tone="brand" icon={<Repeat className="h-5 w-5" />} label="Repeating expenses" value={(rows ?? []).filter((r) => r.active).length} />
        <StatCard tinted tone="violet" icon={<Wallet className="h-5 w-5" />} label="Every month (before GST)" value={formatInr(monthly)} />
      </div>
      <Card className="px-5 py-4">
        <SectionHeading icon={<Repeat className="h-5 w-5" />} title="Repeating expenses" actions={
          <Button size="sm" onClick={() => setDraft({ id: null, category_id: usable[0]?.id ?? "", payee: "", description: "", amount: 0, gst_amount: 0,
            payment_mode: "bank", day_of_month: 1, start_month: thisMonth(), active: true })}><Plus className="h-4 w-4" /> Add repeating</Button>} />
        <DataTable columns={columns} rows={rows ?? []} keyFor={(r) => r.id} emptyMessage="None yet - add rent, servers, subscriptions." />
      </Card>
      <InfoNote>
        Each one is added under Expenses on its day every month as "To confirm"; press Mark paid when it is paid (change the
        amount there if the bill differs). A change applies from the next month added; Stop ends it - months already added stay.
      </InfoNote>
      <Modal open={draft !== null} onClose={() => setDraft(null)} title={draft?.id ? "Change repeating expense" : "Add repeating expense"} maxWidth="max-w-xl">
        {draft && (
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={save}>
            <Input label="Paid to" value={draft.payee} required placeholder="e.g. Landlord, E2E Networks" onChange={(e) => setDraft({ ...draft, payee: e.target.value })} />
            <Select label="Category" value={draft.category_id} required onChange={(e) => setDraft({ ...draft, category_id: e.target.value })}>
              <option value="">Choose</option>{usable.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
            <Input label="Amount before GST (₹)" type="number" min={0} step="0.01" required value={draft.amount || ""} onChange={(e) => setDraft({ ...draft, amount: Number(e.target.value) || 0 })} />
            <Input label="GST (₹)" type="number" min={0} step="0.01" value={draft.gst_amount || ""} onChange={(e) => setDraft({ ...draft, gst_amount: Number(e.target.value) || 0 })} />
            <Input label="Day of the month" type="number" min={1} max={31} value={draft.day_of_month} onChange={(e) => setDraft({ ...draft, day_of_month: Number(e.target.value) || 1 })} />
            <Input label="Starting month" type="month" value={draft.start_month} disabled={!!draft.id} onChange={(e) => setDraft({ ...draft, start_month: e.target.value })} />
            <Select label="Paid by" value={draft.payment_mode} onChange={(e) => setDraft({ ...draft, payment_mode: e.target.value as api.PaymentMode })}>
              {api.PAYMENT_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
            </Select>
            <Input label="Description" value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            {draft.id && (
              <div className="flex items-center justify-between rounded-lg border border-slate-200 p-3 sm:col-span-2">
                <span className="text-sm font-medium text-ink">Active</span>
                <Toggle checked={draft.active} label="Active" onChange={() => setDraft({ ...draft, active: !draft.active })} />
              </div>
            )}
            <div className="flex justify-end gap-2 sm:col-span-2">
              <Button type="button" variant="secondary" onClick={() => setDraft(null)}>Cancel</Button>
              <Button type="submit">Save</Button>
            </div>
          </form>
        )}
      </Modal>
    </>
  );
}

// --- Salaries ------------------------------------------------------------------------------------------------

type StaffDraft = api.StaffIn & { id: string | null };
type PayDraft = api.SalaryIn & { staff: api.StaffRow };

function SalariesTab({ onError, onInfo }: Notify) {
  const [month, setMonth] = useState(thisMonth());
  const [data, setData] = useState<api.StaffList | null>(null);
  const [person, setPerson] = useState<StaffDraft | null>(null);
  const [pay, setPay] = useState<PayDraft | null>(null);
  const load = useCallback(() => { api.listStaff(month).then(setData).catch((e) => onError(apiError(e, "Could not load the staff."))); }, [month, onError]);
  useEffect(() => { load(); }, [load]);

  const savePerson = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!person) return;
    try { const { id, ...body } = person; await api.saveStaff(id, body); onInfo(`Saved: ${person.name}.`); setPerson(null); load(); }
    catch (e) { onError(apiError(e, "Could not save.")); }
  };
  const savePay = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!pay) return;
    try { const { staff, ...body } = pay; await api.recordSalary(staff.id, body); onInfo(`${staff.name}: salary for ${monthLabel(pay.month)} recorded.`); setPay(null); load(); }
    catch (e) { onError(apiError(e, "Could not record the salary.")); }
  };
  const net = pay ? pay.gross - pay.pf - pay.esi - pay.tds - pay.pt - pay.other : 0;

  const columns: Column<api.StaffRow>[] = [
    { header: "Name", render: (r) => <div><p className={`font-medium ${r.active ? "text-ink" : "text-slate-400"}`}>{r.name}</p><p className="text-xs text-slate-500">{r.role_title}</p></div> },
    { header: "Monthly gross", className: "text-right tabular-nums", render: (r) => formatInr(r.monthly_gross) },
    { header: `Paid for ${monthLabel(month)}`, render: (r) => r.salary
      ? <div className="text-sm"><Pill tone="emerald"><CheckCircle2 className="h-3.5 w-3.5" /> Paid {day(r.salary.paid_on)}</Pill>
          <p className="mt-1 text-xs text-slate-500">Gross {formatInr(r.salary.gross)} · Net {formatInr(r.salary.net)}</p></div>
      : r.active ? <Pill tone="amber">Not recorded</Pill> : <Pill>Left</Pill> },
    { header: "", render: (r) => (
      <div className="flex justify-end gap-1">
        {r.active && <Button size="sm" variant={r.salary ? "secondary" : "primary"} onClick={() => setPay({
          staff: r, month, gross: r.salary?.gross ?? r.monthly_gross, pf: r.salary?.pf ?? 0, esi: r.salary?.esi ?? 0, tds: r.salary?.tds ?? 0,
          pt: r.salary?.pt ?? 0, other: r.salary?.other ?? 0, paid_on: r.salary?.paid_on ?? today(), payment_mode: r.salary?.payment_mode ?? "bank", note: "",
        })}>{r.salary ? "Change pay" : "Record pay"}</Button>}
        <Button size="sm" variant="secondary" title="Change" onClick={() => setPerson({ id: r.id, name: r.name, role_title: r.role_title, monthly_gross: r.monthly_gross,
          joined_on: r.joined_on, active: r.active, note: r.note })}><Pencil className="h-4 w-4" /></Button>
      </div>) },
  ];

  const num = (label: string, key: "gross" | "pf" | "esi" | "tds" | "pt" | "other") => pay && (
    <Input label={label} type="number" min={0} step="0.01" value={pay[key] || ""} onChange={(e) => setPay({ ...pay, [key]: Number(e.target.value) || 0 })} />
  );

  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard tinted tone="brand" icon={<Users className="h-5 w-5" />} label="Staff" value={data?.summary.staff ?? 0} />
        <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="Paid this month" value={`${data?.summary.paid ?? 0} / ${data?.summary.staff ?? 0}`} />
        <StatCard tinted tone="violet" icon={<Wallet className="h-5 w-5" />} label="Gross" value={formatInr(data?.summary.gross ?? 0)} valueCaption="Company cost" />
        <StatCard tinted tone="accent" icon={<Landmark className="h-5 w-5" />} label="Net paid" value={formatInr(data?.summary.net ?? 0)} />
      </div>
      <Card className="px-5 py-4">
        <SectionHeading icon={<Users className="h-5 w-5" />} title="Staff and salaries" actions={
          <div className="flex items-end gap-2">
            <div className="w-40"><Input label="Month" type="month" value={month} onChange={(e) => setMonth(e.target.value || thisMonth())} /></div>
            <Button size="sm" className="mb-0.5" onClick={() => setPerson({ id: null, name: "", role_title: "", monthly_gross: 0, joined_on: null, active: true, note: "" })}>
              <Plus className="h-4 w-4" /> Add person</Button>
          </div>} />
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id} emptyMessage="No staff yet - add each person once, then record their pay each month." />
      </Card>
      <InfoNote>Salaries are visible to Finance and Super Admin only. Each month's pay is one Salary expense of the gross; the deductions and net are kept with it.</InfoNote>

      <Modal open={person !== null} onClose={() => setPerson(null)} title={person?.id ? "Change person" : "Add person"} maxWidth="max-w-lg">
        {person && (
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={savePerson}>
            <Input label="Name" value={person.name} required onChange={(e) => setPerson({ ...person, name: e.target.value })} />
            <Input label="Role" value={person.role_title} placeholder="e.g. Developer" onChange={(e) => setPerson({ ...person, role_title: e.target.value })} />
            <Input label="Monthly gross (₹)" type="number" min={0} value={person.monthly_gross || ""} onChange={(e) => setPerson({ ...person, monthly_gross: Number(e.target.value) || 0 })} />
            <Input label="Joined on" type="date" value={person.joined_on ?? ""} onChange={(e) => setPerson({ ...person, joined_on: e.target.value || null })} />
            <div className="sm:col-span-2"><Input label="Note (optional)" value={person.note} onChange={(e) => setPerson({ ...person, note: e.target.value })} /></div>
            {person.id && (
              <div className="flex items-center justify-between rounded-lg border border-slate-200 p-3 sm:col-span-2">
                <span className="text-sm font-medium text-ink">Still working here</span>
                <Toggle checked={person.active} label="Active" onChange={() => setPerson({ ...person, active: !person.active })} />
              </div>
            )}
            <div className="flex justify-end gap-2 sm:col-span-2">
              <Button type="button" variant="secondary" onClick={() => setPerson(null)}>Cancel</Button>
              <Button type="submit">Save</Button>
            </div>
          </form>
        )}
      </Modal>
      <Modal open={pay !== null} onClose={() => setPay(null)} title={pay ? `${pay.staff.name} - ${monthLabel(pay.month)}` : ""} maxWidth="max-w-xl">
        {pay && (
          <form className="grid gap-4 sm:grid-cols-3" onSubmit={savePay}>
            <div className="sm:col-span-3">{num("Gross salary (₹)", "gross")}</div>
            {num("PF (₹)", "pf")}{num("ESI (₹)", "esi")}{num("TDS (₹)", "tds")}
            {num("Professional tax (₹)", "pt")}{num("Other deductions (₹)", "other")}
            <div className="flex flex-col justify-end"><p className="text-sm text-slate-600">Net pay</p>
              <p className={`text-lg font-semibold ${net < 0 ? "text-rose-600" : "text-ink"}`}>{formatInr(net)}</p></div>
            <Input label="Paid on" type="date" required value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} />
            <Select label="Paid by" value={pay.payment_mode} onChange={(e) => setPay({ ...pay, payment_mode: e.target.value as api.PaymentMode })}>
              {api.PAYMENT_MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
            </Select>
            <Input label="Note" value={pay.note} onChange={(e) => setPay({ ...pay, note: e.target.value })} />
            <div className="flex justify-end gap-2 sm:col-span-3">
              <Button type="button" variant="secondary" onClick={() => setPay(null)}>Cancel</Button>
              <Button type="submit" disabled={net < 0}>Save</Button>
            </div>
          </form>
        )}
      </Modal>
    </>
  );
}

// --- Reports -------------------------------------------------------------------------------------------------

function ReportsTab({ onError, onInfo }: Notify) {
  const [to, setTo] = useState(thisMonth());
  const [from, setFrom] = useState(addMonths(thisMonth(), -11));
  const [data, setData] = useState<api.Report | null>(null);
  const [cash, setCashValue] = useState("");
  const [exporting, setExporting] = useState(false);
  const load = useCallback(() => {
    api.getReport(from, to).then((r) => { setData(r); if (r.runway.cash !== null) setCashValue(String(r.runway.cash)); })
      .catch((e) => onError(apiError(e, "Could not load the report.")));
  }, [from, to, onError]);
  useEffect(() => { load(); }, [load]);
  const maxCat = useMemo(() => Math.max(1, ...(data?.categories ?? []).map((c) => c.amount)), [data]);
  const t = data?.totals;

  const pnlCols: Column<api.PnlMonth>[] = [
    { header: "Month", render: (r) => <span className="font-medium text-ink">{monthLabel(r.month)}</span> },
    { header: "Invoiced", className: "text-right tabular-nums", render: (r) => formatInr(r.invoiced) },
    { header: "Collected", className: "text-right tabular-nums", render: (r) => formatInr(r.collected) },
    { header: "Spent", className: "text-right tabular-nums", render: (r) => formatInr(r.spent) },
    { header: "Profit", className: "text-right tabular-nums", render: (r) => <span className={`font-semibold ${r.profit < 0 ? "text-rose-600" : "text-emerald-700"}`}>{formatInr(r.profit)}</span> },
  ];
  const custCols: Column<api.CustomerProfit>[] = [
    { header: "Customer", render: (r) => <span className="font-medium text-ink">{r.name}</span> },
    { header: "Invoiced", className: "text-right tabular-nums", render: (r) => formatInr(r.invoiced) },
    { header: "AI cost", className: "text-right tabular-nums", render: (r) => formatInr(r.ai_cost) },
    { header: "Pages", className: "text-right tabular-nums", render: (r) => r.pages.toLocaleString("en-IN") },
    { header: "Profit", className: "text-right tabular-nums", render: (r) => <span className={`font-semibold ${r.profit < 0 ? "text-rose-600" : "text-emerald-700"}`}>{formatInr(r.profit)}</span> },
    { header: "Margin", className: "text-right", render: (r) => r.margin === null ? <span className="text-slate-300">—</span>
      : <Pill tone={r.margin >= 60 ? "emerald" : r.margin >= 30 ? "amber" : "rose"}>{r.margin}%</Pill> },
  ];

  const box = (children: ReactNode) => <Card className="px-5 py-4">{children}</Card>;
  return (
    <>
      <FilterBar>
        <div className="w-40"><Input label="From month" type="month" value={from} max={to} onChange={(e) => setFrom(e.target.value || from)} /></div>
        <div className="w-40"><Input label="To month" type="month" value={to} min={from} onChange={(e) => setTo(e.target.value || to)} /></div>
        <Button variant="secondary" className="ml-auto" disabled={exporting} onClick={() => {
          setExporting(true);
          api.exportExcel(from, to).catch((e) => onError(apiError(e, "Could not export."))).finally(() => setExporting(false));
        }}><Download className="h-4 w-4" /> {exporting ? "Exporting…" : "Excel for the CA"}</Button>
      </FilterBar>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <StatCard tinted tone="brand" icon={<FileText className="h-5 w-5" />} label="Invoiced" value={formatInr(t?.invoiced ?? 0)} valueCaption="Before GST" />
        <StatCard tinted tone="cyan" icon={<Landmark className="h-5 w-5" />} label="Collected" value={formatInr(t?.collected ?? 0)} />
        <StatCard tinted tone="amber" icon={<Wallet className="h-5 w-5" />} label="Spent" value={formatInr(t?.spent ?? 0)} valueCaption="Before GST" />
        <StatCard tinted tone={(t?.profit ?? 0) < 0 ? "rose" : "emerald"} icon={<TrendingUp className="h-5 w-5" />} label="Profit"
          value={formatInr(t?.profit ?? 0)} valueCaption={t?.margin != null ? `${t.margin}% margin` : undefined} />
        <StatCard tinted tone="violet" icon={<CalendarClock className="h-5 w-5" />} label="Runway"
          value={data?.runway.months != null ? `${data.runway.months} months` : (data?.runway.monthly_burn ?? 0) > 0 ? "Set the bank balance" : "Not burning"}
          valueCaption={data?.runway.monthly_burn ? `Burn ${formatInr(data.runway.monthly_burn)} / month` : undefined} />
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Card className="py-2">
          <div className="px-5 pt-3"><SectionHeading icon={<BarChart3 className="h-5 w-5" />} title="Profit and loss by month" /></div>
          <DataTable columns={pnlCols} rows={data?.months ?? []} keyFor={(r) => r.month} emptyMessage="No figures yet." />
        </Card>
        {box(<>
          <SectionHeading icon={<Tags className="h-5 w-5" />} title="Spent by category" />
          <div className="grid gap-2.5">
            {(data?.categories ?? []).map((c) => (
              <div key={c.id} className="grid grid-cols-[9rem_minmax(0,1fr)_7rem] items-center gap-3 text-sm">
                <span className="truncate text-ink" title={c.name}>{c.name}</span>
                <div className="h-3 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-brand-500" style={{ width: `${(c.amount / maxCat) * 100}%` }} /></div>
                <span className="text-right tabular-nums text-slate-700">{formatInr(c.amount)} <span className="text-xs text-slate-500">{c.share}%</span></span>
              </div>))}
            {!data?.categories.length && <p className="text-sm text-slate-500">No expenses in these months.</p>}
          </div>
          {(t?.gst_paid ?? 0) > 0 && <p className="mt-3 text-xs text-slate-500">GST paid on bills (input credit, not in Spent): {formatInr(t!.gst_paid)}</p>}
        </>)}
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Card className="py-2">
          <div className="px-5 pt-3"><SectionHeading icon={<Bot className="h-5 w-5" />} title="Profit per customer" /></div>
          <DataTable columns={custCols} rows={data?.customers ?? []} keyFor={(r) => r.tenant_id} emptyMessage="No invoices or AI cost in these months." />
          <p className="px-5 pb-3 pt-2 text-xs text-slate-500">Invoiced before GST minus the customer's share of the AI cost (each day's cost split by its pages). Salaries and servers are not split.</p>
        </Card>
        {box(<>
          <SectionHeading icon={<Landmark className="h-5 w-5" />} title="Bank balance (for the runway)" />
          <form className="flex items-end gap-2" onSubmit={(e) => {
            e.preventDefault();
            api.setCash(Number(cash) || 0, today()).then(() => { onInfo("Bank balance saved."); load(); })
              .catch((err) => onError(apiError(err, "Could not save.")));
          }}>
            <div className="flex-1"><Input label="Cash in the bank today (₹)" type="number" step="0.01" value={cash} onChange={(e) => setCashValue(e.target.value)} /></div>
            <Button type="submit">Save</Button>
          </form>
          <p className="mt-3 text-xs text-slate-500">
            {data?.runway.as_of ? `Last set ${day(data.runway.as_of)}. ` : ""}Runway = the balance / the average of (spent - collected) over
            {" "}{data?.runway.burn_months.map(monthLabel).join(", ")}.
          </p>
        </>)}
      </div>
    </>
  );
}
