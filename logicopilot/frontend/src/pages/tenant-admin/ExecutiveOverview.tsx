import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight, Building2, Coins, FileText, Info, Layers, Plane, Ship, Target, Timer, Wallet,
} from "lucide-react";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { DateRangeFilter, FilterBar, FilterSelect } from "../../components/ui/FilterBar";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { useAuth } from "../../auth/useAuth";
import * as tenantsApi from "../../api/tenants";
import * as coverageApi from "../../api/coverage";
import type { AccuracyDashboard, BillingUsage, ProcessingTimeDashboard } from "../../api/tenants";
import { presetRange } from "../../utils/dateRanges";

/** Dashboard (was "Executive Dashboard", 2026-12-23): ONE page for a Tenant Admin - jobs in the ERP and how many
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
/** "~1 hour", "~25 min" - the headline turnaround, rounded the way people say it. */
function about(m: number | null | undefined): string {
  if (m == null) return "—";
  if (m < 60) return `~${Math.max(1, Math.round(m))} min`;
  const h = Math.round(m / 60);
  return `~${h} hour${h === 1 ? "" : "s"}`;
}

/** Headline card tones - the logo colours only (brand blue, cyan, ink, accent orange). */
const TONE = {
  brand: { box: "border-brand-200 bg-gradient-to-br from-brand-50 to-brand-100", icon: "bg-white text-brand-600" },
  cyan: { box: "border-cyan-200 bg-gradient-to-br from-cyan-50 to-cyan-100", icon: "bg-white text-cyan-700" },
  ink: { box: "border-brand-800 bg-gradient-to-br from-brand-800 to-ink text-white", icon: "bg-white/10 text-cyan-300" },
  accent: { box: "border-accent-200 bg-gradient-to-br from-accent-50 to-accent-100", icon: "bg-white text-accent-600" },
} as const;

