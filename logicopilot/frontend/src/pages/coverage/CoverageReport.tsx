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
          <div className="grid grid-cols-2 gap-0 border-y border-slate-200 sm:grid-cols-5 dark:border-slate-800">
            {[["Jobs in the ERP", d.total, ""], ["Created by Cargora", d.cargora, "text-violet-700 dark:text-violet-300"], ["Typed by hand", d.gap, "text-orange-600"],
              ["Clients never on Cargora", `${d.clients_never} of ${d.clients_total}`, ""], ["Reached Cargora", `${d.cargora_received}`, ""]].map(([l, v, c]) => (
              <div key={l as string} className="py-3 pr-3"><p className={`text-2xl font-bold tabular-nums ${c}`}>{v}</p><p className="text-xs text-slate-500">{l}</p></div>
            ))}
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className={card}><h3 className="mb-3 font-semibold">By branch</h3><Bars rows={d.by_branch} /></div>
            <div className={card}><h3 className="mb-3 font-semibold">By shipment type</h3><Bars rows={d.by_stream} /></div>
          </div>
          <p className="-mt-2 flex gap-4 text-xs text-slate-500"><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-violet-600 align-[-1px]" />created by Cargora</span><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm align-[-1px]" style={{ background: hatch }} />typed by hand</span></p>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
            <div className={`${card} overflow-x-auto`}>
              <h3 className="mb-2 font-semibold">Clients - most typed by hand first</h3>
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
                <h3 className="mb-2 font-semibold">Day by day</h3>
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
            <h3 className="mb-2 font-semibold">By branch and shipment type</h3>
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
