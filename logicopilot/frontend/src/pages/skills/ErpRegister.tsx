/** Super Admin > ERP & Integrations > ERP Job Register (was Skill Studio until 16 Dec 2026): every job in the customer's ERP (from Live IMPEX's Pending Jobs /
 *  Completed Jobs reports) against the jobs Cargora created - the gap is the work still made by hand.
 *  Filled today by uploading the reports' Excel export; the learning robot will fill it later. */
import { Fragment, useEffect, useState } from "react";
import * as api from "../../api/erpRegister";
import { apiError } from "../../api/onboardingTemplate";
import { DATE_PRESETS, presetRange } from "../../utils/dateRanges";
import { QuotationReadCard } from "./QuotationReadCard";
import { RegisterJobsTable } from "./RegisterJobsTable";

const field = "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm focus:border-brand-400 focus:outline-none dark:border-slate-700 dark:bg-slate-900";
const pctTone = (p: number) => (p >= 70 ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
  : p >= 40 ? "bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-200" : "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300");
const pct = (c: number, t: number) => (t ? Math.round((c * 100) / t) : 0);
const hatch = "repeating-linear-gradient(135deg, #e8590c 0 3px, #fff1e8 3px 7px)";

// A run's error keeps the end of the robot's output; its reason is the "...Error: ..." line near the end
// (e.g. "TimeoutError: Page.wait_for_selector: Timeout 30000ms exceeded."), not the first line.
function errorReason(error: string): string {
  const lines = error.split("\n").map((l) => l.trim()).filter(Boolean);
  return [...lines].reverse().find((l) => /^[A-Za-z_.]*(Error|Exception)\b/.test(l)) ?? lines[lines.length - 1] ?? error;
}

