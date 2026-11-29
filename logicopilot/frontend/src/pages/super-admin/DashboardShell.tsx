import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AppShell } from "../../components/AppShell";
import { InboxButton } from "./InboxButton";
import * as supportApi from "../../api/support";
import type { CustomerRow, SupportHealth, SupportIssue, SupportOverview, SupportPerformance } from "../../api/support";
import * as kb from "../../api/knowledge";
import type { KbChange } from "../../api/knowledge";
import { apiClient } from "../../api/client";
import { formatDateTime } from "../../utils/dateTime";

/** Super Admin dashboard (2026-11-29) - for the core product engineering team: is the platform
 *  healthy, what is deployed, how jobs are flowing through the pipeline, where time and failures
 *  go, which customers are active, and what shipped recently. Every number comes from existing
 *  endpoints (Production Support, Knowledge Hub, /system-info). Tenants and Tenant Admins are
 *  managed on their own pages (Customers > Tenants / Tenant Admins, Platform Settings > Platform Users). */

interface SystemInfo {
  build: { commit: string | null; committed_at: string | null; author: string | null; subject: string | null; branch: string | null };
  migration: string | null;
  process_role: string;
  ai: { openai_model: string; vision_engine_model: string; extraction_engine: string | null; ocr_engine: string | null };
  switches: Record<string, boolean | number | null>;
  python: string;
  server_time: string;
}

const RANGES = [
  { key: "today", label: "Today", days: 0 },
  { key: "7", label: "7 days", days: 6 },
  { key: "30", label: "30 days", days: 29 },
] as const;
type RangeKey = (typeof RANGES)[number]["key"];

const day = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function rangeDates(days: number) {
  const to = new Date();
  const from = new Date();
  from.setDate(to.getDate() - days);
  return { from: day(from), to: day(to) };
}

const HEALTH_DOT: Record<string, string> = { ok: "bg-emerald-500", warn: "bg-amber-400", down: "bg-rose-500", unknown: "bg-slate-300" };
const card = "rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
const h3 = "text-sm font-semibold text-slate-900 dark:text-slate-50";
const muted = "text-xs text-slate-500 dark:text-slate-400";

function Tile({ label, value, sub, tone = "text-slate-900 dark:text-slate-50" }: { label: string; value: string | number; sub?: string; tone?: string }) {
  return (
    <div className={card}>
      <p className={muted}>{label}</p>
      <p className={`mt-1 text-2xl font-bold tabular-nums ${tone}`}>{value}</p>
      {sub && <p className={`mt-0.5 ${muted}`}>{sub}</p>}
    </div>
  );
}

