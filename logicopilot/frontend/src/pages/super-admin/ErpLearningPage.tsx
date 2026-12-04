/** Skill Studio > Learning views (self-learning ERP; moved here from Super Admin > ERP Learning on
 *  2026-12-04). For each job: what Cargora
 *  SENT to the ERP against what the ERP finally held, field by field. Each difference is sorted:
 *  "business" (the value itself changed - a skill may be learned from it) or "format" (the same value
 *  written the ERP's way - it belongs in the ERP map, not in a skill).
 *
 *  READ ONLY. Nothing on this page changes a job, a template, a skill or the ERP. Backend:
 *  api/v1/erp_learning.py, app/core/erp_learning.py. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { Link } from "react-router-dom";
import { Alert } from "../../components/ui/Alert";
import * as api from "../../api/erpLearning";
import type { Correction, LearningSummary } from "../../api/erpLearning";
import * as skillsApi from "../../api/skills";
import type { LearningRun } from "../../api/skills";
import { formatDateTime } from "../../utils/dateTime";
import { LockIcon } from "../../components/ui/icons";

function errText(err: unknown, fallback: string): string {
  return axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : fallback;
}

const card = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
const input = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";
const label = "text-xs font-semibold uppercase tracking-wide text-slate-500";
const th = "px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500";
const td = "px-3 py-2 align-top text-sm text-slate-700 dark:text-slate-200";

const NATURE: Record<string, { text: string; cls: string; hint: string }> = {
  business: { text: "Business", cls: "bg-indigo-50 text-indigo-700 ring-indigo-600/20 dark:bg-indigo-500/10 dark:text-indigo-300",
              hint: "The value itself changed - a skill may be learned from it" },
  format: { text: "Format", cls: "bg-slate-100 text-slate-700 ring-slate-500/20 dark:bg-slate-700/40 dark:text-slate-300",
            hint: "The same value, written the ERP's way - belongs in the ERP map" },
  unsure: { text: "Not sure", cls: "bg-amber-50 text-amber-800 ring-amber-600/30 dark:bg-amber-500/10 dark:text-amber-300",
            hint: "May be the ERP's way of writing it - a person decides (Not sure, above)" },
};
const KIND: Record<string, string> = { changed: "Changed", added: "Added in the ERP", removed: "Removed in the ERP" };

function Chip({ nature }: { nature: string }) {
  const n = NATURE[nature] ?? { text: nature || "Not sorted", cls: "bg-amber-50 text-amber-800 ring-amber-600/30", hint: "" };
  return <span title={n.hint} className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${n.cls}`}>{n.text}</span>;
}

/** "GENERAL|AD_Code" (a column no Cargora field fills) reads as the column, marked ERP only. */
function FieldName({ field, sheet, column }: { field: string; sheet: string; column: string }) {
  const erpOnly = field.includes("|");
  return (
    <div>
      <div className="font-medium text-slate-900 dark:text-slate-100">{erpOnly ? column : field}</div>
      <div className="text-xs text-slate-500">
        {sheet}{column && !erpOnly ? ` · ${column}` : ""}
        {erpOnly && <span className="ml-1 rounded bg-amber-50 px-1 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">ERP only</span>}
      </div>
    </div>
  );
}

function Value({ v }: { v: string }) {
  return v ? <span className="break-all font-mono text-xs">{v}</span> : <span className="text-xs italic text-slate-400">empty</span>;
}

