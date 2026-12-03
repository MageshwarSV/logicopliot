/** Super Admin - ERP Learning (self-learning ERP, phase 4, 2026-12-04). For each job: what Cargora
 *  SENT to the ERP against what the ERP finally held, field by field. Each difference is sorted:
 *  "business" (the value itself changed - a skill may be learned from it) or "format" (the same value
 *  written the ERP's way - it belongs in the ERP map, not in a skill).
 *
 *  READ ONLY. Nothing on this page changes a job, a template, a skill or the ERP. Backend:
 *  api/v1/erp_learning.py, app/core/erp_learning.py. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import * as api from "../../api/erpLearning";
import type { Correction, LearningSummary } from "../../api/erpLearning";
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

export function ErpLearningPage() {
  const [templateId, setTemplateId] = useState("");
  const [nature, setNature] = useState("");
  const [field, setField] = useState("");
  const [summary, setSummary] = useState<LearningSummary | null>(null);
  const [rows, setRows] = useState<Correction[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [s, c] = await Promise.all([
        api.getSummary(templateId),
        api.listCorrections({ template_id: templateId, nature, job_field: field }),
      ]);
      setSummary(s);
      setRows(c);
    } catch (err) {
      setError(errText(err, "Could not load the learning results."));
    } finally {
      setLoading(false);
    }
  }, [templateId, nature, field]);

  useEffect(() => { void load(); }, [load]);

  const tiles = summary ? [
    { k: "Jobs compared", v: summary.jobs_compared, sub: `${summary.snapshots.sent ?? 0} sent · ${summary.snapshots.final ?? 0} final saved` },
    { k: "Differences", v: summary.corrections, sub: "between SENT and FINAL" },
    { k: "Business", v: summary.business, sub: "value changed - may become a skill" },
    { k: "Format", v: summary.format, sub: "ERP's way of writing - ERP map" },
    { k: "Suggested skills", v: (summary.suggested_skills.draft ?? 0) + (summary.suggested_skills.approved ?? 0),
      sub: `${summary.suggested_skills.draft ?? 0} to review · ${summary.suggested_skills.approved ?? 0} approved · ${summary.suggested_skills.retired ?? 0} rejected`,
      href: "/skills" },
  ] : [];

  return (
    <AppShell title="ERP Learning" subtitle="What Cargora sent to the ERP, against what the ERP finally held - field by field.">
      <div className="space-y-5 pb-24">
        <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-200">
          <LockIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <div>Read only. The final data is downloaded from the ERP with a separate read-only login; nothing here changes a job, a template or the ERP. Corrections that repeat become draft skills in Skill Studio, for the Cargora team to test and approve.</div>
        </div>
        {error && <Alert>{error}</Alert>}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          {tiles.map((t) => (
            <div key={t.k} className={card}>
              <div className={label}>{t.k}</div>
              <div className="mt-1 text-2xl font-semibold text-slate-900 dark:text-slate-100">{t.v}</div>
              <div className="text-xs text-slate-500">{t.sub}</div>
              {"href" in t && t.href && <a href={t.href} target="_blank" rel="noopener" className="mt-1 inline-block text-xs font-semibold text-violet-600 hover:underline">Review in Skill Studio ↗</a>}
            </div>
          ))}
        </div>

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
                    <tr key={`${f.job_field}|${f.nature}`} className="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50"
                        onClick={() => setField(f.job_field)}>
                      <td className={td}><FieldName field={f.job_field} sheet={f.sheet} column={f.column} /></td>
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
                    <tr key={r.id}>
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

        {summary && summary.runs.length > 0 && (
          <div className={card}>
            <h2 className="mb-3 text-base font-semibold text-slate-900 dark:text-slate-100">Last runs</h2>
            <ul className="space-y-1 text-sm text-slate-600 dark:text-slate-300">
              {summary.runs.map((r) => (
                <li key={r.id}>
                  <span className="font-medium">{r.kind === "pull" ? "Final data pulled" : r.kind === "compare" ? "Compared" : r.kind}</span>
                  {" · "}{r.started_at ? formatDateTime(r.started_at) : ""}{" · "}{r.status}
                  {Object.keys(r.counts).length > 0 && <span className="text-slate-500"> · {Object.entries(r.counts).map(([k, v]) => `${k} ${v}`).join(", ")}</span>}
                  {r.error && <span className="text-rose-600"> · {r.error}</span>}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </AppShell>
  );
}