/** One headline card (the user's design, 2026-12-23). `side` sits to the right, after a divider. */
function Tile({ tone, icon, title, note, value, caption, side, className = "" }: {
  tone: keyof typeof TONE; icon: React.ReactNode; title: string; note?: string; value: string; caption?: string;
  side?: React.ReactNode; className?: string;
}) {
  const t = TONE[tone];
  const dark = tone === "ink";
  return (
    <div className={`flex gap-5 rounded-2xl border p-5 shadow-sm ${t.box} ${className}`}>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex items-center gap-3">
          <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl shadow-sm ${t.icon}`}>{icon}</span>
          <span className={`text-base font-bold ${dark ? "text-white" : "text-ink"}`}>{title}{note && <span className={`ml-1 text-xs font-semibold ${dark ? "text-brand-200" : "text-slate-600"}`}>({note})</span>}</span>
        </div>
        <p className={`mt-1 text-center text-3xl font-extrabold tabular-nums ${dark ? "text-white" : "text-ink"}`}>{value}</p>
        {caption && <p className={`text-center text-sm font-medium ${dark ? "text-brand-200" : "text-slate-600"}`}>{caption}</p>}
      </div>
      {side && <div className="flex flex-col justify-center gap-2 border-l border-white/20 pl-5">{side}</div>}
    </div>
  );
}

const SharePill = ({ c, t }: { c: number; t: number }) => (
  <span className="rounded-full bg-accent-50 px-2 py-0.5 text-xs font-bold tabular-nums text-accent-700">{pct(c, t)}%</span>
);

type Row = { name: string; erp: number; cargora: number; gap: number };

/** By branch: one bar per branch (jobs in the ERP), with Cargora's share. */
function BranchBars({ rows }: { rows: Row[] }) {
  const max = Math.max(1, ...rows.map((r) => r.erp));
  return (
    <div className="grid gap-2.5">
      {rows.map((r) => (
        <div key={r.name} className="grid grid-cols-[3.5rem_minmax(0,1fr)_3.5rem_3rem] items-center gap-3 text-sm">
          <span className="truncate font-medium text-ink" title={r.name}>{r.name}</span>
          <div className="h-3 overflow-hidden rounded-full bg-brand-50">
            <div className="h-full rounded-full bg-brand-600" style={{ width: `${(r.erp / max) * 100}%` }} />
          </div>
          <span className="text-right font-semibold tabular-nums text-ink">{num(r.erp)}</span>
          <span className="text-right"><SharePill c={r.cargora} t={r.erp} /></span>
        </div>
      ))}
    </div>
  );
}

/** By Shipment Type: Created by Cargora (blue) next to Typed by hand (orange). */
function TypeBars({ rows }: { rows: Row[] }) {
  const max = Math.max(1, ...rows.map((r) => r.erp));
  return (
    <div className="grid gap-3">
      {rows.map((r) => (
        <div key={r.name} className="grid grid-cols-[5.5rem_minmax(0,1fr)_3.5rem_3rem] items-center gap-3 text-sm">
          <span className="truncate font-medium text-ink" title={r.name}>{r.name}</span>
          <div className="h-7 rounded-lg bg-brand-50">
            <div className="flex h-full overflow-hidden rounded-lg" style={{ width: `${(r.erp / max) * 100}%` }}>
              {r.cargora > 0 && <span className="flex items-center bg-brand-600 px-2 text-xs font-bold text-white" style={{ flex: r.cargora }}>{num(r.cargora)}</span>}
              {r.gap > 0 && <span className="flex items-center justify-end bg-accent-400 px-2 text-xs font-bold text-white" style={{ flex: r.gap }}>{num(r.gap)}</span>}
            </div>
          </div>
          <span className="text-right font-semibold tabular-nums text-ink">{num(r.erp)}</span>
          <span className="text-right"><SharePill c={r.cargora} t={r.erp} /></span>
        </div>
      ))}
    </div>
  );
}

const STEPS = [["Extraction", "avg_extraction_minutes"], ["Review (human)", "avg_review_minutes"], ["ERP submission", "avg_erp_submission_minutes"]] as const;
const DETAILS = "inline-flex items-center gap-1 text-xs font-semibold text-brand-600 hover:text-brand-700";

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
  const [acc, setAcc] = useState<AccuracyDashboard | null>(null);
  const [tat, setTat] = useState<ProcessingTimeDashboard | null>(null);
  const [bill, setBill] = useState<BillingUsage | null>(null);
  const [perMode, setPerMode] = useState<PerMode[]>([]);

  useEffect(() => {
    if (!tenantId || !from || !to) return;
    const f = { dateFrom: from, dateTo: to, mode: mode || undefined };
    coverageApi.getCoverage(tenantId, from, to, branch, mode).then(setCov).catch(() => setCov(null));
    tenantsApi.getAccuracyDashboard(tenantId, f).then(setAcc).catch(() => setAcc(null));
    // TAT: only jobs that went into the ERP on their own, first time (never failed).
    tenantsApi.getProcessingTimeDashboard(tenantId, { ...f, autoFirstTime: true }).then(setTat).catch(() => setTat(null));
    const month = to.slice(0, 7);
    tenantsApi.getBillingUsage(tenantId, month === iso(new Date()).slice(0, 7) ? undefined : month).then(setBill).catch(() => setBill(null));
    const modes = mode ? [mode] : MODES;
    Promise.all(modes.map((m) => Promise.all([
      tenantsApi.getAccuracyDashboard(tenantId, { dateFrom: from, dateTo: to, mode: m }).catch(() => null),
      tenantsApi.getProcessingTimeDashboard(tenantId, { dateFrom: from, dateTo: to, mode: m, autoFirstTime: true }).catch(() => null),
    ]).then(([a, t]) => ({ mode: m, acc: a, tat: t })))).then(setPerMode);
  }, [tenantId, from, to, branch, mode]);

  const pagesFor = (m: string) => bill?.by_shipment_type.find((s) => s.shipment_type === m);
  const monthName = bill ? new Date(`${bill.month}-01T00:00:00`).toLocaleString("en-IN", { month: "long", year: "numeric" }) : "";

  return (
    <div className="grid gap-5">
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

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-[1fr_1fr_1.6fr_1fr]">
        <Tile tone="brand" icon={<Layers className="h-6 w-6" />} title="Jobs"
          value={`${num(cov?.cargora_received)} / ${num(cov?.total)}`} caption="Cargora / ERP" />
        <Tile tone="cyan" icon={<Coins className="h-6 w-6" />} title="Amount" note="Before Tax"
          value={bill ? inr(Math.round(bill.subtotal)) : "—"} caption={monthName || undefined} />
        <Tile tone="ink" icon={<Timer className="h-6 w-6" />} title="TAT"
          value={about(tat?.avg_total_tat_minutes)} caption="Avg. turnaround time"
          side={STEPS.map(([l, k]) => (
            <div key={l} className="flex items-center justify-between gap-3 text-sm">
              <span className="whitespace-nowrap text-brand-100">{l}</span>
              <span className="whitespace-nowrap rounded-full bg-white/10 px-2.5 py-0.5 font-bold tabular-nums text-white">{mins(tat?.[k])}</span>
            </div>
          ))} />
        <Tile tone="accent" icon={<Target className="h-6 w-6" />} title="Data Accuracy"
          value={acc?.accuracy_pct != null ? `${acc.accuracy_pct}%` : "—"} caption="AI fields not changed by hand" />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5">
          <SectionHeading icon={<Building2 />} title="By branch" />
          {cov && cov.by_branch.length ? <BranchBars rows={cov.by_branch} /> : <p className="text-sm text-slate-500">No ERP jobs for these dates.</p>}
        </Card>
        <Card className="p-5">
          <SectionHeading icon={<Ship />} title="By Shipment Type" />
          {cov && cov.by_stream.length ? <TypeBars rows={cov.by_stream} /> : <p className="text-sm text-slate-500">No ERP jobs for these dates.</p>}
          <p className="mt-4 flex items-center gap-5 text-xs text-slate-600">
            <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-brand-600" />Created by Cargora</span>
            <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-accent-400" />Typed by hand</span>
          </p>
        </Card>
        <Card className="p-5">
          <SectionHeading icon={<Wallet />} title={`Billing – ${monthName || "this month"}`}
            actions={<Link to="/tenant-admin/billing" className={DETAILS}>Details <ArrowRight className="h-3.5 w-3.5" /></Link>} />
          {bill ? (
            <dl className="grid gap-0 text-sm">
              {([["Jobs billed", num(bill.total_jobs)], ["Pages billed", num(bill.total_pages)],
                ["Platform fee", inr(bill.platform_fee)], ["Processing charges", inr(bill.usage_charges)]] as const).map(([l, v]) => (
                <div key={l} className="flex justify-between border-b border-slate-100 px-1 py-1.5"><dt className="text-slate-600">{l}</dt><dd className="font-medium tabular-nums text-ink">{v}</dd></div>
              ))}
              <div className="my-1.5 flex justify-between rounded-lg bg-brand-50 px-3 py-2"><dt className="font-semibold text-brand-900">Subtotal (before GST)</dt><dd className="font-semibold tabular-nums text-brand-900">{inr(bill.subtotal)}</dd></div>
              <div className="flex justify-between px-1 py-1.5"><dt className="text-slate-600">GST ({bill.gst_percent}%)</dt><dd className="font-medium tabular-nums text-ink">{inr(bill.gst_amount)}</dd></div>
              <div className="mt-1.5 flex justify-between rounded-xl bg-brand-600 px-4 py-3 text-white shadow-sm"><dt className="font-semibold">Total amount</dt><dd className="font-bold tabular-nums">{inr(bill.total_amount)}</dd></div>
            </dl>
          ) : <p className="text-sm text-slate-500">No billing for this month yet.</p>}
        </Card>
      </div>

      <Card className="overflow-x-auto p-5">
        <SectionHeading icon={<Layers />} title="Each Shipment Type at a glance" />
        <table className="w-full min-w-[760px] text-sm">
          <thead>
            <tr className="bg-brand-50 text-left text-xs font-semibold text-ink">
              <th className="rounded-l-lg px-4 py-3">Shipment Type</th>
              <th className="px-4 py-3 text-right">Jobs in the ERP</th>
              <th className="px-4 py-3 text-right">Created by Cargora</th>
              <th className="px-4 py-3 text-right">AI accuracy</th>
              <th className="px-4 py-3 text-right" title="Jobs that went into the ERP on their own, first time">Avg. TAT<span className="block font-normal text-slate-500">(auto, first time)</span></th>
              <th className="px-4 py-3 text-right">Jobs billed</th>
              <th className="rounded-r-lg px-4 py-3 text-right">Pages billed</th>
            </tr>
          </thead>
          <tbody>
            {perMode.map((r) => {
              const c = cov?.by_stream.find((s) => s.name === r.mode);
              const b = pagesFor(r.mode);
              const Icon = r.mode.startsWith("Air") ? Plane : Ship;
              return (
                <tr key={r.mode} className="border-b border-slate-100">
                  <td className="px-4 py-2.5 font-semibold text-ink"><span className="flex items-center gap-2.5"><Icon className="h-4 w-4 text-brand-600" />{r.mode}</span></td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{num(c?.erp)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{num(c?.cargora)} <span className="text-xs text-slate-500">({c ? pct(c.cargora, c.erp) : 0}%)</span></td>
                  <td className="px-4 py-2.5 text-right font-semibold tabular-nums text-emerald-700">{r.acc?.accuracy_pct != null ? `${r.acc.accuracy_pct}%` : "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{mins(r.tat?.avg_total_tat_minutes)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{num(b?.jobs)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{num(b?.pages)}</td>
                </tr>
              );
            })}
            {!mode && (
              <tr className="bg-brand-50 font-bold text-ink">
                <td className="rounded-l-lg px-4 py-3">Total</td>
                <td className="px-4 py-3 text-right tabular-nums">{num(cov?.total)}</td>
                <td className="px-4 py-3 text-right tabular-nums">{num(cov?.cargora)} <span className="text-xs font-semibold text-slate-500">({cov ? pct(cov.cargora, cov.total) : 0}%)</span></td>
                <td className="px-4 py-3 text-right tabular-nums">{acc?.accuracy_pct != null ? `${acc.accuracy_pct}%` : "—"}</td>
                <td className="px-4 py-3 text-right tabular-nums">{about(tat?.avg_total_tat_minutes)}</td>
                <td className="px-4 py-3 text-right tabular-nums">{num(bill?.total_jobs)}</td>
                <td className="rounded-r-lg px-4 py-3 text-right tabular-nums">{num(bill?.total_pages)}</td>
              </tr>
            )}
          </tbody>
        </table>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-2 text-xs text-slate-500"><Info className="h-4 w-4" />Jobs and pages billed are for {monthName || "the month"} (billing is monthly); the rest follow the dates above.</p>
          <Button variant="secondary" size="sm" onClick={() => navigate("/tenant-admin/coverage")}><FileText className="h-4 w-4" />Full ERP job report <ArrowRight className="h-4 w-4" /></Button>
        </div>
      </Card>
    </div>
  );
}
