/** ERP coverage report: every job in the customer's ERP against the jobs Cargora created - by branch,
 *  shipment type, client and day; what reached Cargora; jobs typed by hand although Cargora had them.
 *  Production Support (any customer) and Tenant Admin (their own). Updated by the robot each morning and midday. */
import { Fragment, useEffect, useState } from "react";
import * as api from "../../api/coverage";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";
import { DATE_PRESETS, presetRange } from "../../utils/dateRanges";

const field = "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900";
const card = "rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";
const pct = (c: number, t: number) => (t ? Math.round((c * 100) / t) : 0);
const tone = (p: number) => (p >= 70 ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
  : p >= 40 ? "bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-200" : "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300");
const hatch = "repeating-linear-gradient(135deg, #e8590c 0 3px, #fff1e8 3px 7px)";

/** Small line icons for the number boxes and section headings (2026-12-06 look). */
const ICON: Record<string, string[]> = {
  layers: ["M12 3 2 8l10 5 10-5-10-5Z", "m2 13 10 5 10-5", "m2 18 10 5 10-5"],
  bolt: ["M13 2 4 14h7l-1 8 9-12h-7l1-8Z"],
  hand: ["M8 13V5.5a1.5 1.5 0 0 1 3 0V12", "M11 11.5v-2a1.5 1.5 0 0 1 3 0V12", "M14 10.5a1.5 1.5 0 0 1 3 0V12", "M17 11.5a1.5 1.5 0 0 1 3 0V16a6 6 0 0 1-6 6h-2a6 6 0 0 1-5-2.7L4 15a1.5 1.5 0 0 1 2.4-1.8L8 15"],
  users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M22 21v-2a4 4 0 0 0-3-3.9", "M16 3.1a4 4 0 0 1 0 7.8"],
  target: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 18a6 6 0 1 0 0-12 6 6 0 0 0 0 12Z", "M12 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z"],
  branch: ["M12 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z", "M5 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z", "M19 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z", "M12 8v4M5 16v-2h14v2"],
  box: ["M21 8 12 3 3 8v8l9 5 9-5V8Z", "m3 8 9 5 9-5", "M12 13v8"],
  calendar: ["M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6Z", "M16 2v4M8 2v4M3 10h18"],
  grid: ["M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"],
};
const Icon = ({ name, className = "h-5 w-5" }: { name: string; className?: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
    {ICON[name].map((d) => <path key={d} d={d} />)}
  </svg>
);
const Heading = ({ icon, children, mb = "mb-3" }: { icon: string; children: React.ReactNode; mb?: string }) => (
  <h3 className={`${mb} flex items-center gap-2 font-semibold`}><span className="text-violet-600 dark:text-violet-300"><Icon name={icon} /></span>{children}</h3>
);

const Pill = ({ c, t }: { c: number; t: number }) => <span className={`rounded-full px-2 py-0.5 text-xs font-bold ${tone(pct(c, t))}`}>{pct(c, t)}%</span>;

function Bars({ rows }: { rows: { name: string; erp: number; cargora: number; gap: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.erp));
  return (
    <div className="grid gap-2.5">
      {rows.map((r) => (
        <div key={r.name} className="grid grid-cols-[7.5rem_minmax(0,1fr)_6rem] items-center gap-3 text-sm">
          <span className="truncate font-medium" title={r.name}>{r.name}</span>
          <div className="flex h-6 overflow-hidden rounded-md bg-slate-100 dark:bg-slate-800" style={{ width: `${(r.erp / max) * 100}%` }}>
            {r.cargora > 0 && <span className="flex items-center bg-violet-600 pl-1.5 text-xs font-bold text-white" style={{ flex: r.cargora }}>{r.cargora}</span>}
            {r.gap > 0 && <span className="flex items-center justify-end pr-1.5 text-xs" style={{ flex: r.gap, background: hatch }}><b className="rounded bg-white px-1 text-orange-700">{r.gap}</b></span>}
          </div>
          <span className="text-right text-xs text-slate-500"><b className="text-slate-900 dark:text-slate-50">{r.erp}</b> · <Pill c={r.cargora} t={r.erp} /></span>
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
      <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
        <span className="font-semibold">Job date</span>
        <select className={field} value={preset} aria-label="Date range"
          onChange={(e) => { setPreset(e.target.value); const r = presetRange(e.target.value); if (r) void load(r[0], r[1]); }}>
          {DATE_PRESETS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <input type="date" className={field} value={from} onChange={(e) => { setFrom(e.target.value); setPreset("custom"); }} />
        <span>to</span>
        <input type="date" className={field} value={to} min={from} onChange={(e) => { setTo(e.target.value); setPreset("custom"); }} />
        <button type="button" className="rounded-lg border border-slate-200 px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-slate-700" onClick={() => load()}>Show</button>
        {d?.latest && <button type="button" className="text-violet-600 hover:underline" onClick={() => { setPreset("custom"); void load(d.latest!, d.latest!); }}>Latest day ({d.latest})</button>}
        {d && <span className="ml-auto text-xs text-slate-500">Read from the ERP {d.last_read ? formatDateTime(d.last_read) : "not yet"} · updates every morning and midday</span>}
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {d && d.total === 0 && <p className={`${card} text-center text-sm text-slate-500`}>No ERP jobs read for these dates yet.</p>}
      {d && d.total > 0 && (
        <>
          <h2 className="text-xl font-bold text-slate-900 dark:text-slate-50">Cargora created {d.cargora} of {d.total} jobs in the ERP ({d.share}%); {d.gap} were typed by hand</h2>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
            {([
              ["Jobs in the ERP", d.total, "layers", "border-indigo-100 bg-indigo-50/60 dark:border-indigo-500/20 dark:bg-indigo-500/10", "text-indigo-600 dark:text-indigo-300", "text-slate-900 dark:text-slate-50"],
              ["Created by Cargora", d.cargora, "bolt", "border-violet-100 bg-violet-50/60 dark:border-violet-500/20 dark:bg-violet-500/10", "text-violet-600 dark:text-violet-300", "text-violet-700 dark:text-violet-300"],
              ["Typed by hand", d.gap, "hand", "border-orange-100 bg-orange-50/60 dark:border-orange-500/20 dark:bg-orange-500/10", "text-orange-500", "text-orange-600"],
              ["Clients never on Cargora", `${d.clients_never} of ${d.clients_total}`, "users", "border-sky-100 bg-sky-50/60 dark:border-sky-500/20 dark:bg-sky-500/10", "text-sky-600 dark:text-sky-300", "text-slate-900 dark:text-slate-50"],
              ["Reached Cargora", `${d.cargora_received}`, "target", "border-emerald-100 bg-emerald-50/60 dark:border-emerald-500/20 dark:bg-emerald-500/10", "text-emerald-600 dark:text-emerald-300", "text-slate-900 dark:text-slate-50"],
            ] as const).map(([l, v, ic, box, icc, vc]) => (
              <div key={l} className={`flex items-center gap-3 rounded-xl border p-3.5 ${box}`}>
                <span className={icc}><Icon name={ic} className="h-8 w-8" /></span>
                <div className="min-w-0"><p className={`text-2xl font-bold leading-tight tabular-nums ${vc}`}>{v}</p><p className="truncate text-xs text-slate-500 dark:text-slate-400">{l}</p></div>
              </div>
            ))}
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className={card}><Heading icon="branch">By branch</Heading><Bars rows={d.by_branch} /></div>
            <div className={card}><Heading icon="box">By shipment type</Heading><Bars rows={d.by_stream} /></div>
          </div>
          <p className="-mt-2 flex gap-4 text-xs text-slate-500"><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-violet-600 align-[-1px]" />created by Cargora</span><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm align-[-1px]" style={{ background: hatch }} />typed by hand</span></p>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
            <div className={`${card} overflow-x-auto`}>
              <Heading icon="users" mb="mb-2">Clients - most typed by hand first</Heading>
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500"><th className="py-1.5">Client</th><th className="text-right">In ERP</th><th className="text-right">Cargora</th><th className="text-right">By hand</th><th className="text-right">Share</th></tr></thead>
                <tbody>{d.by_client.slice(0, 20).map((c) => (
                  <tr key={c.name} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="max-w-[18rem] truncate py-1.5" title={c.name}>{c.name}</td><td className="text-right tabular-nums">{c.erp}</td>
                    <td className="text-right font-semibold tabular-nums text-violet-700 dark:text-violet-300">{c.cargora}</td><td className="text-right font-semibold tabular-nums text-orange-600">{c.gap}</td>
                    <td className="text-right"><Pill c={c.cargora} t={c.erp} /></td></tr>))}</tbody>
              </table>
              <p className="mt-2 text-xs text-slate-500">{d.clients_never} of {d.clients_total} clients ({d.clients_never_jobs} jobs) sent nothing through Cargora.</p>
            </div>
            <div className="grid gap-4">
              <div className={card}>
                <Heading icon="calendar" mb="mb-2">Day by day</Heading>
                {d.by_day.map((x) => (
                  <div key={x.day} className="flex items-center justify-between border-t border-slate-100 py-1 text-sm first:border-0 dark:border-slate-800">
                    <span>{x.day}</span><span className="tabular-nums text-slate-500">{x.cargora} of {x.erp}</span><Pill c={x.cargora} t={x.erp} />
                  </div>))}
              </div>
              <div className={card}>
                <h3 className="font-semibold">Reached Cargora</h3>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{d.cargora_received} jobs came into Cargora in these days; {d.cargora_with_erp_no} went into the ERP with a job number.</p>
                <p className="mt-2 text-sm"><b className="text-orange-600">{d.typed_although_in_cargora_count}</b> ERP jobs were typed by hand although Cargora had the same invoice:</p>
                <ul className="mt-1 max-h-40 overflow-y-auto text-xs text-slate-600 dark:text-slate-300">
                  {d.typed_although_in_cargora.map((t) => <li key={t.erp_job_no} className="truncate"><span className="font-mono">{t.erp_job_no}</span> · {t.party_name}</li>)}
                </ul>
              </div>
            </div>
          </div>

          <div className={`${card} overflow-x-auto`}>
            <Heading icon="grid" mb="mb-2">By branch and shipment type</Heading>
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="py-1.5">Branch · type</th><th className="text-right">In ERP</th><th className="text-right">Cargora</th><th className="text-right">By hand</th><th className="text-right">Share</th></tr></thead>
              <tbody>{d.by_branch.map((b) => (
                <Fragment key={b.name}>
                  {d.by_branch_stream.filter((x) => x.branch === b.name).map((x) => (
                    <tr key={`${x.branch}-${x.stream}`} className="border-t border-slate-100 dark:border-slate-800">
                      <td className="py-1.5">{x.branch} · {x.stream}</td><td className="text-right tabular-nums">{x.erp}</td>
                      <td className="text-right tabular-nums text-violet-700 dark:text-violet-300">{x.cargora}</td><td className="text-right tabular-nums text-orange-600">{x.gap}</td>
                      <td className="text-right"><Pill c={x.cargora} t={x.erp} /></td></tr>))}
                </Fragment>))}</tbody>
            </table>
          </div>

          <details className={card}>
            <summary className="cursor-pointer font-semibold">Jobs typed by hand ({d.gap})</summary>
            <ul className="mt-2 max-h-96 divide-y divide-slate-100 overflow-y-auto text-sm dark:divide-slate-800">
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
