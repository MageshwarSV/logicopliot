import { useCallback, useEffect, useState, type ReactNode } from "react";
import axios from "axios";
import { Link } from "react-router-dom";
import {
  Activity, AlarmClock, Bell, Brain, ChevronDown, ChevronRight, CircleAlert, CircleCheck, Clock, Container, CopyCheck, Cpu, Database,
  FileSearch, FileSpreadsheet, Globe, Inbox, KeyRound, ListChecks, Loader, Mail, MailSearch, MessageCircle, Moon, PowerOff, RefreshCw,
  Send, Ship, Smartphone, Sun, type LucideIcon,
} from "lucide-react";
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

const ICON: Record<string, LucideIcon> = {
  erp_register: ListChecks, erp_quotation: FileSearch, dsr_read: FileSpreadsheet, dsr_mail: Send, brain: Brain, ai_cost: Cpu, bi: MessageCircle,
  sales_push: Bell, todo_push: Smartphone, backup: Database, email_puller: Inbox, mail_intake: MailSearch, ooc: CopyCheck, portal: Globe,
  branch_logins: KeyRound, containers: Container, tracking: Ship, stuck: Activity, alerts: Mail, job_push: Smartphone,
};

const CLOCK = /^(\d{1,2}):\d{2} (AM|PM)$/;

/** Set times as chips, a moon for the night ones (8 PM to 6 AM) and a sun for the day ones; other wording stays text. */
function Times({ text }: { text: string }) {
  const parts = text.split(", ");
  const clocks = parts.filter((p) => CLOCK.test(p));
  const rest = parts.filter((p) => !CLOCK.test(p)).join(", ");
  return (
    <div className="flex w-44 flex-wrap items-center gap-1.5 whitespace-normal">
      {clocks.map((c) => {
        const [, h, half] = CLOCK.exec(c) as RegExpExecArray;
        const hour = (Number(h) % 12) + (half === "PM" ? 12 : 0);
        const night = hour >= 20 || hour < 6;
        const I = night ? Moon : Sun;
        return (
          <span key={c} className={`inline-flex items-center gap-1 whitespace-nowrap rounded-lg px-2 py-1 text-xs font-semibold tabular-nums ${night
            ? "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300" : "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"}`}>
            <I className="h-3.5 w-3.5" aria-hidden /> {c}
          </span>
        );
      })}
      {rest && <span className="text-sm text-slate-700 dark:text-slate-200">{rest}</span>}
    </div>
  );
}

/** "in 2 h 10 min" / "5 min ago". */
function away(v: string, now: string): string {
  const min = Math.round((new Date(v).getTime() - new Date(now).getTime()) / 60000);
  const n = Math.abs(min);
  const t = n < 60 ? `${n} min` : n < 1440 ? `${Math.floor(n / 60)} h${n % 60 ? ` ${n % 60} min` : ""}` : `${Math.floor(n / 1440)} d`;
  return n < 1 ? "just now" : min > 0 ? `in ${t}` : `${t} ago`;
}

function At({ v, now }: { v: string | null; now: string }) {
  if (!v) return <span className="text-slate-400">—</span>;
  return (
    <div className="whitespace-nowrap tabular-nums">
      <div className="font-medium text-slate-800 dark:text-slate-100">{formatDateTime(v)}</div>
      <div className="text-xs text-slate-500">{away(v, now)}</div>
    </div>
  );
}

