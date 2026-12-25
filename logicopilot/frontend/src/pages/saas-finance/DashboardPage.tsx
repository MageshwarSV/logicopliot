/** SaaS Finance dashboard (2026-12-11): Cargora AI's page-processing revenue only - page usage,
 *  net of GST; the platform fee and other services are left out. One month at a time: the total
 *  as the heading with the month's jobs, pages and average pages a job, a bar a day - tabs switch the
 *  bars between revenue, jobs and pages a day, each with its trend line (today is left out of it: the
 *  day is not over) - and each day's jobs, pages and amount. The investor view moved to Business Performance
 *  (BusinessPerformancePage.tsx).
 *  Data: GET /finance/analytics/daily (app/core/finance_analytics.py `daily`) - each customer's
 *  page-usage charge for the month spread over the days by that customer's billable pages; a job
 *  counts once, on the day of its first billable page. */
import { useEffect, useState, type ReactNode } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Tabs } from "../../components/ui/Tabs";
import { DataTable } from "../../components/ui/DataTable";
import { BriefcaseIcon, CalendarIcon, DocumentIcon, LayersIcon } from "../../components/ui/icons";
import * as financeApi from "../../api/saasFinance";
import type { FinDaily } from "../../api/saasFinance";
import { ChartCard, FinanceVizStyles, Legend, linearTrend, SERIES, StackedBars } from "./financeCharts";
import { currentMonthStr, formatInr, monthLabel, shiftMonth } from "./financeFormat";

const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" });
const TODAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());   // yyyy-mm-dd, IST
const n = (v: number) => v.toLocaleString("en-IN");

function compactInr(v: number): string {
  if (v >= 1e5) return `₹${(v / 1e5).toFixed(v >= 1e6 ? 0 : 1)} L`;
  if (v >= 1e3) return `₹${(v / 1e3).toFixed(v >= 1e4 ? 0 : 1)}K`;
  return `₹${Math.round(v)}`;
}

type Row = { date: string; jobs: number; pages: number; revenue: number; total?: boolean };
type View = "revenue" | "jobs" | "pages";

/** The chart's three tabs: what a bar shows, its colour and how its value reads. */
const VIEWS: Record<View, { tab: string; label: string; color: string; value: (d: FinDaily["days"][number]) => number | null; format: (v: number) => string }> = {
  revenue: { tab: "Revenue a day", label: "Page revenue", color: SERIES[0], value: (d) => d.revenue, format: compactInr },
  jobs: { tab: "Jobs a day", label: "Jobs", color: SERIES[1], value: (d) => d.jobs, format: (v) => n(Math.round(v)) },
  pages: { tab: "Pages a day", label: "Pages processed", color: SERIES[2], value: (d) => d.pages, format: (v) => n(Math.round(v)) },
};

