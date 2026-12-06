import { useCallback, useEffect, useState, type ReactNode } from "react";
import * as settingsApi from "../../api/systemSettings";
import type { QueuesStatus } from "../../api/systemSettings";
import { FolderIcon, LayersIcon, MailIcon, MonitorIcon, SparklesIcon } from "../../components/ui/icons";

export function age(seconds: number | null): string {
  if (seconds === null) return "—";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
}

/** What every queue holds and which servers work them (app/core/queue_status.py), re-read every
 *  5 seconds while `auto` is on. `lastAt` is when the last read came back. */
export function useQueues(auto = true) {
  const [status, setStatus] = useState<QueuesStatus | null>(null);
  const [lastAt, setLastAt] = useState<number | null>(null);
  const refresh = useCallback(async () => {
    try {
      setStatus(await settingsApi.getQueuesStatus());
      setLastAt(Date.now());
    } catch {
      // Nothing shown is better than a red error over a status panel.
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (!auto) return;
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, [auto, refresh]);
  return { status, lastAt, refresh };
}

const LOOK: Record<string, { title: string; icon: ReactNode; box: string; tile: string }> = {
  mail: { title: "Mail", icon: <MailIcon className="h-6 w-6" />, box: "border-violet-100 bg-violet-50/60 dark:border-slate-800 dark:bg-violet-500/5", tile: "bg-violet-100 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300" },
  mail_large: { title: "Large Mail", icon: <FolderIcon className="h-6 w-6" />, box: "border-cyan-100 bg-cyan-50/60 dark:border-slate-800 dark:bg-cyan-500/5", tile: "bg-cyan-100 text-cyan-600 dark:bg-cyan-500/15 dark:text-cyan-300" },
  extract: { title: "Extraction", icon: <SparklesIcon className="h-6 w-6" />, box: "border-emerald-100 bg-emerald-50/60 dark:border-slate-800 dark:bg-emerald-500/5", tile: "bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300" },
  erp: { title: "ERP Entry", icon: <MonitorIcon className="h-6 w-6" />, box: "border-orange-100 bg-orange-50/60 dark:border-slate-800 dark:bg-orange-500/5", tile: "bg-orange-100 text-orange-600 dark:bg-orange-500/15 dark:text-orange-300" },
};

const noRedis = (
  <p className="rounded-xl bg-slate-50 px-4 py-3 text-sm text-slate-600 dark:bg-slate-800/50 dark:text-slate-300">
    No Redis on this server - work runs in-process, so there are no queues to show.
  </p>
);

/** Platform Settings > Controls: one card per queue - waiting and running. */
export function QueuesOverview({ status }: { status: QueuesStatus | null }) {
  return (
    <section className="px-5 py-5">
      <h3 className="mb-4 flex items-center gap-3 text-lg font-bold text-slate-900 dark:text-slate-50">
        <LayersIcon className="h-7 w-7 text-slate-600 dark:text-slate-300" /> Queues Overview
      </h3>
      {!status ? <p className="text-sm text-slate-400">Loading…</p> : !status.redis ? noRedis : (
        <>
          {status.warnings.length > 0 && (
            <div className="mb-4 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              {status.warnings.map((w) => <div key={w}>⚠ {w}</div>)}
            </div>
          )}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {status.queues.map((q) => {
              const look = LOOK[q.name] ?? { ...LOOK.mail, title: q.label };
              return (
                <div key={q.name} className={`rounded-2xl border p-4 ${look.box}`}>
                  <div className="flex items-center gap-3">
                    <span className={`flex h-11 w-11 items-center justify-center rounded-xl ${look.tile}`}>{look.icon}</span>
                    <span className="font-semibold text-slate-900 dark:text-slate-100">{look.title}</span>
                  </div>
                  <div className="mt-3 grid grid-cols-2 divide-x divide-slate-300/70 pl-1 dark:divide-slate-700">
                    <div><div className="text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{q.waiting}</div><div className="text-sm text-slate-500 dark:text-slate-400">Waiting</div></div>
                    <div className="pl-4"><div className="text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{q.running}</div><div className="text-sm text-slate-500 dark:text-slate-400">Running</div></div>
                  </div>
                  {q.waiting > 0 && q.oldest_wait_seconds !== null && (
                    <div className={`mt-2 text-xs ${q.stale ? "font-semibold text-amber-700 dark:text-amber-400" : "text-slate-500 dark:text-slate-400"}`}>
                      Oldest waiting {age(q.oldest_wait_seconds)}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

function ServerIcon({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" className={className} aria-hidden>
      <rect x="3.5" y="4" width="17" height="7" rx="1.5" /><rect x="3.5" y="13" width="17" height="7" rx="1.5" /><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6" />
    </svg>
  );
}

/** Platform Settings > Controls: every server's heartbeat - its role and live worker counts. */
export function ServerMonitoring({ status }: { status: QueuesStatus | null }) {
  if (!status?.redis) return null;
  const th = "px-4 py-3 text-left text-sm font-semibold text-slate-700 dark:text-slate-200";
  const td = "px-4 py-3.5 text-sm text-slate-800 dark:text-slate-100";
  return (
    <section className="border-t border-slate-100 px-5 py-5 dark:border-slate-800">
      <h3 className="mb-4 flex items-center gap-3 text-lg font-bold text-slate-900 dark:text-slate-50">
        <ServerIcon className="h-7 w-7 text-slate-600 dark:text-slate-300" /> Server Monitoring
      </h3>
      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
        <table className="w-full min-w-[720px]">
          <thead className="bg-slate-50 dark:bg-slate-800/50">
            <tr><th className={th}>Server</th><th className={th}>Role</th><th className={th}>Mail Workers</th><th className={th}>Extraction Workers</th><th className={th}>ERP Workers</th><th className={th}>Last Seen</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {status.servers.length === 0 ? (
              <tr><td className={td} colSpan={6}>No server has reported yet.</td></tr>
            ) : status.servers.map((s) => {
              const late = s.seen_seconds_ago > 90;
              return (
                <tr key={`${s.host}-${s.role}`}>
                  <td className={`${td} font-semibold`}>
                    <span className="inline-flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${late ? "bg-amber-500" : "bg-emerald-500"}`} />{s.host}</span>
                  </td>
                  <td className={td}><span className="rounded-full bg-violet-100 px-3 py-1 text-xs font-semibold capitalize text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">{s.role}</span></td>
                  <td className={td}>{s.mail_workers}{s.mail_polling ? " · Polling" : ""}</td>
                  <td className={td}>{s.extract_workers}</td>
                  <td className={td}>{s.erp_workers}</td>
                  <td className={late ? `${td} font-semibold text-amber-700 dark:text-amber-400` : td}>{age(s.seen_seconds_ago)} ago</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