function Pill({ on, label }: { on: boolean; label: string }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${on
      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
      : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${on ? "bg-emerald-500" : "bg-slate-400"}`} />{label}
    </span>
  );
}

/** Jobs per day: one series, thin rounded bars, value on hover. */
function VolumeChart({ data }: { data: { day: string; jobs: number; pages: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  if (data.length === 0) return <p className={`py-10 text-center ${muted}`}>No jobs in this period.</p>;
  const max = Math.max(1, ...data.map((d) => d.jobs));
  return (
    <div>
      <div className="relative flex h-44 items-end gap-[2px] border-b border-slate-200 dark:border-slate-700" onMouseLeave={() => setHover(null)}>
        {data.map((d, i) => (
          <div key={d.day} className="group relative flex h-full flex-1 items-end" onMouseEnter={() => setHover(i)}>
            <div className={`w-full rounded-t-[4px] transition-colors ${hover === i ? "bg-indigo-600" : "bg-indigo-400/80 dark:bg-indigo-500/70"}`}
              style={{ height: `${Math.max(2, (d.jobs / max) * 100)}%` }} />
            {hover === i && (
              <div className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-2 -translate-x-1/2 whitespace-nowrap rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs text-white shadow-lg">
                <span className="font-semibold">{d.jobs} jobs</span> · {d.pages} pages
                <span className="block text-[10px] text-slate-300">{d.day}</span>
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-slate-400">
        <span>{data[0].day.slice(5)}</span><span>max {max}/day</span><span>{data[data.length - 1].day.slice(5)}</span>
      </div>
    </div>
  );
}

export function SuperAdminDashboard() {
  const [range, setRange] = useState<RangeKey>(() => {
    try { return (window.localStorage.getItem("cargora-sa-dash-range") as RangeKey) || "today"; } catch { return "today"; }
  });
  const [health, setHealth] = useState<SupportHealth | null>(null);
  const [info, setInfo] = useState<SystemInfo | null>(null);
  const [ov, setOv] = useState<SupportOverview | null>(null);
  const [perf, setPerf] = useState<SupportPerformance | null>(null);
  const [customers, setCustomers] = useState<CustomerRow[] | null>(null);
  const [issues, setIssues] = useState<SupportIssue[] | null>(null);
  const [changes, setChanges] = useState<KbChange[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const dates = useMemo(() => rangeDates(RANGES.find((r) => r.key === range)!.days), [range]);
  // The volume chart always shows at least 14 days, so "Today" still has a trend.
  const volDates = useMemo(() => rangeDates(Math.max(13, RANGES.find((r) => r.key === range)!.days)), [range]);
  const [volume, setVolume] = useState<SupportOverview["volume"]>([]);

  const load = useCallback(async () => {
    setError(null);
    const results = await Promise.allSettled([
      supportApi.getOverview(dates.from, dates.to).then(setOv),
      supportApi.getPerformance(dates.from, dates.to).then(setPerf),
      supportApi.getCustomers(dates.from, dates.to).then(setCustomers),
      supportApi.getOverview(volDates.from, volDates.to).then((o) => setVolume(o.volume)),
    ]);
    if (results.some((r) => r.status === "rejected")) setError("Some numbers could not be loaded - refresh to try again.");
  }, [dates, volDates]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const live = () => {
      supportApi.getHealth().then(setHealth).catch(() => setHealth(null));
      supportApi.getIssues("all").then((r) => setIssues(r.items)).catch(() => setIssues(null));
    };
    live();
    apiClient.get<SystemInfo>("/system-info").then((r) => setInfo(r.data)).catch(() => setInfo(null));
    kb.getChanges(8).then(setChanges).catch(() => setChanges(null));
    const t = window.setInterval(live, 60000);
    return () => window.clearInterval(t);
  }, []);

  function pickRange(k: RangeKey) {
    setRange(k);
    try { window.localStorage.setItem("cargora-sa-dash-range", k); } catch { /* private window */ }
  }

  // Failure reasons across open issues (failed ERP / extraction), grouped - where to look first.
  const reasons = useMemo(() => {
    const m = new Map<string, { reason: string; count: number; jobs: SupportIssue[] }>();
    for (const i of issues ?? []) {
      if (i.kind !== "erp_failed" && i.kind !== "extraction_failed") continue;
      const key = (i.reason || "No reason recorded").replace(/JOB-[A-Z0-9]+/g, "JOB-…").slice(0, 140);
      const row = m.get(key) ?? { reason: key, count: 0, jobs: [] };
      row.count += 1;
      if (row.jobs.length < 3) row.jobs.push(i);
      m.set(key, row);
    }
    return [...m.values()].sort((a, b) => b.count - a.count).slice(0, 6);
  }, [issues]);

  const t = ov?.tiles;
  const maxStage = Math.max(1, ...(ov?.pipeline ?? []).map((p) => p.count));
  const downBoxes = (health?.components ?? []).filter((c) => c.status === "down").length;
  const warnBoxes = (health?.components ?? []).filter((c) => c.status === "warn" || c.status === "unknown").length;

  return (
    <AppShell title="Super Admin Dashboard" subtitle="Platform health, the job pipeline and what shipped - for the core product team."
      actions={<InboxButton />}>
      <div className="mx-auto max-w-[1400px] space-y-6">
        {error && <p className="rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">{error}</p>}

        {/* ---------------------------------------------------------------- health + build */}
        <div className="grid gap-4 xl:grid-cols-[1fr_26rem]">
          <section className={card}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className={h3}>System health</h3>
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${!health ? "bg-slate-100 text-slate-500"
                : downBoxes ? "bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-300"
                : warnBoxes ? "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"
                : "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300"}`}>
                {!health ? "Checking…" : downBoxes ? `${downBoxes} down` : warnBoxes ? `${warnBoxes} warning${warnBoxes > 1 ? "s" : ""}` : "All healthy"}
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {(health?.components ?? []).map((c) => (
                <div key={c.key} title={c.detail} className="flex items-start gap-2 rounded-xl border border-slate-100 px-3 py-2 dark:border-slate-800">
                  <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${HEALTH_DOT[c.status] ?? HEALTH_DOT.unknown}`} />
                  <span className="min-w-0">
                    <span className="block text-sm font-medium text-slate-800 dark:text-slate-100">{c.label}</span>
                    <span className="block truncate text-[11px] text-slate-500 dark:text-slate-400">{c.detail}</span>
                  </span>
                </div>
              ))}
              {!health && <p className={muted}>Loading health…</p>}
            </div>
            {((health?.queues ?? []).length > 0 || (health?.servers ?? []).length > 0) && (
              <div className="mt-3 grid gap-3 border-t border-slate-100 pt-3 md:grid-cols-2 dark:border-slate-800">
                {(health?.servers ?? []).length > 0 && (
                  <div>
                    <p className={`${muted} mb-1 font-semibold uppercase tracking-wide`}>Servers</p>
                    {(health?.servers ?? []).map((sv) => (
                      <p key={sv.host + sv.role} className="text-xs text-slate-600 dark:text-slate-300">
                        <span className={`mr-1.5 inline-block h-1.5 w-1.5 rounded-full ${sv.seen_seconds_ago < 120 ? "bg-emerald-500" : "bg-rose-500"}`} />
                        <span className="font-mono">{sv.host}</span> · {sv.role} · seen {sv.seen_seconds_ago}s ago
                        {[sv.mail_workers ? `mail ×${sv.mail_workers}` : "", sv.extract_workers ? `extract ×${sv.extract_workers}` : "", sv.erp_workers ? `ERP ×${sv.erp_workers}` : ""].filter(Boolean).map((w) => ` · ${w}`).join("")}
                      </p>
                    ))}
                  </div>
                )}
                {(health?.queues ?? []).length > 0 && (
                  <div>
                    <p className={`${muted} mb-1 font-semibold uppercase tracking-wide`}>Queues</p>
                    {(health?.queues ?? []).map((q) => (
                      <p key={q.name} className={`text-xs ${q.stale ? "font-semibold text-rose-600 dark:text-rose-400" : "text-slate-600 dark:text-slate-300"}`}>
                        {q.label}: {q.waiting} waiting · {q.running} running
                        {q.oldest_wait_seconds ? ` · oldest ${Math.round(q.oldest_wait_seconds / 60)} min` : ""}{q.stale ? " · STUCK" : ""}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>

          <section className={card}>
            <h3 className={`${h3} mb-3`}>Running build</h3>
            {!info ? <p className={muted}>Loading…</p> : (
              <div className="space-y-2.5 text-sm">
                <div>
                  <p className={muted}>Commit {info.build.branch ? `· ${info.build.branch}` : ""}</p>
                  <p className="font-mono text-[13px] text-slate-900 dark:text-slate-100">{info.build.commit ?? "—"}
                    <span className="ml-2 font-sans text-xs text-slate-500">{info.build.committed_at ? formatDateTime(info.build.committed_at) : ""}</span></p>
                  {info.build.subject && <p className="line-clamp-2 text-xs text-slate-600 dark:text-slate-300">{info.build.subject}</p>}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div><p className={muted}>DB migration</p><p className="font-mono text-[13px]">{info.migration ?? "—"}</p></div>
                  <div><p className={muted}>Process role</p><p className="font-mono text-[13px]">{info.process_role}</p></div>
                  <div><p className={muted}>Extraction model</p><p className="font-mono text-[13px]">{info.ai.vision_engine_model}</p></div>
                  <div><p className={muted}>Text model</p><p className="font-mono text-[13px]">{info.ai.openai_model}</p></div>
                  <div><p className={muted}>Engine</p><p className="font-mono text-[13px]">{info.ai.extraction_engine ?? "—"}</p></div>
                  <div><p className={muted}>OCR</p><p className="font-mono text-[13px]">{info.ai.ocr_engine ?? "—"}</p></div>
                </div>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  <Pill on={!!info.switches.redis} label="Redis" />
                  <Pill on={!!info.switches.mail_queue} label="Mail queue" />
                  <Pill on={!!info.switches.extract_queue} label="Extract queue" />
                  <Pill on={!!info.switches.pipeline_v2} label="Pipeline v2" />
                  <Pill on={Number(info.switches.parallel_extract_workers) > 1} label={`Extract ×${info.switches.parallel_extract_workers ?? 1}`} />
                  <Pill on={Number(info.switches.parallel_ocr_workers) > 1} label={`OCR ×${info.switches.parallel_ocr_workers ?? 1}`} />
                </div>
                <p className="text-[11px] text-slate-400">This server only · Python {info.python}</p>
              </div>
            )}
          </section>
        </div>

        {/* ---------------------------------------------------------------- period */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">Jobs · {dates.from === dates.to ? "today" : `${dates.from} → ${dates.to}`}</h2>
          <div className="flex overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900" role="group">
            {RANGES.map((r) => (
              <button key={r.key} type="button" onClick={() => pickRange(r.key)} aria-pressed={range === r.key}
                className={`px-3.5 py-2 text-sm font-medium ${range === r.key ? "bg-gradient-to-r from-indigo-600 to-violet-600 text-white" : "text-slate-600 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
                {r.label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
          <Tile label="Jobs" value={t?.total_jobs ?? "–"} sub={t ? `${t.attachments} files read` : undefined} />
          <Tile label="Pages" value={t?.pages ?? "–"} sub={t?.avg_pages != null ? `${t.avg_pages} per job` : undefined} />
          <Tile label="Sent to ERP" value={t ? `${t.submitted}` : "–"} sub={t?.submitted_pct != null ? `${t.submitted_pct}% of jobs` : undefined} tone="text-indigo-700 dark:text-indigo-300" />
          <Tile label="Auto ERP share" value={t?.auto_submitted_pct != null ? `${t.auto_submitted_pct}%` : "–"} sub={t ? `${t.auto_submitted} auto · ${t.manual_submitted} manual` : undefined} />
          <Tile label="Failed" value={t?.failed ?? "–"} sub={t?.failed_pct != null ? `${t.failed_pct}% of jobs` : undefined} tone={t?.failed ? "text-rose-600 dark:text-rose-400" : undefined} />
          <Tile label="Delayed (past SLA)" value={t?.delayed ?? "–"} sub={t?.delayed_pct != null ? `${t.delayed_pct}% of jobs` : undefined} tone={t?.delayed ? "text-amber-600 dark:text-amber-400" : undefined} />
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <section className={card}>
            <h3 className={`${h3} mb-3`}>Where jobs are now</h3>
            <div className="space-y-2">
              {(ov?.pipeline ?? []).map((p) => (
                <div key={p.key} className="flex items-center gap-3 text-sm">
                  <span className="w-40 shrink-0 truncate text-slate-600 dark:text-slate-300">{p.label}</span>
                  <span className="relative h-5 flex-1 overflow-hidden rounded-md bg-slate-100 dark:bg-slate-800">
                    <span className={`absolute inset-y-0 left-0 rounded-md ${p.key === "failed" ? "bg-rose-500/80" : p.key === "erp_submitted" || p.key === "submitted" ? "bg-emerald-500/80" : "bg-indigo-500/80"}`} style={{ width: `${(p.count / maxStage) * 100}%` }} />
                  </span>
                  <span className="w-10 text-right font-semibold tabular-nums text-slate-900 dark:text-slate-100">{p.count}</span>
                </div>
              ))}
              {!ov && <p className={muted}>Loading…</p>}
            </div>
          </section>

          <section className={card}>
            <div className="mb-3 flex items-baseline justify-between">
              <h3 className={h3}>Time per stage vs SLA</h3>
              <span className={muted}>{perf ? `${perf.jobs} jobs measured` : ""}</span>
            </div>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500"><tr><th className="pb-2 font-medium">Stage</th><th className="pb-2 text-right font-medium">Avg</th><th className="pb-2 text-right font-medium">P90</th><th className="pb-2 text-right font-medium">SLA</th><th className="pb-2 text-right font-medium">Over</th></tr></thead>
              <tbody>
                {(perf?.stages ?? []).map((s) => (
                  <tr key={s.key} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="py-2 text-slate-700 dark:text-slate-200">{s.label}</td>
                    <td className={`py-2 text-right tabular-nums font-semibold ${s.ok ? "text-slate-900 dark:text-slate-100" : "text-rose-600 dark:text-rose-400"}`}>{s.avg != null ? `${s.avg} min` : "—"}</td>
                    <td className="py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">{s.p90 != null ? `${s.p90} min` : "—"}</td>
                    <td className="py-2 text-right tabular-nums text-slate-500">{s.sla} min</td>
                    <td className={`py-2 text-right tabular-nums ${s.over_sla ? "font-semibold text-amber-600 dark:text-amber-400" : "text-slate-400"}`}>{s.over_sla}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {perf?.note && <p className={`mt-2 ${muted}`}>{perf.note}</p>}
          </section>
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <section className={card}>
            <h3 className={`${h3} mb-4`}>Jobs per day <span className="font-normal text-slate-400">· last {volume.length || 14} days</span></h3>
            <VolumeChart data={volume} />
          </section>

          <section className={card}>
            <div className="mb-3 flex items-baseline justify-between">
              <h3 className={h3}>Top failure reasons</h3>
              <span className={muted}>open failed jobs, last {ov?.attention_window_days ?? 60} days</span>
            </div>
            {reasons.length === 0 ? <p className={`py-6 text-center ${muted}`}>{issues ? "No open failures." : "Loading…"}</p> : (
              <ul className="space-y-2.5">
                {reasons.map((r) => (
                  <li key={r.reason} className="flex gap-3">
                    <span className="mt-0.5 flex h-6 min-w-6 items-center justify-center rounded-md bg-rose-50 px-1.5 text-xs font-bold text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{r.count}</span>
                    <span className="min-w-0">
                      <span className="block text-sm text-slate-800 dark:text-slate-100">{r.reason}</span>
                      <span className="text-xs text-slate-500">
                        {r.jobs.map((j, i) => (
                          <span key={j.job_id}>{i > 0 && ", "}<Link to={`/jobs/${j.job_id}`} className="font-medium text-indigo-600 hover:underline dark:text-indigo-400">{j.reference}</Link> ({j.client})</span>
                        ))}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <div className="grid gap-4 xl:grid-cols-[1fr_26rem]">
          <section className={card}>
            <h3 className={`${h3} mb-3`}>Customers in this period</h3>
            {!customers ? <p className={muted}>Loading…</p> : customers.length === 0 ? <p className={muted}>No activity.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-sm">
                  <thead className="text-left text-xs text-slate-500"><tr>
                    <th className="pb-2 font-medium">Customer</th><th className="pb-2 text-right font-medium">Jobs</th><th className="pb-2 text-right font-medium">Sent</th>
                    <th className="pb-2 text-right font-medium">Failed</th><th className="pb-2 text-right font-medium">In progress</th><th className="pb-2 text-right font-medium">Open issues</th><th className="pb-2 pl-4 font-medium">Last job</th>
                  </tr></thead>
                  <tbody>
                    {customers.map((c) => (
                      <tr key={c.tenant_id} className="border-t border-slate-100 dark:border-slate-800">
                        <td className="py-2 font-medium text-slate-900 dark:text-slate-100">{c.name}</td>
                        <td className="py-2 text-right tabular-nums">{c.jobs}</td>
                        <td className="py-2 text-right tabular-nums">{c.submitted}</td>
                        <td className={`py-2 text-right tabular-nums ${c.failed ? "font-semibold text-rose-600 dark:text-rose-400" : ""}`}>{c.failed}</td>
                        <td className="py-2 text-right tabular-nums">{c.in_progress}</td>
                        <td className={`py-2 text-right tabular-nums ${c.open_issues ? "font-semibold text-amber-600 dark:text-amber-400" : ""}`}>{c.open_issues}</td>
                        <td className="py-2 pl-4 text-xs text-slate-500">{c.last_job_at ? formatDateTime(c.last_job_at) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className={card}>
            <div className="mb-3 flex items-baseline justify-between">
              <h3 className={h3}>Recently shipped</h3>
              <a href="/knowledge/changes" target="_blank" rel="noopener" className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400">All changes ↗</a>
            </div>
            {!changes ? <p className={muted}>Loading…</p> : (
              <ul className="space-y-2.5">
                {changes.map((c) => (
                  <li key={c.hash} className="text-sm">
                    <p className="line-clamp-2 text-slate-800 dark:text-slate-100">{c.subject}</p>
                    <p className="text-[11px] text-slate-500"><span className="font-mono">{c.hash}</span> · {c.author} · {formatDateTime(c.date)}</p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