/** Skill Studio > What changed: SENT against FINAL, field by field. */
export function LearningChanges() {
  const [templateId, setTemplateId] = useState("");
  const [nature, setNature] = useState("");
  const [field, setField] = useState("");
  const [summary, setSummary] = useState<LearningSummary | null>(null);
  const [rows, setRows] = useState<Correction[]>([]);
  const [unsure, setUnsure] = useState<api.UnsurePair[]>([]);
  const [remember, setRemember] = useState(true);
  const [sorting, setSorting] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [s, c, u] = await Promise.all([
        api.getSummary(templateId),
        api.listCorrections({ template_id: templateId, nature, job_field: field }),
        api.listUnsure(templateId),
      ]);
      setSummary(s);
      setRows(c);
      setUnsure(u);
    } catch (err) {
      setError(errText(err, "Could not load the learning results."));
    } finally {
      setLoading(false);
    }
  }, [templateId, nature, field]);

  useEffect(() => { void load(); }, [load]);

  const sortPair = async (p: api.UnsurePair, n: "format" | "business") => {
    setSorting(p.id); setError("");
    try { await api.decideUnsure(p.id, n, remember); await load(); }
    catch (err) { setError(errText(err, "Could not sort it.")); } finally { setSorting(null); }
  };

  const tiles = summary ? [
    { k: "Jobs compared", v: summary.jobs_compared, sub: `${summary.snapshots.sent ?? 0} sent · ${summary.snapshots.final ?? 0} final saved` },
    { k: "Differences", v: summary.corrections, sub: summary.not_for_skills ? `between SENT and FINAL · ${summary.not_for_skills} on "Not for skills" fields left out` : "between SENT and FINAL" },
    { k: "Business", v: summary.business, sub: "value changed - may become a skill" },
    { k: "Format", v: summary.format, sub: "ERP's way of writing - ERP map" },
    { k: "Not sure", v: summary.unsure ?? 0, sub: "a person decides - see below" },
    { k: "Suggested skills", v: (summary.suggested_skills.draft ?? 0) + (summary.suggested_skills.approved ?? 0),
      sub: `${summary.suggested_skills.draft ?? 0} to review · ${summary.suggested_skills.approved ?? 0} approved · ${summary.suggested_skills.retired ?? 0} rejected`,
      href: "/skills/review" },
  ] : [];

  return (
      <div className="space-y-5">
        <div>
          <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">What changed</h2>
          <p className="mt-1 text-sm text-slate-500">What Cargora sent to the ERP, against what the ERP finally held - field by field.</p>
        </div>
        <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-200">
          <LockIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <div>Read only. The final data is downloaded from the ERP with a separate read-only login; nothing here changes a job, a template or the ERP. Corrections that repeat become draft skills in Skill Studio, for the Cargora team to test and approve.</div>
        </div>
        {error && <Alert>{error}</Alert>}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
          {tiles.map((t) => (
            <div key={t.k} className={card}>
              <div className={label}>{t.k}</div>
              <div className="mt-1 text-2xl font-semibold text-slate-900 dark:text-slate-100">{t.v}</div>
              <div className="text-xs text-slate-500">{t.sub}</div>
              {"href" in t && t.href && <Link to={t.href} className="mt-1 inline-block text-xs font-semibold text-violet-600 hover:underline">Review them →</Link>}
            </div>
          ))}
        </div>

        {unsure.length > 0 && (
          <div className={`${card} border-amber-200 dark:border-amber-500/30`}>
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">Not sure - you decide ({unsure.length})</h2>
                <p className="text-sm text-slate-500">These may be the ERP's way of writing the same value, or a real change - the code cannot tell. Nothing is learned from them until you decide. Each answer sorts every job with the same pair for that customer.</p>
              </div>
              <label className="ml-auto flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
                <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
                "Same value": remember the pair (ERP map), so it sorts itself next time
              </label>
            </div>
            <div className="mt-3 overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                <thead><tr><th className={th}>#</th><th className={th}>Customer · field</th><th className={th}>Sent → final in ERP</th><th className={th}>Jobs</th><th className={th} /></tr></thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {unsure.map((p, i) => (
                    <tr key={p.id}>
                      <td className={td}>{i + 1}</td>
                      <td className={td}><div className="text-xs text-slate-500">{p.customer}</div><FieldName field={p.job_field} sheet={p.sheet} column={p.column} /></td>
                      <td className={td}><div className="flex flex-wrap items-center gap-1"><Value v={p.sent} /> <span className="text-slate-400">→</span> <Value v={p.final} /></div>
                        <div className="text-xs text-slate-500">e.g. {p.example.job_reference}{p.example.importer ? ` · ${p.example.importer}` : ""}</div></td>
                      <td className={td}>{p.jobs}</td>
                      <td className={`${td} whitespace-nowrap text-right`}>
                        <button type="button" disabled={sorting === p.id} onClick={() => sortPair(p, "format")}
                          className="mr-2 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200">Same value (format)</button>
                        <button type="button" disabled={sorting === p.id} onClick={() => sortPair(p, "business")}
                          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">Real change (business)</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <div className={`${card} flex flex-wrap items-end gap-3`}>
          <label className="flex flex-col gap-1">
            <span className={label}>Template</span>
            <select className={input} value={templateId} onChange={(e) => { setTemplateId(e.target.value); setField(""); }}>
              <option value="">All templates</option>
              {summary?.templates.map((t) => <option key={t.id} value={t.id}>{t.customer} · {t.name}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className={label}>Kind of difference</span>
            <select className={input} value={nature} onChange={(e) => setNature(e.target.value)}>
              <option value="">Business and format</option>
              <option value="business">Business only</option>
              <option value="unsure">Not sure only</option>
              <option value="format">Format only</option>
            </select>
          </label>
          {field && (
            <button type="button" className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:text-slate-200"
                    onClick={() => setField("")}>Show every field</button>
          )}
        </div>

        <div className={card}>
          <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">Most corrected fields</h2>
          <p className="mb-3 text-sm text-slate-500">The fields the ERP's final data most often differs on. Click one to see its differences.</p>
          {loading && !summary ? <p className="text-sm text-slate-500">Loading…</p> : summary && summary.fields.length === 0 ? (
            <p className="text-sm text-slate-500">No comparisons yet. They appear once a job has both its SENT and its FINAL data.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                <thead><tr><th className={th}>Field</th><th className={th}>Kind</th><th className={th}>Jobs</th><th className={th}>Example: sent → final</th></tr></thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {summary?.fields.filter((f) => !nature || f.nature === nature).map((f) => (
                    <tr key={`${f.job_field}|${f.nature}`} className={`cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50 ${f.not_for_skills ? "opacity-50" : ""}`}
                        title={f.not_for_skills ? "Not for skills: a fact of one shipment (e.g. filled from tracking) - left out of the totals" : undefined}
                        onClick={() => setField(f.job_field)}>
                      <td className={td}><FieldName field={f.job_field} sheet={f.sheet} column={f.column} />
                        {f.not_for_skills && <span className="mt-0.5 inline-block rounded bg-slate-200 px-1.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-700 dark:text-slate-300">Not for skills</span>}</td>
                      <td className={td}><Chip nature={f.nature} /></td>
                      <td className={td}>{f.jobs}</td>
                      <td className={td}>
                        {f.example && <div className="flex flex-wrap items-center gap-1"><Value v={f.example.sent} /> <span className="text-slate-400">→</span> <Value v={f.example.final} />
                          <span className="ml-1 text-xs text-slate-500">({f.example.job_reference})</span></div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className={card}>
          <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">{field ? "Differences on this field" : "Latest differences"}</h2>
          <p className="mb-3 text-sm text-slate-500">{rows.length} shown{rows.length >= 200 ? " (the newest 200)" : ""}.</p>
          {rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                <thead><tr><th className={th}>Job</th><th className={th}>Field</th><th className={th}>Sent</th><th className={th}>Final in ERP</th><th className={th}>Kind</th></tr></thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {rows.map((r) => (
                    <tr key={r.id} className={r.not_for_skills ? "opacity-50" : ""} title={r.not_for_skills ? "Not for skills - left out of the totals" : undefined}>
                      <td className={td}>
                        <div className="font-medium">{r.job_reference}</div>
                        <div className="text-xs text-slate-500">{[r.importer, r.stream].filter(Boolean).join(" · ")}</div>
                      </td>
                      <td className={td}>
                        <FieldName field={r.job_field} sheet={r.sheet} column={r.column} />
                        {r.line_key && <div className="text-xs text-slate-500">row {r.line_key.split("#")[1]}</div>}
                      </td>
                      <td className={td}><Value v={r.sent} /></td>
                      <td className={td}><Value v={r.final} /></td>
                      <td className={td}><div className="flex flex-col items-start gap-1"><Chip nature={r.nature} /><span className="text-xs text-slate-500">{KIND[r.kind] ?? r.kind}</span></div></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

      </div>
  );
}

const RUN_KIND: Record<string, string> = { shadow: "Learning run", pull: "Final data pulled", compare: "Compared", suggest: "Skills suggested", show_me: "Show me" };

/** Skill Studio > Night runs: each learning run (night schedule or Run now) with the jobs it took and
 *  what came of each, then the detailed log (pull, compare, suggest, show me). */
export function NightRuns() {
  const [runs, setRuns] = useState<LearningSummary["runs"] | null>(null);
  const [learning, setLearning] = useState<LearningRun[] | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    skillsApi.getLearningRuns().then(setLearning).catch((e) => setError(errText(e, "Could not load the learning runs.")));
    api.getSummary("").then((s) => setRuns(s.runs)).catch((e) => setError(errText(e, "Could not load the runs.")));
  }, []);
  useEffect(() => { load(); }, [load]);
  const going = learning?.some((r) => r.status === "requested" || r.status === "running");
  useEffect(() => {
    if (!going) return;
    const t = window.setInterval(load, 10000);
    return () => window.clearInterval(t);
  }, [going, load]);
  const tone: Record<string, string> = { done: "text-emerald-700", failed: "text-rose-700", skipped: "text-slate-500", requested: "text-amber-700", running: "text-amber-700" };
  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">Night runs</h2>
        <p className="mt-1 text-sm text-slate-500">Each learning run - a night run (the schedule) or a manual run (Run now in Settings › Switches): the jobs it took from the ERP and what came of them.</p>
      </div>
      {error && <Alert>{error}</Alert>}
      <div className={card}>
        <h3 className="mb-3 text-base font-semibold text-slate-900 dark:text-slate-100">Learning runs</h3>
        {learning === null ? <p className="text-sm text-slate-400">Loading…</p> : learning.length === 0 ? (
          <p className="text-sm text-slate-500">No learning run yet. Use Run now in Settings › Switches to test one, or switch learning on for the night schedule.</p>
        ) : (
          <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
            <thead><tr><th className={th}>Started by</th><th className={th}>When</th><th className={th}>Status</th><th className={th}>Jobs</th></tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {learning.map((r) => {
                const pulled = new Map((r.result?.pulls || []).flatMap((p) => p.jobs.map((j) => [j.job_no, j] as const)));
                return (
                  <tr key={r.id}>
                    <td className={td}><span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${r.trigger === "manual" ? "bg-violet-100 text-violet-800" : "bg-indigo-100 text-indigo-800"}`}>{r.trigger === "manual" ? "Manual run" : "Night run"}</span>{r.by && <div className="text-xs text-slate-500">{r.by}{r.limit ? ` · ${r.limit} job${r.limit === 1 ? "" : "s"}` : ""}</div>}</td>
                    <td className={td}>{formatDateTime(r.started_at || r.requested_at || "")}{r.finished_at && <div className="text-xs text-slate-500">ended {formatDateTime(r.finished_at)}</div>}</td>
                    <td className={td}><span className={`font-semibold ${tone[r.status] || ""}`}>{r.status}</span>
                      {r.status === "running" && r.progress && <div className="text-xs text-amber-700">{r.progress.step}{r.progress.total ? ` · ${r.progress.done ?? 0} of ${r.progress.total}` : ""}{r.progress.job ? ` · ${r.progress.job}` : ""}</div>}{r.error && <div className="max-w-sm break-words text-xs text-rose-600">{r.error.slice(0, 300)}</div>}</td>
                    <td className={td}>
                      {(r.result?.due || []).length === 0 ? <span className="text-xs text-slate-400">{r.status === "done" ? "no job was due" : ""}</span> : (
                        <ul className="space-y-0.5 text-xs">
                          {(r.result?.due || []).map((d) => {
                            const j = pulled.get(d.job_no);
                            return <li key={d.job_no}><span className="font-mono">{d.job_no}</span> · {d.age_days} days
                              {" · "}{j?.snapshot ? <span className="text-emerald-700">downloaded</span> : j?.error ? <span className="text-rose-600">{j.error.slice(0, 80)}</span> : <span className="text-slate-400">not downloaded</span>}</li>;
                          })}
                        </ul>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
      <div className={card}>
        <h3 className="mb-3 text-base font-semibold text-slate-900 dark:text-slate-100">Detailed log</h3>
        {runs === null ? <p className="text-sm text-slate-400">Loading…</p> : runs.length === 0 ? (
          <p className="text-sm text-slate-500">Nothing yet.</p>
        ) : (
          <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
            <thead><tr><th className={th}>Step</th><th className={th}>Started</th><th className={th}>Status</th><th className={th}>Counts</th></tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className={td}><span className="font-medium">{RUN_KIND[r.kind] ?? r.kind}</span></td>
                  <td className={td}>{r.started_at ? formatDateTime(r.started_at) : ""}</td>
                  <td className={td}>{r.status}{r.error && <div className="text-xs text-rose-600">{r.error}</div>}</td>
                  <td className={td}><span className="text-xs text-slate-500">{Object.entries(r.counts).map(([k, v]) => `${k} ${v}`).join(", ")}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

/** Phase 8 - work the ERP Excel cannot carry. Screen-only: the sheet is not in the upload Excel, so
 *  only the ERP's screens can do it (its work path on the screen map, confirmed by a person, and
 *  "show me" runs that highlight the fields without typing). Excel gap: the upload Excel has the
 *  sheet but Cargora leaves the column empty - adding it to the template fixes it. */
export function ScreenWork({ templateId = "" }: { templateId?: string }) {
  const [tasks, setTasks] = useState<api.ScreenTask[] | null>(null);
  const [runs, setRuns] = useState<api.ShowMeRun[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const load = useCallback(async () => {
    try {
      const [t, r] = await Promise.all([api.getScreenTasks(templateId), api.getShowMeRuns()]);
      setTasks(t); setRuns(r);
    } catch (e) { setError(errText(e, "Could not load the screen-only work.")); }
  }, [templateId]);
  useEffect(() => { void load(); }, [load]);
  const suggest = async () => {
    setBusy("suggest"); setError("");
    try { await api.suggestWorkPaths(); await load(); } catch (e) { setError(errText(e, "Could not match the work paths.")); } finally { setBusy(""); }
  };
  const mark = async (p: api.WorkPath, status: api.WorkPath["status"]) => {
    setBusy(p.id); setError("");
    try { await api.setWorkPath(p.id, status); await load(); } catch (e) { setError(errText(e, "Could not change the work path.")); } finally { setBusy(""); }
  };
  const pathTone = { suggested: "bg-amber-50 text-amber-700", confirmed: "bg-emerald-50 text-emerald-700", rejected: "bg-rose-50 text-rose-700" } as const;
  return (
    <div className={card}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">Screen-only work</h2>
          <p className="text-xs text-slate-500">What the team does in the ERP that the ERP Excel cannot carry, from the ERP-only data in the final downloads. Nothing here types into the ERP.</p>
        </div>
        <button type="button" onClick={suggest} disabled={busy === "suggest"}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
          {busy === "suggest" ? "Matching…" : "Find work paths on the screen map"}
        </button>
      </div>
      {error && <Alert>{error}</Alert>}
      {tasks === null ? <p className="text-sm text-slate-400">Loading…</p> : tasks.length === 0 ? (
        <p className="text-sm text-slate-500">No ERP-only data yet - it comes with the final downloads of the nightly learning run.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full">
            <thead><tr><th className={th}>Task (ERP sheet)</th><th className={th}>Kind</th><th className={th}>Jobs</th><th className={th}>Columns</th><th className={th}>Where in the ERP</th></tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {tasks.map((t) => (
                <tr key={`${t.template_id}-${t.sheet}`}>
                  <td className={td}><div className="font-medium">{t.title}</div><div className="text-xs text-slate-500">{t.template} · {t.sheet}</div></td>
                  <td className={td}>{t.kind === "screen_only"
                    ? <span className="rounded-full bg-violet-50 px-2 py-0.5 text-xs font-semibold text-violet-700">Screen only</span>
                    : <span className="rounded-full bg-sky-50 px-2 py-0.5 text-xs font-semibold text-sky-700" title="The upload Excel has this sheet - add the column to the template">Excel gap</span>}</td>
                  <td className={td}>{t.jobs}</td>
                  <td className={td}><div className="flex max-w-md flex-wrap gap-1">{t.headers.slice(0, 12).map((h) => (
                    <span key={h.header} className="rounded bg-slate-100 px-1.5 py-0.5 text-xs dark:bg-slate-800" title={`${h.jobs} jobs · e.g. ${h.example}`}>{h.header}</span>
                  ))}{t.headers.length > 12 && <span className="text-xs text-slate-400">+{t.headers.length - 12}</span>}</div></td>
                  <td className={td}>
                    {t.kind === "excel_gap" ? <span className="text-xs text-slate-500">Add the column to the template's ERP Excel</span>
                      : !t.work_path ? <span className="text-xs text-slate-400">not matched yet</span> : (
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">Job › {t.work_path.steps.join(" › ") || t.work_path.screen}</span>
                            <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${pathTone[t.work_path.status]}`}>{t.work_path.status}</span>
                          </div>
                          <div className="text-xs text-slate-500">{t.work_path.fields.length} of {t.headers.length} columns found a field
                            {t.work_path.fields.length > 0 && <>: {t.work_path.fields.slice(0, 6).map((f) => `${f.header} → ${f.label}`).join(", ")}</>}</div>
                          <div className="flex gap-2">
                            {t.work_path.status !== "confirmed" && <button type="button" disabled={busy === t.work_path.id} onClick={() => mark(t.work_path!, "confirmed")} className="text-xs font-semibold text-emerald-700 hover:underline">Confirm</button>}
                            {t.work_path.status !== "rejected" && <button type="button" disabled={busy === t.work_path.id} onClick={() => mark(t.work_path!, "rejected")} className="text-xs font-semibold text-rose-700 hover:underline">Reject</button>}
                            {t.work_path.set_by_name && <span className="text-xs text-slate-400">by {t.work_path.set_by_name}</span>}
                          </div>
                        </div>
                      )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {runs.length > 0 && (
        <div className="mt-4">
          <h3 className="mb-2 text-sm font-semibold text-slate-900 dark:text-slate-100">Show me - the job opened, fields outlined, nothing typed</h3>
          <ul className="space-y-1 text-sm text-slate-600 dark:text-slate-300">
            {runs.map((r) => (
              <li key={r.id}>
                <span className="font-medium">{r.job_no}</span> · {r.task} · {r.started_at ? formatDateTime(r.started_at) : ""}
                {" · "}{r.steps.map((s) => `${s.tab}${s.clicked ? "" : " (not opened)"}`).join(" › ") || "no tabs"}
                {" · "}{r.fields.filter((f) => f.found).length} of {r.fields.length} fields found
                {r.closed_by_erp === false && <span className="text-amber-600"> · not closed by the ERP</span>}
                {r.error && <span className="text-rose-600"> · {r.error}</span>}
                {r.has_screenshot && <> · <a href={api.showMeShotUrl(r.id)} target="_blank" rel="noopener" className="font-semibold text-indigo-600 hover:underline">screenshot ↗</a></>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
