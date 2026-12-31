import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Card } from "../../components/ui/Card";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { OUTLINE_BTN } from "../../components/tenant-admin/masterDataUi";
import { formatDateTime } from "../../utils/dateTime";
import { getAutomaticJobs, type AutoJob, type AutoLine, type AutoStatus } from "../../api/automaticJobs";

const STATUS: Record<AutoStatus, [string, Tone]> = {
  ok: ["Done", "emerald"], running: ["Running now", "brand"], waiting: ["Waiting", "amber"], failed: ["Failed", "rose"],
  late: ["Late", "accent"], off: ["Off", "slate"], quiet: ["On", "slate"],
};

function Status({ s, often }: { s: AutoStatus; often: boolean }) {
  const [label, tone] = STATUS[s];
  return <Pill tone={tone}>{s === "ok" && often ? "Working" : label}</Pill>;
}

const when = (v: string | null) => (v ? <span className="whitespace-nowrap tabular-nums">{formatDateTime(v)}</span> : <span className="text-slate-400">—</span>);

/** A job's own lines: one per customer, report or mailbox. */
function Lines({ lines, often }: { lines: AutoLine[]; often: boolean }) {
  return (
    <table className="w-full text-left text-xs">
      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
        {lines.map((l, i) => (
          <tr key={`${l.name}-${i}`}>
            <td className="py-2 pr-4 font-medium text-slate-700 dark:text-slate-200">{l.name || "—"}</td>
            <td className="py-2 pr-4 text-slate-600 dark:text-slate-300">{l.when}</td>
            <td className="py-2 pr-4">{when(l.last_at)}</td>
            {!often && <td className="py-2 pr-4">{when(l.next_at)}</td>}
            <td className="py-2 pr-4"><Status s={l.status} often={often} /></td>
            <td className="py-2 text-slate-500">{l.note}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function JobTable({ title, sub, jobs, often }: { title: string; sub: string; jobs: AutoJob[]; often: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  const columns: Column<AutoJob>[] = [
    {
      header: "Job",
      render: (j) => (
        <div className="flex w-72 gap-2 whitespace-normal">
          <span className="mt-0.5 w-4 shrink-0 text-slate-400">
            {j.lines.length > 0 && (open === j.key ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />)}
          </span>
          <div>
            <div className="font-semibold text-slate-900 dark:text-slate-50">
              {j.name}{j.lines.length > 1 && <span className="ml-1.5 text-xs font-normal text-slate-500">({j.lines.length})</span>}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">{j.what}</div>
          </div>
        </div>
      ),
    },
    { header: "Runs at (India time)", render: (j) => <span className="block w-44 whitespace-normal font-medium text-slate-800 dark:text-slate-100">{j.when}</span> },
    { header: "Last run", render: (j) => when(j.last_at) },
    ...(often ? [] : [{ header: "Next run", render: (j: AutoJob) => when(j.next_at) }]),
    {
      header: "Status",
      render: (j) => (
        <div className="w-48 whitespace-normal">
          <Status s={j.status} often={often} />
          {j.note && <p className="mt-1 line-clamp-2 text-xs text-slate-500" title={j.note}>{j.note}</p>}
        </div>
      ),
    },
    {
      header: " ",
      render: (j) => j.page && (
        <Link to={j.page} onClick={(e) => e.stopPropagation()} className="whitespace-nowrap text-sm font-medium text-brand-600 hover:underline">Open</Link>
      ),
    },
  ];
  return (
    <Card>
      <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <h2 className="text-base font-semibold text-slate-900 dark:text-slate-50">{title}</h2>
        <p className="mt-0.5 text-sm text-slate-500">{sub}</p>
      </div>
      <DataTable columns={columns} rows={jobs} keyFor={(j) => j.key}
        onRowClick={(j) => j.lines.length > 0 && setOpen(open === j.key ? null : j.key)}
        renderExpanded={(j) => open === j.key && j.lines.length > 0 && <Lines lines={j.lines} often={often} />} />
    </Card>
  );
}

/** Super Admin > Platform Settings > Automatic Jobs: everything Cargora runs by itself, its time, last and next run.
 *  Read only (app/core/automatic_jobs.py); a time is changed on the job's own page. */
export function AutomaticJobsPage() {
  const [jobs, setJobs] = useState<AutoJob[] | null>(null);
  const [unread, setUnread] = useState<string[]>([]);
  const [at, setAt] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const r = await getAutomaticJobs();
      setJobs(r.jobs);
      setUnread(r.unread);
      setAt(r.now);
      setError(null);
    } catch (e) {
      const d = axios.isAxiosError(e) ? e.response?.data?.detail : null;
      setError(typeof d === "string" ? d : "Could not load the automatic jobs.");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(load, 60_000);
    return () => window.clearInterval(t);
  }, [load]);

  const bad = (jobs ?? []).filter((j) => j.status === "failed" || j.status === "late");
  return (
    <AppShell title="Automatic Jobs" subtitle="Everything Cargora runs by itself: at what time, when it last ran and when it runs next.">
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-500">{at ? `As of ${formatDateTime(at)}. Refreshes every minute.` : "Loading…"}</p>
          <button type="button" onClick={() => void load()} disabled={busy} className={OUTLINE_BTN}>
            <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
        {error && <Alert>{error}</Alert>}
        {unread.length > 0 && <Alert>Could not be read just now: {unread.join(", ")}.</Alert>}
        {bad.length > 0 && <Alert>Needs a look: {bad.map((j) => j.name).join(", ")}.</Alert>}
        {jobs && (
          <>
            <JobTable title="At set times" sub="Night, early morning and daily jobs. The next one to run is at the top."
              jobs={jobs.filter((j) => j.group === "fixed")} often={false} />
            <JobTable title="All day" sub="Checks that repeat every few minutes."
              jobs={jobs.filter((j) => j.group === "often")} often />
          </>
        )}
      </div>
    </AppShell>
  );
}