export function SaasFinanceDashboardPage() {
  const [month, setMonth] = useState(currentMonthStr());
  const [day, setDay] = useState<FinDaily | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>("revenue");

  useEffect(() => {
    let alive = true;
    setError(null);
    financeApi.getFinDaily(month)
      .then((d) => { if (alive) setDay(d); })
      .catch((err) => { if (alive) { setDay(null); setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not load page revenue." : "Could not load page revenue."); } });
    return () => { alive = false; };
  }, [month]);

  const shown = day?.month === month ? day : null;
  const days: Row[] = (shown?.days ?? []).filter((d) => d.revenue != null)      // the current month: up to today
    .map((d) => ({ date: d.date, jobs: d.jobs ?? 0, pages: d.pages ?? 0, revenue: d.revenue ?? 0 }));
  const total = days.reduce((a, d) => ({ ...a, jobs: a.jobs + d.jobs, pages: a.pages + d.pages, revenue: a.revenue + d.revenue }),
                            { date: "total", jobs: 0, pages: 0, revenue: 0, total: true } as Row);
  const avgPages = total.jobs ? total.pages / total.jobs : null;
  const working = days.filter((d) => d.pages > 0).length;
  const best = Math.max(0, ...days.map((d) => d.revenue));
  const earliest = shown?.earliest_month ?? month;
  const current = shown?.current_month ?? currentMonthStr();
  const trend = shown ? linearTrend(shown.days.map((d) => (d.date === TODAY ? null : VIEWS[view].value(d)))) : null;
  const soFar = shown?.partial ? " so far" : "";

  return (
    <AppShell title="Dashboard" icon={<DocumentIcon className="h-6 w-6" />}
      subtitle="Cargora AI page-processing revenue - page usage only, net of GST. Platform fees and other services are not included.">
      <div className="fin-viz space-y-5">
        <FinanceVizStyles />
        {error && <Alert>{error}</Alert>}

        <ChartCard title="Monthly page revenue" icon={<DocumentIcon className="h-5 w-5" />}
          extra={
            <div className="inline-flex items-center gap-2">
              <Button variant="secondary" size="sm" aria-label="Previous month" disabled={month <= earliest} onClick={() => setMonth(shiftMonth(month, -1))}>◀</Button>
              <span className="min-w-36 text-center text-sm font-semibold text-ink">{monthLabel(month)}</span>
              <Button variant="secondary" size="sm" aria-label="Next month" disabled={month >= current} onClick={() => setMonth(shiftMonth(month, 1))}>▶</Button>
            </div>
          }
          footer="Each customer's page charge for the month, spread over the days by the pages they processed. Net of GST. A job counts once, on the day its first page was processed.">
          <div className="mb-5 grid gap-4 lg:grid-cols-[1.4fr_repeat(3,1fr)]">
            <div className="rounded-2xl bg-gradient-to-br from-brand-600 to-cyan-500 p-5 text-white shadow-sm">
              <p className="text-xs font-semibold uppercase tracking-wider text-white/80">Total page revenue · {monthLabel(month)}{soFar}</p>
              <p className="mt-1.5 text-4xl font-bold tabular-nums">{shown ? formatInr(total.revenue) : "—"}</p>
              <p className="mt-1 text-sm text-white/85">{shown ? `${working} working day${working === 1 ? "" : "s"} · ${working ? formatInr(total.revenue / working) : "₹0"} a working day` : " "}</p>
            </div>
            <Tile icon={<BriefcaseIcon className="h-5 w-5" />} label={`Jobs${soFar}`} value={shown ? n(total.jobs) : "—"} tone="bg-accent-50 text-accent-600" />
            <Tile icon={<LayersIcon className="h-5 w-5" />} label={`Pages processed${soFar}`} value={shown ? n(total.pages) : "—"} tone="bg-cyan-50 text-cyan-600" />
            <Tile icon={<DocumentIcon className="h-5 w-5" />} label="Average pages a job" value={avgPages != null ? avgPages.toFixed(1) : "—"}
                  sub={total.jobs ? `${n(total.pages)} pages ÷ ${n(total.jobs)} jobs` : undefined} tone="bg-violet-50 text-violet-600" />
          </div>
          <Tabs className="mb-4" value={view} onChange={(k) => setView(k as View)}
            items={[
              { key: "revenue", label: VIEWS.revenue.tab, icon: <DocumentIcon className="h-4 w-4" /> },
              { key: "jobs", label: VIEWS.jobs.tab, icon: <BriefcaseIcon className="h-4 w-4" /> },
              { key: "pages", label: VIEWS.pages.tab, icon: <LayersIcon className="h-4 w-4" /> },
            ]} />
          {trend && total.pages > 0 && (
            <div className="mb-2 flex justify-end">
              <Legend items={[
                { label: VIEWS[view].label, color: VIEWS[view].color },
                { label: trendLabel(trend.slope, VIEWS[view].format), color: "var(--fv-trend)", dashed: true },
              ]} />
            </div>
          )}
          {shown ? (
            <StackedBars key={view} labels={shown.days.map((d) => String(d.day))}
              series={[{ key: view, label: VIEWS[view].label, color: VIEWS[view].color, values: shown.days.map((d) => VIEWS[view].value(d)) }]}
              trend={trend?.line}
              format={VIEWS[view].format}
              tooltipTitle={(i) => {
                const d = shown.days[i];
                return `${DAY.format(new Date(`${d.date}T12:00:00`))}${d.jobs != null ? ` · ${n(d.jobs)} jobs · ${n(d.pages ?? 0)} pages · ${formatInr(d.revenue ?? 0)}` : ""}`;
              }}
              emptyText="No pages processed in this month." />
          ) : !error && <p className="py-16 text-center text-sm text-slate-400">Loading…</p>}
        </ChartCard>

        <Card>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3.5">
            <h2 className="flex items-center gap-2 font-semibold text-ink"><CalendarIcon className="h-5 w-5 text-brand-600" />Daily breakdown · {monthLabel(month)}</h2>
            <span className="text-xs text-slate-500">Latest day first</span>
          </div>
          <DataTable rows={days.length ? [...days].reverse().concat(total) : []} keyFor={(d) => d.date} emptyMessage="No days yet."
            columns={[
              { header: "Date", render: (d) => d.total ? (
                <div><div className="font-bold text-ink">Total{soFar}</div>
                  <div className="text-xs font-medium text-slate-500">Average {avgPages != null ? avgPages.toFixed(1) : "—"} pages a job</div></div>
              ) : (
                <span className={`inline-flex items-center gap-2 ${isWeekend(d.date) ? "text-slate-400" : "font-medium text-ink"}`}>
                  {DAY.format(new Date(`${d.date}T12:00:00`))}
                  {d.date === TODAY && <span className="rounded-full bg-brand-50 px-2 py-0.5 text-xs font-semibold text-brand-700">Today</span>}
                </span>
              ) },
              { header: "Jobs", headerNode: <span className="block text-right">Jobs</span>, className: "text-right", render: (d) => <Num v={d.jobs} bold={d.total} /> },
              { header: "Pages processed", headerNode: <span className="block text-right">Pages processed</span>, className: "text-right", render: (d) => <Num v={d.pages} bold={d.total} /> },
              { header: "Page revenue", className: "w-[34%]", render: (d) => d.total ? (
                <span className="text-base font-bold tabular-nums text-ink">{formatInr(d.revenue)}</span>
              ) : (
                <div className="flex items-center gap-3">
                  <span className="w-24 shrink-0 font-semibold tabular-nums text-ink">{formatInr(d.revenue)}</span>
                  <span className="h-2 flex-1 rounded-full bg-slate-100" aria-hidden="true">
                    <span className="block h-2 rounded-full bg-brand-500" style={{ width: `${best ? Math.max(2, (100 * d.revenue) / best) : 0}%` }} />
                  </span>
                </div>
              ) },
            ]} />
        </Card>
      </div>
    </AppShell>
  );
}

/** "Trend: up ₹150 a day" - the line's own slope, in the open tab's unit. */
function trendLabel(slope: number, format: (v: number) => string): string {
  const step = format(Math.abs(slope));
  return step === format(0) ? "Trend: steady" : `Trend: ${slope > 0 ? "up" : "down"} ${step} a day`;
}

const isWeekend = (iso: string) => { const w = new Date(`${iso}T12:00:00`).getDay(); return w === 0 || w === 6; };

function Num({ v, bold }: { v: number; bold?: boolean }) {
  return <span className={`block text-right tabular-nums ${bold ? "font-bold text-ink" : v === 0 ? "text-slate-400" : "text-slate-700"}`}>{n(v)}</span>;
}

function Tile({ icon, label, value, sub, tone }: { icon: ReactNode; label: string; value: ReactNode; sub?: string; tone: string }) {
  return (
    <div className="flex items-center gap-4 rounded-2xl border border-slate-200 bg-white p-4">
      <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${tone}`}>{icon}</span>
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
        <p className="text-2xl font-bold tabular-nums text-ink">{value}</p>
        {sub && <p className="truncate text-xs text-slate-500">{sub}</p>}
      </div>
    </div>
  );
}