export function ErpRegister() {
  const [tenants, setTenants] = useState<{ id: string; name: string; rows: number }[]>([]);
  const [tenant, setTenant] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [preset, setPreset] = useState("custom");
  const [data, setData] = useState<api.RegisterSummary | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [robot, setRobot] = useState<{ runs: api.RegisterRun[]; scheduled: boolean; hours: number[]; times?: string[] } | null>(null);
  const loadRuns = () => { if (tenant) api.getRegisterRuns(tenant).then(setRobot).catch(() => setRobot(null)); };
  useEffect(() => { loadRuns(); }, [tenant]);                           // eslint-disable-line react-hooks/exhaustive-deps
  const going = robot?.runs.find((r) => r.status === "requested" || r.status === "running");
  useEffect(() => {                                                     // follow a robot run until it ends
    if (!going) return;
    const t = window.setInterval(() => { loadRuns(); load(); }, 10000);
    return () => window.clearInterval(t);
  }, [going?.id, going?.status]);                                       // eslint-disable-line react-hooks/exhaustive-deps
  const [again, setAgain] = useState(false);
  const readNow = async () => {
    const f = from || data?.latest || "";
    if (!tenant || !f) return;
    setError(""); setNote("");
    try {
      const r = await api.readFromErp(tenant, f, to || f, again);
      const skip = r.skipped?.length ? ` ${r.skipped.length} day(s) already read are skipped.` : "";
      setNote(`Asked the robot to read ${f}${to && to !== f ? ` to ${to}` : ""} from Live IMPEX - it starts within a minute.${skip}`);
      setAgain(false); loadRuns();
    }
    catch (e) { setError(apiError(e, "Could not start the robot.")); }
  };
  const stopNow = async () => {
    if (!going || !window.confirm("Stop the robot? The days it has read so far are kept.")) return;
    try { await api.stopRegisterRun(going.id); setNote("Stopping - the robot ends at its next branch (within a minute or two) and logs out. Days read so far are kept; Read again later reads only the rest."); loadRuns(); }
    catch (e) { setError(apiError(e, "Could not stop the robot.")); }
  };
  const flipSchedule = async (on: boolean) => {
    try { const r = await api.setRegisterSchedule(tenant, on); setRobot((x) => x && { ...x, scheduled: r.scheduled, hours: r.hours, times: r.times }); }
    catch (e) { setError(apiError(e, "Could not change the schedule.")); }
  };

  useEffect(() => {
    api.getRegisterTenants().then((ts) => {
      setTenants(ts);
      const first = ts.find((t) => t.rows > 0) || ts[0];
      if (first) setTenant(first.id);
    }).catch((e) => setError(apiError(e, "Could not load the customers.")));
  }, []);
  const load = (f = from, t = to) => {
    if (!tenant) return;
    setError("");
    api.getRegisterSummary(tenant, f, t).then((s) => { setData(s); setFrom(s.from); setTo(s.to); })
      .catch((e) => setError(apiError(e, "Could not load the register.")));
  };
  useEffect(() => { if (tenant) load("", ""); }, [tenant]);           // eslint-disable-line react-hooks/exhaustive-deps

  const upload = async (files: FileList | null) => {
    if (!files || !tenant) return;
    setBusy(true); setNote(""); setError("");
    try {
      const parts: string[] = [];
      for (const f of Array.from(files)) {
        const r = await api.uploadRegister(tenant, f);
        parts.push(`${f.name}: ${r.read} jobs (${r.added} new, ${r.updated} updated), ${r.matched} matched to Cargora${r.from ? `, ${r.from}${r.to !== r.from ? ` to ${r.to}` : ""}` : ""}`);
      }
      setNote(parts.join(" · "));
      load("", "");
    } catch (e) { setError(apiError(e, "Could not read that file.")); } finally { setBusy(false); }
  };

  const maxStream = Math.max(1, ...(data?.by_stream || []).map((s) => s.erp));
  return (
    <section className="grid gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">ERP job register</h2>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">Every job in the customer's ERP against the jobs Cargora created. The gap is work still made by hand in the ERP.
            Upload Live IMPEX's <b>Pending Jobs</b> and <b>Completed Jobs</b> reports (Reports › Custom Clearing, Branch: Check All, Show All, Excel).</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select className={field} value={tenant} onChange={(e) => setTenant(e.target.value)} aria-label="Customer">
            {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}{t.rows ? ` (${t.rows})` : ""}</option>)}
          </select>
          <label className={`cursor-pointer rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-700 ${busy ? "opacity-60" : ""}`}>
            {busy ? "Reading…" : "Upload report Excel"}
            <input type="file" multiple accept=".xls,.xlsx,.csv,.html,.htm" className="hidden" disabled={busy || !tenant}
              onChange={(e) => { void upload(e.target.files); e.target.value = ""; }} />
          </label>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm dark:border-slate-800 dark:bg-slate-900">
        <span className="font-semibold">🤖 Robot</span>
        <button type="button" disabled={!!going || !tenant} onClick={readNow}
          className="rounded-lg border border-brand-200 bg-brand-50 px-3 py-1.5 font-semibold text-brand-800 hover:bg-brand-100 disabled:opacity-50 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-200">
          {going ? (going.stopping ? "Stopping…" : `Reading… (${going.status})`) : "Read from Live IMPEX"}
        </button>
        {going && !going.stopping && (
          <button type="button" onClick={stopNow}
            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 font-semibold text-rose-700 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
            ■ Stop
          </button>
        )}
        {!going && (
          <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300" title="Days already read are skipped. Tick to read them once more.">
            <input type="checkbox" className="h-3.5 w-3.5 rounded border-slate-300 text-brand-600" checked={again} onChange={(e) => setAgain(e.target.checked)} />
            Read again
          </label>
        )}
        <span className="text-xs text-slate-500">reads Pending + Completed Jobs for the dates below; days already read are skipped (spare read-only login; never beside a learning run)</span>
        <label className="ml-auto flex items-center gap-2">
          <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={!!robot?.scheduled}
            onChange={(e) => void flipSchedule(e.target.checked)} />
          Every day at {robot?.times?.length ? robot.times.join(", ") : (robot?.hours || [6, 13]).map((h) => `${String(h).padStart(2, "0")}:00`).join(" and ")}
        </label>
        {robot && robot.runs.length > 0 && (
          <span className="w-full text-xs text-slate-500">Last runs: {robot.runs.slice(0, 3).map((r) => (
            <span key={r.id} className={`mr-3 ${r.status === "failed" ? "text-rose-600" : r.status === "stopped" ? "text-amber-600" : ""}`} title={r.error || ""}>
              {r.from}{r.to !== r.from ? `–${r.to}` : ""} {r.stopping ? "stopping" : r.status}{r.status === "done" || r.status === "stopped" ? ` (${(r.counts.pending ?? 0) + (r.counts.completed ?? 0)} jobs${r.skipped ? `, ${r.skipped} day(s) skipped - read before` : ""})` : ""}{(r.status === "failed" || r.status === "stopped") && r.error ? `: ${errorReason(r.error).slice(0, 120)}` : ""}
            </span>))}</span>
        )}
      </div>
      {tenant && <QuotationReadCard tenant={tenant} />}
      {note && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-200">{note}</p>}
      {error && <p className="text-sm text-rose-600">{error}</p>}

      {data && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
            <span className="font-semibold">Job date</span>
            <select className={field} value={preset} aria-label="Date range"
              onChange={(e) => { setPreset(e.target.value); const r = presetRange(e.target.value); if (r) load(r[0], r[1]); }}>
              {DATE_PRESETS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select>
            <input type="date" className={field} value={from} onChange={(e) => { setFrom(e.target.value); setPreset("custom"); }} />
            <span>to</span>
            <input type="date" className={field} value={to} min={from} onChange={(e) => { setTo(e.target.value); setPreset("custom"); }} />
            <button type="button" className="rounded-lg border border-slate-200 px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-slate-700" onClick={() => load()}>Show</button>
            <button type="button" className="text-brand-600 hover:underline" onClick={() => { setPreset("custom"); load(data.latest, data.latest); }}>Latest day ({data.latest})</button>
          </div>

          {data.total === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500 dark:border-slate-700">No ERP jobs in the register for these dates yet. Upload the two reports for a day to see the gap.</p>
          ) : (
            <>
              <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">Cargora created {data.cargora} of {data.total} ERP jobs ({data.share}%); {data.gap} were made by hand</h3>
              <div className="grid grid-cols-2 gap-0 border-y border-slate-200 sm:grid-cols-4 dark:border-slate-800">
                {[["Jobs in the ERP", data.total, "text-slate-900 dark:text-slate-50"], ["Created by Cargora", data.cargora, "text-brand-700 dark:text-brand-300"],
                  ["Made by hand (the gap)", data.gap, "text-orange-600 dark:text-orange-300"], ["Cargora's share", `${data.share}%`, "text-slate-900 dark:text-slate-50"]].map(([l, v, c]) => (
                  <div key={l as string} className="py-3 pr-3"><p className={`text-3xl font-bold tabular-nums ${c}`}>{v}</p><p className="text-sm text-slate-500">{l}</p></div>
                ))}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="font-semibold text-slate-900 dark:text-slate-50">By shipment type</h4>
                  <span className="flex gap-4 text-xs text-slate-500"><span><i className="mr-1 inline-block h-3 w-3 rounded-sm bg-brand-600 align-[-2px]" />Created by Cargora</span>
                    <span><i className="mr-1 inline-block h-3 w-3 rounded-sm align-[-2px]" style={{ background: hatch }} />Made by hand</span></span>
                </div>
                <div className="mt-3 grid gap-3">
                  {data.by_stream.map((s) => (
                    <div key={s.name} className="grid grid-cols-[8rem_minmax(0,1fr)_6.5rem] items-center gap-3 text-sm">
                      <span className="font-medium">{s.name}</span>
                      <div className="flex h-7 overflow-hidden rounded-md bg-slate-100 dark:bg-slate-800" style={{ width: `${(s.erp / maxStream) * 100}%` }}>
                        {s.cargora > 0 && <span className="flex items-center bg-brand-600 pl-2 text-xs font-bold text-white" style={{ flex: s.cargora }}>{s.cargora}</span>}
                        {s.gap > 0 && <span className="flex items-center justify-end pr-2 text-xs font-bold" style={{ flex: s.gap, background: hatch }}><b className="rounded bg-white px-1.5 text-orange-700">{s.gap}</b></span>}
                      </div>
                      <span className="text-right text-xs text-slate-500"><b className="block text-base text-slate-900 dark:text-slate-50">{s.erp}</b>{pct(s.cargora, s.erp)}% Cargora</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
                <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                  <table className="w-full text-sm">
                    <thead><tr className="border-b border-slate-100 text-left text-xs text-slate-500 dark:border-slate-800">
                      <th className="px-3 py-2">Branch / shipment type</th><th className="px-3 py-2 text-right">In the ERP</th><th className="px-3 py-2 text-right">By Cargora</th><th className="px-3 py-2 text-right">Gap</th><th className="px-3 py-2 text-right">Share</th></tr></thead>
                    <tbody>
                      {data.by_branch.map((b) => (
                        <Fragment key={b.name}>{data.by_branch_stream.filter((x) => x.branch === b.name).map((x) => (
                          <tr key={`${x.branch}-${x.stream}`} className="border-b border-slate-50 dark:border-slate-800">
                            <td className="px-3 py-1.5">{x.branch} · {x.stream}</td><td className="px-3 py-1.5 text-right tabular-nums">{x.erp}</td>
                            <td className="px-3 py-1.5 text-right font-semibold tabular-nums text-brand-700 dark:text-brand-300">{x.cargora}</td>
                            <td className="px-3 py-1.5 text-right font-semibold tabular-nums text-orange-600">{x.gap}</td>
                            <td className="px-3 py-1.5 text-right"><span className={`rounded-full px-2 py-0.5 text-xs font-bold ${pctTone(pct(x.cargora, x.erp))}`}>{pct(x.cargora, x.erp)}%</span></td>
                          </tr>))}
                          <tr key={`${b.name}-total`} className="border-b-2 border-slate-300 font-bold dark:border-slate-600">
                            <td className="px-3 py-1.5">{b.name} total</td><td className="px-3 py-1.5 text-right tabular-nums">{b.erp}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums text-brand-700 dark:text-brand-300">{b.cargora}</td><td className="px-3 py-1.5 text-right tabular-nums text-orange-600">{b.gap}</td>
                            <td className="px-3 py-1.5 text-right"><span className={`rounded-full px-2 py-0.5 text-xs ${pctTone(pct(b.cargora, b.erp))}`}>{pct(b.cargora, b.erp)}%</span></td></tr></Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                  <h4 className="font-semibold text-slate-900 dark:text-slate-50">Made by hand ({data.gap})</h4>
                  <p className="text-xs text-slate-500">ERP jobs with no Cargora job: why did each not come through Cargora?</p>
                  <ul className="mt-2 max-h-96 divide-y divide-slate-100 overflow-y-auto text-sm dark:divide-slate-800">
                    {data.gap_jobs.map((j) => (
                      <li key={j.erp_job_no} className="flex flex-wrap items-baseline justify-between gap-x-3 py-1.5">
                        <span className="font-mono text-xs">{j.erp_job_no}</span>
                        <span className="min-w-0 flex-1 truncate text-slate-600 dark:text-slate-300" title={j.party_name}>{j.party_name}</span>
                        <span className="text-xs text-slate-500">{j.stream}{j.be_sb_no ? ` · BE/SB ${j.be_sb_no}` : ""}{j.quotation ? ` · ${j.quotation} / ${j.quotation_branch || "?"}` : ""}</span>
                      </li>))}
                  </ul>
                  {data.gap_jobs_more > 0 && <p className="mt-2 text-xs text-slate-500">and {data.gap_jobs_more} more</p>}
                </div>
              </div>
            </>
          )}
        </>
      )}
      {tenant && <RegisterJobsTable tenantId={tenant} />}
    </section>
  );
}
