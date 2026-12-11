/** SaaS Finance dashboard (2026-12-11): Cargora AI's page-processing revenue only - page usage,
 *  net of GST; the platform fee and other services are left out. One month at a time: the total
 *  as the heading, a bar a day, and each day's amount. The investor view moved to Business
 *  Performance (BusinessPerformancePage.tsx).
 *  Data: GET /finance/analytics/daily (app/core/finance_analytics.py `daily`) - each customer's
 *  page-usage charge for the month spread over the days by that customer's billable pages. */
import { useEffect, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { DocumentIcon } from "../../components/ui/icons";
import * as financeApi from "../../api/saasFinance";
import type { FinDaily } from "../../api/saasFinance";
import { ChartCard, FinanceVizStyles, SERIES, StackedBars } from "./financeCharts";
import { currentMonthStr, formatInr, monthLabel, shiftMonth } from "./financeFormat";

const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" });

function compactInr(v: number): string {
  if (v >= 1e5) return `₹${(v / 1e5).toFixed(v >= 1e6 ? 0 : 1)} L`;
  if (v >= 1e3) return `₹${(v / 1e3).toFixed(v >= 1e4 ? 0 : 1)}K`;
  return `₹${Math.round(v)}`;
}

export function SaasFinanceDashboardPage() {
  const [month, setMonth] = useState(currentMonthStr());
  const [day, setDay] = useState<FinDaily | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setError(null);
    financeApi.getFinDaily(month)
      .then((d) => { if (alive) setDay(d); })
      .catch((err) => { if (alive) { setDay(null); setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not load page revenue." : "Could not load page revenue."); } });
    return () => { alive = false; };
  }, [month]);

  const shown = day?.month === month ? day : null;
  const days = (shown?.days ?? []).filter((d) => d.revenue != null);      // the current month: up to today
  const total = days.reduce((s, d) => s + (d.revenue ?? 0), 0);
  const earliest = shown?.earliest_month ?? month;
  const current = shown?.current_month ?? currentMonthStr();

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
              <span className="min-w-36 text-center text-sm font-semibold text-slate-900">{monthLabel(month)}</span>
              <Button variant="secondary" size="sm" aria-label="Next month" disabled={month >= current} onClick={() => setMonth(shiftMonth(month, 1))}>▶</Button>
            </div>
          }
          footer="Each customer's page charge for the month, spread over the days by the pages they processed. Net of GST.">
          <div className="mb-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Total page revenue · {monthLabel(month)}{shown?.partial ? " (so far)" : ""}</p>
            <p className="mt-1 text-4xl font-bold tabular-nums text-ink">{shown ? formatInr(total) : "—"}</p>
          </div>
          {shown ? (
            <StackedBars labels={shown.days.map((d) => String(d.day))}
              series={[{ key: "page", label: "Page revenue", color: SERIES[0], values: shown.days.map((d) => d.revenue) }]}
              format={compactInr} tooltipTitle={(i) => DAY.format(new Date(`${shown.days[i].date}T12:00:00`))}
              emptyText="No pages processed in this month." />
          ) : !error && <p className="py-16 text-center text-sm text-slate-400">Loading…</p>}
        </ChartCard>

        <Card>
          <div className="border-b border-slate-100 px-5 py-3.5">
            <h2 className="font-semibold text-ink">Daily breakdown · {monthLabel(month)}</h2>
          </div>
          <DataTable rows={[...days].reverse()} keyFor={(d) => d.date} emptyMessage="No days yet."
            columns={[
              { header: "Date", render: (d) => <span className="font-medium text-ink">{DAY.format(new Date(`${d.date}T12:00:00`))}</span> },
              { header: "Pages processed", render: (d) => <span className="tabular-nums">{(d.pages ?? 0).toLocaleString("en-IN")}</span> },
              { header: "Page revenue", render: (d) => <span className="font-semibold tabular-nums text-ink">{formatInr(d.revenue ?? 0)}</span> },
            ]} />
          {days.length > 0 && (
            <div className="flex justify-between border-t border-slate-100 px-5 py-3 text-sm font-semibold text-ink">
              <span>Total{shown?.partial ? " so far" : ""}</span>
              <span className="tabular-nums">{days.reduce((s, d) => s + (d.pages ?? 0), 0).toLocaleString("en-IN")} pages · {formatInr(total)}</span>
            </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
