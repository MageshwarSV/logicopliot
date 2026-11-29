/** Office printing at a glance (P5): print agents online/offline, today's counts and failed
 *  prints with Retry. Production Support (every customer) on Application Health; the Tenant
 *  Admin sees the same for their own company at the top of Printers (compact). */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import * as api from "../api/printing";
import type { PrintOverview } from "../api/printing";
import { formatDateTime } from "../utils/dateTime";

export function PrintingMonitorPanel({ allCustomers, compact = false }: { allCustomers: boolean; compact?: boolean }) {
  const [ov, setOv] = useState<PrintOverview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => api.getOverview().then(setOv).catch(() => setOv(null)), []);
  useEffect(() => {
    load();
    const t = window.setInterval(load, 30000);
    return () => window.clearInterval(t);
  }, [load]);

  if (!ov || (ov.agents.length === 0 && ov.failed.length === 0)) return null;
  const withPrinters = ov.agents.filter((a) => a.printers > 0);
  const down = withPrinters.filter((a) => a.problem);

  async function retry(id: string) {
    setBusy(id);
    setMsg(null);
    try {
      await api.retryPrintJob(id);
      setMsg("Sent again.");
      await load();
    } catch (e) {
      setMsg(axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not retry.");
    } finally {
      setBusy(null);
    }
  }

  if (compact) {
    if (down.length === 0 && ov.failed_today === 0 && ov.waiting_long === 0) return null;
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
        <p className="font-semibold">⚠ Printing needs attention</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          {down.map((a) => (
            <li key={a.id}><b>{a.name}</b> is offline{a.offline_minutes ? ` for ${a.offline_minutes} min` : ""} - its {a.printers} printer{a.printers > 1 ? "s get" : " gets"} nothing until it is back. Check the office computer is on and connected.</li>
          ))}
          {ov.failed_today > 0 && <li>{ov.failed_today} print{ov.failed_today > 1 ? "s" : ""} failed today - see Recent prints below (Retry).</li>}
          {ov.waiting_long > 0 && <li>{ov.waiting_long} print{ov.waiting_long > 1 ? "s have" : " has"} waited over 30 minutes for the printer.</li>}
        </ul>
      </div>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold text-slate-900 dark:text-slate-50">🖨 Office printing</h3>
        <p className="text-xs text-slate-500">
          {withPrinters.length - down.length}/{withPrinters.length} agents online · {ov.printed_today} printed today
          {ov.failed_today ? ` · ${ov.failed_today} failed` : ""}{ov.office_hours ? "" : " · outside office hours (offline is expected)"}
        </p>
      </div>
      {msg && <p className="mb-3 text-sm text-slate-700 dark:text-slate-200">{msg}</p>}
      <div className="grid gap-5 lg:grid-cols-2">
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Print agents</p>
          <ul className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
            {ov.agents.map((a) => (
              <li key={a.id} className="flex items-center gap-2 py-2">
                <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${a.online ? "bg-emerald-500" : a.problem ? "bg-rose-500" : "bg-slate-300"}`} />
                <span className="min-w-0 flex-1">
                  <span className="font-medium text-slate-900 dark:text-slate-100">{a.name}</span>
                  {allCustomers && <span className="text-slate-500"> · {a.tenant_name}</span>}
                  <span className="block text-xs text-slate-500">
                    {a.online ? `Online · ${a.printers} printer${a.printers === 1 ? "" : "s"} · agent ${a.version}`
                      : `Offline${a.offline_minutes ? ` ${a.offline_minutes} min` : ""} · last seen ${a.last_seen_at ? formatDateTime(a.last_seen_at) : "never"}`}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Failed prints (last 7 days)</p>
          {ov.failed.length === 0 ? <p className="text-sm text-slate-500">None.</p> : (
            <ul className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
              {ov.failed.map((f) => (
                <li key={f.id} className="flex items-start gap-2 py-2">
                  <span className="min-w-0 flex-1">
                    <span className="font-medium text-slate-900 dark:text-slate-100">{f.title}</span>
                    <span className="block text-xs text-slate-500">{allCustomers ? `${f.tenant_name} · ` : ""}{f.printer} · {formatDateTime(f.updated_at)}</span>
                    {f.error && <span className="block text-xs text-rose-600 dark:text-rose-400">{f.error}</span>}
                  </span>
                  {f.can_retry && (
                    <button onClick={() => retry(f.id)} disabled={busy !== null}
                      className="shrink-0 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800">
                      {busy === f.id ? "…" : "Retry"}
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
