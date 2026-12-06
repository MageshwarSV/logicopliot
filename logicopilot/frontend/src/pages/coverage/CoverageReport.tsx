/** ERP coverage report: every job in the customer's ERP against the jobs Cargora created - by branch,
 *  shipment type, client and day; what reached Cargora; jobs typed by hand although Cargora had them.
 *  Production Support (any customer) and Tenant Admin (their own). Updated by the robot each morning and midday. */
import { Fragment, useEffect, useState } from "react";
import { BadgeCheck, Boxes, CalendarDays, CheckCircle2, Hand, LayoutGrid, Network, Target, Users, Zap } from "lucide-react";
import * as api from "../../api/coverage";
import { apiError } from "../../api/onboardingTemplate";
import { Button } from "../../components/ui/Button";
import { StatCard } from "../../components/ui/Card";
import { DateRangeFilter, FilterBar } from "../../components/ui/FilterBar";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { formatDateTime } from "../../utils/dateTime";
import { presetRange } from "../../utils/dateRanges";

const card = "rounded-xl border border-slate-200 bg-white p-5 shadow-sm";
const pct = (c: number, t: number) => (t ? Math.round((c * 100) / t) : 0);
const tone = (p: number) => (p >= 70 ? "bg-emerald-50 text-emerald-700" : p >= 40 ? "bg-amber-50 text-amber-700" : "bg-accent-50 text-accent-700");
// "Typed by hand" stripes in the logo orange (accent-500 on accent-50) - a pattern, so a style value.
const hatch = "repeating-linear-gradient(135deg, #f86800 0 3px, #fff4ec 3px 7px)";

const Pill = ({ c, t }: { c: number; t: number }) => <span className={`rounded-full px-2 py-0.5 text-xs font-bold ${tone(pct(c, t))}`}>{pct(c, t)}%</span>;

function Bars({ rows }: { rows: { name: string; erp: number; cargora: number; gap: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.erp));
  return (
    <div className="grid gap-2.5">
      {rows.map((r) => (
        <div key={r.name} className="grid grid-cols-[7.5rem_minmax(0,1fr)_6rem] items-center gap-3 text-sm">
          <span className="truncate font-medium" title={r.name}>{r.name}</span>
          <div className="flex h-6 overflow-hidden rounded-md bg-slate-100" style={{ width: `${(r.erp / max) * 100}%` }}>
            {r.cargora > 0 && <span className="flex items-center bg-brand-600 pl-1.5 text-xs font-bold text-white" style={{ flex: r.cargora }}>{r.cargora}</span>}
            {r.gap > 0 && <span className="flex items-center justify-end pr-1.5 text-xs" style={{ flex: r.gap, background: hatch }}><b className="rounded bg-white px-1 text-accent-700">{r.gap}</b></span>}
          </div>
          <span className="text-right text-xs text-slate-500"><b className="text-ink">{r.erp}</b> · <Pill c={r.cargora} t={r.erp} /></span>
        </div>
      ))}
    </div>
  );
}

