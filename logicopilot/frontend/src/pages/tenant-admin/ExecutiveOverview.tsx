import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight, Boxes, Building2, CheckCircle2, Clock, Cpu, FileText, Layers, PenLine, Ship, Target, TrendingDown,
  TrendingUp, Users, Wallet,
} from "lucide-react";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { DateRangeFilter, FilterBar, FilterSelect } from "../../components/ui/FilterBar";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { useAuth } from "../../auth/useAuth";
import * as tenantsApi from "../../api/tenants";
import * as coverageApi from "../../api/coverage";
import type { AccuracyDashboard, BillingUsage, ProcessingTimeDashboard } from "../../api/tenants";
import { presetRange } from "../../utils/dateRanges";
import { Bars } from "../coverage/CoverageReport";

/** Executive Dashboard (2026-12-23): ONE page for a Tenant Admin - jobs in the ERP and how many
 *  Cargora created (was Productivity & Growth), AI accuracy and processing time (were separate
 *  rows), by branch / Shipment Type, and the month's billing. Every number comes from the
 *  existing endpoints (coverage, dashboard/accuracy, dashboard/processing-time, billing/usage);
 *  nothing new is computed here except the share and the change against the previous period. */

const MODES = ["Air Import", "Air Export", "Sea Import", "Sea Export"];
const num = (n: number | null | undefined) => (n ?? 0).toLocaleString("en-IN");
const pct = (c: number, t: number) => (t ? Math.round((c * 100) / t) : 0);
const inr = (n: number) => `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
function mins(m: number | null | undefined): string {
  if (m == null) return "—";
  if (m < 60) return `${Math.round(m * 10) / 10} min`;
  const h = Math.floor(m / 60);
  return `${h}h ${Math.round(m % 60)}m`;
}
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
/** The same number of days just before [from, to] - what "vs previous period" compares with. */
function previousRange(from: string, to: string): [string, string] {
  const f = new Date(`${from}T00:00:00`), t = new Date(`${to}T00:00:00`);
  const days = Math.round((t.getTime() - f.getTime()) / 86400000) + 1;
  const pt = new Date(f); pt.setDate(pt.getDate() - 1);
  const pf = new Date(pt); pf.setDate(pf.getDate() - days + 1);
  return [iso(pf), iso(pt)];
}

function Change({ now, before, unit = "%" }: { now: number | null | undefined; before: number | null | undefined; unit?: "%" | "pp" }) {
  if (now == null || before == null || (unit === "%" && !before)) return null;
  const d = unit === "pp" ? Math.round((now - before) * 10) / 10 : Math.round(((now - before) * 100) / before);
  if (!d) return null;
  const up = d > 0;
  const Icon = up ? TrendingUp : TrendingDown;
  return (
    <span title="vs the same number of days just before" className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-bold ${up ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>
      <Icon className="h-3 w-3" />{up ? "+" : ""}{d}{unit === "pp" ? " pp" : "%"}
    </span>
  );
}

type PerMode = { mode: string; acc: AccuracyDashboard | null; tat: ProcessingTimeDashboard | null };

export function ExecutiveOverview() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const tenantId = user?.tenant_id ?? "";
  const [[from, to], setRange] = useState<[string, string]>(() => presetRange("this_month")!);
  const [preset, setPreset] = useState("this_month");
  const [branch, setBranch] = useState("");
  const [mode, setMode] = useState("");
  const [cov, setCov] = useState<coverageApi.Coverage | null>(null);
  const [covPrev, setCovPrev] = useState<coverageApi.Coverage | null>(null);
  const [acc, setAcc] = useState<AccuracyDashboard | null>(null);
  const [accPrev, setAccPrev] = useState<AccuracyDashboard | null>(null);
  const [tat, setTat] = useState<ProcessingTimeDashboard | null>(null);
  const [bill, setBill] = useState<BillingUsage | null>(null);
  const [perMode, setPerMode] = useState<PerMode[]>([]);

  useEffect(() => {
    if (!tenantId || !from || !to) return;
    const [pf, pt] = previousRange(from, to);
    const f = { dateFrom: from, dateTo: to, mode: mode || undefined };
    coverageApi.getCoverage(tenantId, from, to, branch, mode).then(setCov).catch(() => setCov(null));
    coverageApi.getCoverage(tenantId, pf, pt, branch, mode).then(setCovPrev).catch(() => setCovPrev(null));
    tenantsApi.getAccuracyDashboard(tenantId, f).then(setAcc).catch(() => setAcc(null));
    tenantsApi.getAccuracyDashboard(tenantId, { dateFrom: pf, dateTo: pt, mode: mode || undefined }).then(setAccPrev).catch(() => setAccPrev(null));
    tenantsApi.getProcessingTimeDashboard(tenantId, f).then(setTat).catch(() => setTat(null));
    const month = to.slice(0, 7);
    tenantsApi.getBillingUsage(tenantId, month === iso(new Date()).slice(0, 7) ? undefined : month).then(setBill).catch(() => setBill(null));
    const modes = mode ? [mode] : MODES;
    Promise.all(modes.map((m) => Promise.all([
      tenantsApi.getAccuracyDashboard(tenantId, { dateFrom: from, dateTo: to, mode: m }).catch(() => null),
      tenantsApi.getProcessingTimeDashboard(tenantId, { dateFrom: from, dateTo: to, mode: m }).catch(() => null),
    ]).then(([a, t]) => ({ mode: m, acc: a, tat: t })))).then(setPerMode);
  }, [tenantId, from, to, branch, mode]);

  const pagesFor = (m: string) => bill?.by_shipment_type.find((s) => s.shipment_type === m);
  const pages = mode ? (pagesFor(mode)?.pages ?? 0) : (bill?.total_pages ?? 0);
  const monthName = bill ? new Date(`${bill.month}-01T00:00:00`).toLocaleString("en-IN", { month: "long", year: "numeric" }) : "";
  const share = cov && cov.total ? pct(cov.cargora, cov.total) : 0;

  return (
    <div className="grid gap-4">
      <FilterBar>
        <DateRangeFilter inline from={from} to={to} preset={preset}
          onChange={(f, t, p) => { setPreset(p); setRange([f, t]); }} />
        <label className="flex items-center gap-2 text-sm font-semibold text-ink">Branch
          <FilterSelect className="w-32" value={branch} onChange={(e) => setBranch(e.target.value)}>
            <option value="">All</option>
            {(cov?.branches ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
          </FilterSelect>
        </label>
        <label className="flex items-center gap-2 text-sm font-semibold text-ink">Shipment Type
          <FilterSelect className="w-40" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="">All</option>
            {MODES.map((m) => <option key={m} value={m}>{m}</option>)}
          </FilterSelect>
        </label>
        {branch && <span className="self-center text-xs text-slate-500">Branch applies to the ERP job numbers; accuracy, time and billing are for every branch.</span>}
      </FilterBar>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        <StatCard tinted tone="brand" icon={<FileText className="h-6 w-6" />} label="Jobs in the ERP" value={num(cov?.total)}
          badge={<Change now={cov?.total} before={covPrev?.total} />} valueCaption="vs the days just before" />
        <StatCard tinted tone="cyan" icon={<Layers className="h-6 w-6" />} label="Pages billed" value={num(pages)}
          valueCaption={monthName ? `${monthName}${mode ? ` · ${mode}` : ""}` : undefined} />
        <StatCard tinted tone="emerald" icon={<Target className="h-6 w-6" />} label="AI Data Accuracy"
          value={acc?.accuracy_pct != null ? `${acc.accuracy_pct}%` : "—"} badge={<Change now={acc?.accuracy_pct} before={accPrev?.accuracy_pct} unit="pp" />} />
        <StatCard tinted tone="violet" icon={<Users className="h-6 w-6" />} label="Clients" value={num(cov?.clients_total)}
          valueCaption={cov ? `${num(cov.clients_never)} never on Cargora` : undefined} />
        <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-6 w-6" />} label="Reached Cargora" value={num(cov?.cargora_received)}
          valueCaption="jobs that came into Cargora" />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5">
          <SectionHeading icon={<Boxes />} title="Productivity – ERP jobs" />
          {cov && cov.total > 0 ? (
            <>
              <p className="mb-4 text-sm text-slate-600">Cargora created {num(cov.cargora)} of {num(cov.total)} jobs in the ERP ({share}%)</p>
              <div className="flex items-center gap-5">
                <div className="relative h-32 w-32 shrink-0 rounded-full"
                  style={{ background: `conic-gradient(var(--color-brand-600) 0 ${share}%, var(--color-accent-500) ${share}% 100%)` }}>
                  <div className="absolute inset-5 flex flex-col items-center justify-center rounded-full bg-white">
                    <span className="text-xl font-bold text-ink">{num(cov.total)}</span><span className="text-xs text-slate-500">jobs</span>
                  </div>
                </div>
                <div className="grid flex-1 gap-2 text-sm">
                  <p className="flex items-center gap-2"><span className="h-3 w-3 rounded-sm bg-brand-600" /><span className="flex-1">Created by Cargora</span><b>{num(cov.cargora)}</b><span className="text-slate-500">({share}%)</span></p>
                  <p className="flex items-center gap-2"><span className="h-3 w-3 rounded-sm bg-accent-500" /><span className="flex-1">Typed by hand</span><b>{num(cov.gap)}</b><span className="text-slate-500">({100 - share}%)</span></p>
                </div>
              </div>
            </>
          ) : <p className="text-sm text-slate-500">No ERP jobs read for these dates yet.</p>}
        </Card>

        <Card className="p-5">
          <SectionHeading icon={<Cpu />} title="AI performance"
            actions={<Link to="/tenant-admin/dashboard/accuracy" className="text-xs font-semibold text-brand-600 hover:text-brand-700">Details</Link>} />
          <dl className="grid gap-2.5 text-sm">
            {([[Target, "Data accuracy", acc?.accuracy_pct != null ? `${acc.accuracy_pct}%` : "—"],
              [FileText, "Documents processed", num(acc?.documents_processed)],
              [Layers, "Fields extracted by AI", num(acc?.fields_extracted_by_ai)],
              [PenLine, "Fields edited by hand", num(acc?.fields_manually_edited)],
              [CheckCircle2, "Completed jobs", num(acc?.jobs_completed)]] as const).map(([Icon, l, v]) => (
              <div key={l} className="flex items-center gap-3 border-b border-slate-100 pb-2 last:border-0">
                <Icon className="h-4 w-4 text-emerald-600" /><dt className="flex-1 text-slate-600">{l}</dt><dd className="font-semibold tabular-nums text-ink">{v}</dd>
              </div>
            ))}
          </dl>
        </Card>

        <Card className="p-5">
          <SectionHeading icon={<Clock />} title="Job processing time"
            actions={<Link to="/tenant-admin/dashboard/processing-time" className="text-xs font-semibold text-brand-600 hover:text-brand-700">Details</Link>} />
          <p className="mb-3 text-sm text-slate-600">Average end to end: <b className="text-ink">{mins(tat?.avg_total_tat_minutes)}</b> over {num(tat?.total_jobs)} jobs</p>
          <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-1.5 text-center">
            {([["Extraction", tat?.avg_extraction_minutes], ["Review (human)", tat?.avg_review_minutes], ["ERP submission", tat?.avg_erp_submission_minutes]] as const).map(([l, v], i) => (
              <div key={l} className="contents">
                {i > 0 && <ArrowRight className="h-4 w-4 text-slate-400" />}
                <div className="rounded-xl bg-cyan-50 px-2 py-3"><p className="text-xs text-cyan-700">{l}</p><p className="text-lg font-bold tabular-nums text-ink">{mins(v)}</p></div>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5">
          <SectionHeading icon={<Building2 />} title="By branch" />
          {cov && cov.by_branch.length ? <Bars rows={cov.by_branch} /> : <p className="text-sm text-slate-500">No ERP jobs for these dates.</p>}
        </Card>
        <Card className="p-5">
          <SectionHeading icon={<Ship />} title="By Shipment Type" />
          {cov && cov.by_stream.length ? <Bars rows={cov.by_stream} /> : <p className="text-sm text-slate-500">No ERP jobs for these dates.</p>}
          <p className="mt-3 flex items-center gap-4 text-xs text-slate-500">
            <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-brand-600" />Created by Cargora</span>
            <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-accent-500" />Typed by hand</span>
          </p>
        </Card>
        <Card className="p-5">
          <SectionHeading icon={<Wallet />} title={`Billing – ${monthName || "this month"}`}
            actions={<Link to="/tenant-admin/billing" className="text-xs font-semibold text-brand-600 hover:text-brand-700">Details</Link>} />
          {bill ? (
            <dl className="grid gap-2 text-sm">
              <div className="flex justify-between"><dt className="text-slate-500">Jobs billed</dt><dd className="font-medium tabular-nums">{num(bill.total_jobs)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Pages billed</dt><dd className="font-medium tabular-nums">{num(bill.total_pages)}</dd></div>
              <div className="flex justify-between border-t border-slate-100 pt-2"><dt className="text-slate-500">Platform fee</dt><dd className="font-medium tabular-nums">{inr(bill.platform_fee)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Processing charges</dt><dd className="font-medium tabular-nums">{inr(bill.usage_charges)}</dd></div>
              <div className="flex justify-between rounded-lg bg-brand-50 px-3 py-2"><dt className="font-semibold text-brand-900">Subtotal (before GST)</dt><dd className="font-semibold tabular-nums text-brand-900">{inr(bill.subtotal)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">GST ({bill.gst_percent}%)</dt><dd className="font-medium tabular-nums">{inr(bill.gst_amount)}</dd></div>
              <div className="flex justify-between rounded-lg bg-brand-600 px-3 py-2.5 text-white"><dt className="font-semibold">Total amount</dt><dd className="font-semibold tabular-nums">{inr(bill.total_amount)}</dd></div>
            </dl>
          ) : <p className="text-sm text-slate-500">No billing for this month yet.</p>}
        </Card>
      </div>

      <Card className="overflow-x-auto p-5">
        <SectionHeading icon={<Ship />} title="Each Shipment Type at a glance" />
        <table className="w-full min-w-[720px] text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs font-semibold text-slate-600">
              <th className="px-3 py-2">Shipment Type</th>
              <th className="px-3 py-2 text-right">Jobs in the ERP</th>
              <th className="px-3 py-2 text-right">Created by Cargora</th>
              <th className="px-3 py-2 text-right">AI accuracy</th>
              <th className="px-3 py-2 text-right">Avg. time (end to end)</th>
              <th className="px-3 py-2 text-right">Jobs billed</th>
              <th className="px-3 py-2 text-right">Pages billed</th>
            </tr>
          </thead>
          <tbody>
            {perMode.map((r) => {
              const c = cov?.by_stream.find((s) => s.name === r.mode);
              const b = pagesFor(r.mode);
              return (
                <tr key={r.mode} className="border-b border-slate-100 last:border-0">
                  <td className="px-3 py-2 font-medium text-ink">{r.mode}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{num(c?.erp)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{num(c?.cargora)} <span className="text-xs text-slate-500">({c ? pct(c.cargora, c.erp) : 0}%)</span></td>
                  <td className="px-3 py-2 text-right tabular-nums">{r.acc?.accuracy_pct != null ? `${r.acc.accuracy_pct}%` : "—"}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{mins(r.tat?.avg_total_tat_minutes)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{num(b?.jobs)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{num(b?.pages)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">Jobs and pages billed are for {monthName || "the month"} (billing is monthly); the rest follow the dates above.</p>
      </Card>

      <div className="flex justify-end">
        <Button variant="secondary" size="sm" onClick={() => navigate("/tenant-admin/coverage")}>Full ERP job report <ArrowRight className="h-4 w-4" /></Button>
      </div>
    </div>
  );
}