function Tile({ icon: I, label, value, tone }: { icon: LucideIcon; label: string; value: number; tone: string }) {
  return (
    <Card>
      <div className="flex items-center gap-3 px-5 py-4">
        <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone}`}><I className="h-5 w-5" aria-hidden /></span>
        <div>
          <div className="text-2xl font-semibold tabular-nums text-slate-900 dark:text-slate-50">{value}</div>
          <div className="text-xs text-slate-500">{label}</div>
        </div>
      </div>
    </Card>
  );
}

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

function JobTable({ icon: I, title, sub, jobs, often, now, from }: {
  icon: LucideIcon; title: string; sub: string; jobs: AutoJob[]; often: boolean; now: string; from: number;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const columns: Column<AutoJob>[] = [
    { header: "S.No", render: (_, i) => <span className="tabular-nums text-slate-500">{from + i}</span> },
    {
      header: "Job",
      render: (j) => {
        const J = ICON[j.key] ?? Clock;
        return (
          <div className="flex w-68 items-start gap-3 whitespace-normal">
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${j.status === "off"
              ? "bg-slate-100 text-slate-400 dark:bg-slate-800" : "bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300"}`}>
              <J className="h-4.5 w-4.5" aria-hidden />
            </span>
            <div>
              <div className={`flex items-center gap-1.5 font-semibold ${j.status === "off" ? "text-slate-500" : "text-slate-900 dark:text-slate-50"}`}>
                {j.name}
                {j.lines.length > 0 && (
                  <span className="inline-flex items-center text-xs font-normal text-slate-500">
                    {j.lines.length > 1 && `(${j.lines.length})`}
                    {open === j.key ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                  </span>
                )}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">
                {j.what}
                {j.page && <Link to={j.page} onClick={(e) => e.stopPropagation()} className="ml-1 whitespace-nowrap font-medium text-brand-600 hover:underline">Open page</Link>}
              </div>
            </div>
          </div>
        );
      },
    },
    { header: often ? "How often" : "Runs at (India time)", render: (j) => <Times text={j.when} /> },
    { header: "Last run", render: (j) => <At v={j.last_at} now={now} /> },
    ...(often ? [] : [{ header: "Next run", render: (j: AutoJob) => <At v={j.next_at} now={now} /> }]),
    {
      header: "Status",
      render: (j) => (
        <div className="w-32 whitespace-normal">
          <Status s={j.status} often={often} />
          {j.note && <p className="mt-1 line-clamp-2 text-xs text-slate-500" title={j.note}>{j.note}</p>}
        </div>
      ),
    },
  ];
  return (
    <Card>
      <div className="flex items-center gap-3 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <I className="h-5 w-5 text-brand-600" aria-hidden />
        <div>
          <h2 className="text-base font-semibold text-slate-900 dark:text-slate-50">{title}</h2>
          <p className="mt-0.5 text-sm text-slate-500">{sub}</p>
        </div>
      </div>
      <DataTable headClassName="bg-slate-50 dark:bg-slate-800/40" columns={columns} rows={jobs} keyFor={(j) => j.key}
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

  const all = jobs ?? [];
  const count = (...s: AutoStatus[]) => all.filter((j) => s.includes(j.status)).length;
  const bad = all.filter((j) => j.status === "failed" || j.status === "late");
  const fixed = all.filter((j) => j.group === "fixed"), often = all.filter((j) => j.group === "often");
  const refresh: ReactNode = (
    <button type="button" onClick={() => void load()} disabled={busy} className={OUTLINE_BTN}>
      <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} aria-hidden /> Refresh
    </button>
  );
  return (
    <AppShell title="Automatic Jobs" subtitle="Everything Cargora runs by itself: at what time, when it last ran and when it runs next.">
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-500">{at ? `As of ${formatDateTime(at)}. Refreshes every minute.` : "Loading…"}</p>
          {refresh}
        </div>
        {error && <Alert>{error}</Alert>}
        {unread.length > 0 && <Alert>Could not be read just now: {unread.join(", ")}.</Alert>}
        {jobs && at && (
          <>
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Tile icon={CircleCheck} label="Working" value={count("ok", "quiet")} tone="bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10" />
              <Tile icon={Loader} label="Running or waiting now" value={count("running", "waiting")} tone="bg-brand-50 text-brand-600 dark:bg-brand-500/10" />
              <Tile icon={CircleAlert} label="Failed or late" value={bad.length} tone="bg-rose-50 text-rose-600 dark:bg-rose-500/10" />
              <Tile icon={PowerOff} label="Off" value={count("off")} tone="bg-slate-100 text-slate-500 dark:bg-slate-800" />
            </div>
            <JobTable icon={AlarmClock} title="At set times" sub="Night, early morning and daily jobs. The next one to run is at the top."
              jobs={fixed} often={false} now={at} from={1} />
            <JobTable icon={RefreshCw} title="All day" sub="Checks that repeat every few minutes."
              jobs={often} often now={at} from={fixed.length + 1} />
          </>
        )}
      </div>
    </AppShell>
  );
}