export function CoverageReport({ tenantId }: { tenantId?: string }) {
  const [d, setD] = useState<api.Coverage | null>(null);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [preset, setPreset] = useState("custom");
  const [error, setError] = useState("");
  const load = (f = from, t = to) => api.getCoverage(tenantId, f, t)
    .then((x) => { setD(x); setFrom(x.from); setTo(x.to); setError(""); })
    .catch((e) => setError(apiError(e, "Could not load the coverage report.")));
  // Opens on This Month (the 1st to today).
  useEffect(() => {
    setD(null); setPreset("this_month");
    const [f, t] = presetRange("this_month")!;
    void load(f, t);
  }, [tenantId]);          // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="grid gap-4">
      <FilterBar>
        <DateRangeFilter from={from} to={to} preset={preset}
          onChange={(f, t, p) => { setPreset(p); if (p !== "custom") void load(f, t); else { setFrom(f); setTo(t); } }} />
        <Button variant="secondary" onClick={() => load()}>Show</Button>
        {d?.latest && <button type="button" className="py-2 text-sm font-medium text-brand-600 hover:text-brand-700" onClick={() => { setPreset("custom"); void load(d.latest!, d.latest!); }}>Latest day ({d.latest})</button>}
        {d && <span className="ml-auto self-center text-xs text-slate-500">Read from the ERP {d.last_read ? formatDateTime(d.last_read) : "not yet"} · updates every morning and midday</span>}
      </FilterBar>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {d && d.total === 0 && <p className={`${card} text-center text-sm text-slate-500`}>No ERP jobs read for these dates yet.</p>}
      {d && d.total > 0 && (
        <>
          <h2 className="text-xl font-bold text-ink">Cargora created {d.cargora} of {d.total} jobs in the ERP ({d.share}%); {d.gap} were typed by hand</h2>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
            <StatCard tinted tone="cyan" icon={<Boxes className="h-6 w-6" />} label="Jobs in the ERP" value={d.total} />
            <StatCard tinted tone="brand" icon={<Zap className="h-6 w-6" />} label="Created by Cargora" value={d.cargora} />
            <StatCard tinted tone="accent" icon={<Hand className="h-6 w-6" />} label="Typed by hand" value={d.gap} />
            <StatCard tinted tone="violet" icon={<Users className="h-6 w-6" />} label="Clients never on Cargora" value={`${d.clients_never} of ${d.clients_total}`} />
            <StatCard tinted tone="emerald" icon={<Target className="h-6 w-6" />} label="Reached Cargora" value={d.cargora_received} />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className={card}><SectionHeading icon={<Network />} title="By branch" /><Bars rows={d.by_branch} /></div>
            <div className={card}><SectionHeading icon={<Boxes />} title="By shipment type" /><Bars rows={d.by_stream} /></div>
          </div>
          <p className="-mt-2 flex gap-4 text-xs text-slate-500"><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-brand-600 align-[-1px]" />created by Cargora</span><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm align-[-1px]" style={{ background: hatch }} />typed by hand</span></p>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
            <div className={`${card} overflow-x-auto`}>
              <SectionHeading icon={<Users />} title="Clients - most typed by hand first" className="mb-2" />
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500"><th className="py-1.5">Client</th><th className="text-right">In ERP</th><th className="text-right">Cargora</th><th className="text-right">By hand</th><th className="text-right">Share</th></tr></thead>
                <tbody>{d.by_client.slice(0, 20).map((c) => (
                  <tr key={c.name} className="border-t border-slate-100">
                    <td className="max-w-[18rem] truncate py-1.5" title={c.name}>{c.name}</td><td className="text-right tabular-nums">{c.erp}</td>
                    <td className="text-right font-semibold tabular-nums text-brand-700">{c.cargora}</td><td className="text-right font-semibold tabular-nums text-accent-600">{c.gap}</td>
                    <td className="text-right"><Pill c={c.cargora} t={c.erp} /></td></tr>))}</tbody>
              </table>
              <p className="mt-2 text-xs text-slate-500">{d.clients_never} of {d.clients_total} clients ({d.clients_never_jobs} jobs) sent nothing through Cargora.</p>
            </div>
            <div className="grid gap-4">
              <div className={card}>
                <SectionHeading icon={<CalendarDays />} title="Day by day" className="mb-2" />
                {d.by_day.map((x) => (
                  <div key={x.day} className="flex items-center justify-between border-t border-slate-100 py-1 text-sm first:border-0 dark:border-slate-800">
                    <span>{x.day}</span><span className="tabular-nums text-slate-500">{x.cargora} of {x.erp}</span><Pill c={x.cargora} t={x.erp} />
                  </div>))}
              </div>
              <div className={card}>
                <SectionHeading icon={<CheckCircle2 />} title="Reached Cargora" className="mb-1" />
                <p className="mt-1 text-sm text-slate-600">{d.cargora_received} jobs came into Cargora in these days; {d.cargora_with_erp_no} went into the ERP with a job number.</p>
                <p className="mt-2 text-sm"><b className="text-accent-600">{d.typed_although_in_cargora_count}</b> ERP jobs were typed by hand although Cargora had the same invoice:</p>
                <ul className="mt-1 max-h-40 overflow-y-auto text-xs text-slate-600">
                  {d.typed_although_in_cargora.map((t) => <li key={t.erp_job_no} className="truncate"><span className="font-mono">{t.erp_job_no}</span> · {t.party_name}</li>)}
                </ul>
              </div>
            </div>
          </div>

          <div className={`${card} overflow-x-auto`}>
            <SectionHeading icon={<LayoutGrid />} title="By branch and shipment type" className="mb-2" />
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="py-1.5">Branch · type</th><th className="text-right">In ERP</th><th className="text-right">Cargora</th><th className="text-right">By hand</th><th className="text-right">Share</th></tr></thead>
              <tbody>{d.by_branch.map((b) => (
                <Fragment key={b.name}>
                  {d.by_branch_stream.filter((x) => x.branch === b.name).map((x) => (
                    <tr key={`${x.branch}-${x.stream}`} className="border-t border-slate-100">
                      <td className="py-1.5">{x.branch} · {x.stream}</td><td className="text-right tabular-nums">{x.erp}</td>
                      <td className="text-right tabular-nums text-brand-700">{x.cargora}</td><td className="text-right tabular-nums text-accent-600">{x.gap}</td>
                      <td className="text-right"><Pill c={x.cargora} t={x.erp} /></td></tr>))}
                </Fragment>))}</tbody>
            </table>
          </div>

          <details className={card}>
            <summary className="flex cursor-pointer items-center gap-2 font-semibold text-ink"><BadgeCheck className="h-5 w-5 text-brand-600" />Jobs typed by hand ({d.gap})</summary>
            <ul className="mt-2 max-h-96 divide-y divide-slate-100 overflow-y-auto text-sm">
              {d.gap_jobs.map((j) => (
                <li key={j.erp_job_no} className="flex flex-wrap gap-x-3 py-1"><span className="font-mono text-xs">{j.erp_job_no}</span>
                  <span className="min-w-0 flex-1 truncate">{j.party_name}</span><span className="text-xs text-slate-500">{j.stream}</span></li>))}
            </ul>
            {d.gap_jobs_more > 0 && <p className="mt-1 text-xs text-slate-500">and {d.gap_jobs_more} more</p>}
          </details>
        </>
      )}
    </div>
  );
}
