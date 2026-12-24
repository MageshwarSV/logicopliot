import { useState, type ReactNode } from "react";
import axios from "axios";
import * as settingsApi from "../../api/systemSettings";
import type { SystemSettings } from "../../api/systemSettings";
import { age, useQueues } from "./QueuesSection";
import { ArrowPathIcon, DocumentIcon, LayersIcon, MailIcon, MonitorIcon } from "../../components/ui/icons";

type Patch = Partial<SystemSettings>;
type Msg = { ok: boolean; text: string } | null;

function BoltIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinejoin="round" className={className} aria-hidden>
      <path d="M13 3 5 13.5h6L10 21l8-10.5h-6L13 3Z" />
    </svg>
  );
}
function SaveIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinejoin="round" className={className} aria-hidden>
      <path d="M5 4h11l3 3v13H5V4Z" /><path d="M8 4v5h7V4M8 20v-6h8v6" />
    </svg>
  );
}
function StackIcon({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinejoin="round" className={className} aria-hidden>
      <ellipse cx="12" cy="6" rx="8" ry="3" /><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6" /><path d="M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" />
    </svg>
  );
}

const errText = (err: unknown, fallback: string) =>
  axios.isAxiosError(err) ? err.response?.data?.detail ?? fallback : fallback;

function StatusPill({ state }: { state: "active" | "paused" | "off" | "auto" }) {
  const look = {
    active: ["bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300", "bg-emerald-500", "Active"],
    paused: ["bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300", "bg-amber-500", "Paused"],
    off: ["bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300", "bg-slate-400", "Off"],
    auto: ["bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300", "bg-brand-500", "Auto"],
  }[state];
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${look[0]}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${look[1]}`} />{look[2]}
    </span>
  );
}

/** One worker kind: what runs now, the most this server allows, and the count to save. */
function WorkerCard(props: {
  icon: ReactNode; title: string; help: string; detail: string;
  state: "active" | "paused" | "off" | "auto";
  current: number | string; max: number | string; maxLabel?: string;
  editable?: { value: string; setValue: (v: string) => void; max: number; onSave: () => void; busy: boolean;
    auto?: { on: boolean; toggle: () => void } };
  msg: Msg; footer?: ReactNode;
}) {
  const e = props.editable;
  const step = (d: number) => {
    if (!e) return;
    const n = Math.min(e.max, Math.max(1, (Number(e.value) || 0) + d));
    e.setValue(String(n));
  };
  const stepBtn = "flex h-10 w-10 items-center justify-center text-lg text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:text-slate-300 dark:hover:bg-slate-800";
  return (
    <div className="flex flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900" title={props.detail}>
      <div className="flex items-start gap-3">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300">{props.icon}</span>
        <div className="min-w-0 flex-1">
          <h4 className="font-semibold text-slate-900 dark:text-slate-50">{props.title}</h4>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{props.help}</p>
        </div>
        <StatusPill state={props.state} />
      </div>
      <div className="mt-4 grid grid-cols-2 divide-x divide-slate-200 border-t border-slate-100 pt-4 text-center dark:divide-slate-700 dark:border-slate-800">
        <div>
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Current Workers</div>
          <div className="mt-1 text-2xl font-bold tabular-nums text-brand-600 dark:text-brand-400">{props.current}</div>
        </div>
        <div>
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">{props.maxLabel ?? "Max Allowed"}</div>
          <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{props.max}</div>
        </div>
      </div>
      {e ? (
        <div className="mt-4">
          <div className="mb-1.5 text-xs font-medium text-slate-600 dark:text-slate-300">Workers</div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
              <button type="button" className={stepBtn} onClick={() => step(-1)} disabled={e.busy || Number(e.value) <= 1} aria-label={`Fewer ${props.title}`}>−</button>
              <input type="number" min={1} max={e.max} value={e.value} onChange={(ev) => e.setValue(ev.target.value)} aria-label={props.title}
                className="h-10 w-14 border-x border-slate-200 bg-transparent text-center text-sm font-semibold text-slate-900 [appearance:textfield] focus:outline-none dark:border-slate-700 dark:text-slate-100 [&::-webkit-inner-spin-button]:appearance-none" />
              <button type="button" className={stepBtn} onClick={() => step(1)} disabled={e.busy || Number(e.value) >= e.max} aria-label={`More ${props.title}`}>+</button>
            </div>
            <div className="ml-auto flex gap-2">
              <button type="button" onClick={e.onSave} disabled={e.busy}
                className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-brand-600 px-4 text-sm font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-50">
                <SaveIcon /> {e.busy ? "Saving…" : "Save"}
              </button>
              {e.auto && (
                <button type="button" onClick={e.auto.toggle} disabled={e.busy} aria-pressed={e.auto.on}
                  title="Let the server decide from its free memory, CPU cores and current load"
                  className={`inline-flex h-10 items-center gap-1.5 rounded-xl px-3.5 text-sm font-semibold disabled:opacity-50 ${e.auto.on
                    ? "bg-brand-600 text-white shadow-sm hover:bg-brand-700"
                    : "border border-slate-200 text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"}`}>
                  <BoltIcon /> {e.auto.on ? "Auto: ON" : "Auto"}
                </button>
              )}
            </div>
          </div>
        </div>
      ) : null}
      {props.footer && <div className="mt-3 text-xs text-slate-500 dark:text-slate-400">{props.footer}</div>}
      {props.msg && (
        <p className={`mt-3 rounded-lg px-3 py-2 text-xs ${props.msg.ok
          ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300"
          : "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"}`}>{props.msg.text}</p>
      )}
    </div>
  );
}

const QUEUE_LOOK: Record<string, { icon: ReactNode; box: string; tile: string }> = {
  mail: { icon: <MailIcon className="h-6 w-6" />, box: "border-violet-100 from-violet-50/80 dark:border-slate-800", tile: "bg-violet-100/80 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300" },
  mail_large: { icon: <LayersIcon className="h-6 w-6" />, box: "border-cyan-100 from-cyan-50/80 dark:border-slate-800", tile: "bg-cyan-100/80 text-cyan-600 dark:bg-cyan-500/15 dark:text-cyan-300" },
  extract: { icon: <DocumentIcon className="h-6 w-6" />, box: "border-emerald-100 from-emerald-50/80 dark:border-slate-800", tile: "bg-emerald-100/80 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300" },
  erp: { icon: <MonitorIcon className="h-6 w-6" />, box: "border-orange-100 from-orange-50/80 dark:border-slate-800", tile: "bg-orange-100/80 text-orange-600 dark:bg-orange-500/15 dark:text-orange-300" },
};
const QUEUE_TITLE: Record<string, string> = { mail: "Mail Queue", mail_large: "Large Mail Queue", extract: "Extraction Queue", erp: "ERP Entry Queue" };

/** Platform Settings > Workers (2026-11-29 redesign): worker counts as cards, then what every
 *  queue holds right now. Same settings and endpoints as before. Extraction workers are set per
 *  server in .env (EXTRACTION_WORKERS), so that card shows the live count read-only. */
export function WorkersPanel({ settings, onChange }: { settings: SystemSettings; onChange: (p: Patch) => void }) {
  const [mailInput, setMailInput] = useState(String(settings.email_poll_workers));
  const [mailBusy, setMailBusy] = useState(false);
  const [mailMsg, setMailMsg] = useState<Msg>(null);
  const [erpInput, setErpInput] = useState(String(settings.erp_script_workers));
  const [erpBusy, setErpBusy] = useState(false);
  const [erpMsg, setErpMsg] = useState<Msg>(null);
  const { status: queues, refresh: loadQueues } = useQueues(true);
  const [refreshing, setRefreshing] = useState(false);

  const whole = (v: string) => { const n = Number(v); return Number.isInteger(n) && n >= 1 ? n : null; };
  async function saveMail() {
    const n = whole(mailInput);
    if (n === null) { setMailMsg({ ok: false, text: "Enter a whole number of at least 1." }); return; }
    setMailBusy(true); setMailMsg(null);
    try {
      const r = await settingsApi.setEmailPollWorkers(n);
      onChange({ email_poll_workers: r.email_poll_workers });
      setMailMsg({ ok: true, text: "Saved — the next email pull uses this worker count." });
    } catch (err) { setMailMsg({ ok: false, text: errText(err, "Could not update the worker count.") }); }
    finally { setMailBusy(false); }
  }
  async function saveErp() {
    const n = whole(erpInput);
    if (n === null) { setErpMsg({ ok: false, text: "Enter a whole number of at least 1." }); return; }
    setErpBusy(true); setErpMsg(null);
    try {
      const r = await settingsApi.setErpScriptWorkers(n);
      onChange({ erp_script_workers: r.erp_script_workers, erp_script_workers_auto: false });
      setErpMsg({ ok: true, text: "Saved — the next ERP submission uses this setting." });
    } catch (err) { setErpMsg({ ok: false, text: errText(err, "Could not update the worker count.") }); }
    finally { setErpBusy(false); }
  }
  async function toggleErpAuto() {
    setErpBusy(true); setErpMsg(null);
    try {
      const r = await settingsApi.setErpScriptWorkersAuto(!settings.erp_script_workers_auto);
      onChange({ erp_script_workers_auto: r.erp_script_workers_auto });
      setErpMsg({ ok: true, text: r.erp_script_workers_auto ? "Auto is on." : "Auto is off - the saved number is used." });
    } catch (err) { setErpMsg({ ok: false, text: errText(err, "Could not switch Auto.") }); }
    finally { setErpBusy(false); }
  }

  const erpAuto = !!settings.erp_script_workers_auto;
  const liveExtract = queues?.servers.length ? queues.servers.reduce((sum, s) => sum + s.extract_workers, 0) : null;
  // Any server that polls mail counts, not only the web server this page is served from.
  const mailRuns = settings.email_poll_minutes > 0 || !!queues?.servers.some((s) => s.mail_polling && s.seen_seconds_ago <= 90);
  const mailState = !mailRuns ? "off" : settings.email_pull_paused ? "paused" : "active";

  return (
    <div className="space-y-6 p-5">
      <section className="rounded-2xl border border-slate-200/80 bg-gradient-to-br from-brand-50/40 to-white p-5 dark:border-slate-800 dark:from-slate-900 dark:to-slate-900">
        <div className="mb-5 flex items-start gap-3">
          <LayersIcon className="mt-0.5 h-7 w-7 text-brand-600 dark:text-brand-400" />
          <div>
            <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">Worker Capacity Management</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">Configure worker capacity for email processing, ERP submission and document extraction.</p>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <WorkerCard icon={<MailIcon className="h-6 w-6" />} title="Email Poller Workers" help="Read emails from configured mailboxes."
            detail={`How many mailboxes are read at once. This server can run at most ${settings.max_email_poll_workers} (one per CPU core) - anything above that is refused, not clamped.`}
            state={mailState} current={settings.email_poll_workers} max={settings.max_email_poll_workers}
            editable={{ value: mailInput, setValue: setMailInput, max: settings.max_email_poll_workers, onSave: saveMail, busy: mailBusy }}
            msg={mailMsg} />
          <WorkerCard icon={<MonitorIcon className="h-6 w-6" />} title="ERP Script Workers" help="Submit entries to ERP (browser automation)."
            detail={`How many real ERP submissions run at once; each holds a full browser open for a minute or more. This server can run at most ${settings.max_erp_script_workers} - anything above that is refused, not clamped.`}
            state={erpAuto ? "auto" : "active"} current={erpAuto ? settings.erp_script_workers_auto_value ?? "—" : settings.erp_script_workers}
            max={settings.max_erp_script_workers}
            editable={{ value: erpInput, setValue: setErpInput, max: settings.max_erp_script_workers, onSave: saveErp, busy: erpBusy,
              auto: { on: erpAuto, toggle: toggleErpAuto } }}
            footer={erpAuto ? <>Auto picks the count on every queued run from free memory (about 450 MB per browser), CPU cores and load. Saving a number switches Auto off.</> : null}
            msg={erpMsg} />
          <WorkerCard icon={<LayersIcon className="h-6 w-6" />} title="Extraction Workers" help="Process and extract data from documents."
            detail="Documents read at the same time. Set on each server in .env (EXTRACTION_WORKERS) and applied at restart."
            state={settings.extraction_paused ? "paused" : "active"} current={liveExtract ?? "—"} max=".env" maxLabel="Set in"
            footer={<>Live count from every server's heartbeat. Change it with <code className="font-mono">EXTRACTION_WORKERS</code> in each server's .env.</>}
            msg={null} />
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200/80 p-5 dark:border-slate-800">
        <div className="mb-5 flex flex-wrap items-start gap-3">
          <StackIcon className="mt-0.5 h-7 w-7 text-rose-600 dark:text-rose-400" />
          <div className="flex-1">
            <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">Redis Queue Monitoring</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">Real-time queue status and processing overview.</p>
          </div>
          <span className="inline-flex items-center gap-1.5 self-center text-sm text-slate-500 dark:text-slate-400"><ArrowPathIcon className="h-4 w-4" /> Auto refresh (5s)</span>
          <button type="button" disabled={refreshing}
            onClick={async () => { setRefreshing(true); await loadQueues(); setRefreshing(false); }}
            className="inline-flex h-10 items-center gap-1.5 self-center rounded-xl border border-brand-200 px-4 text-sm font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-50 dark:border-brand-500/30 dark:text-brand-300 dark:hover:bg-brand-500/10">
            <ArrowPathIcon className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} /> Refresh Now
          </button>
        </div>
        {!queues ? <p className="text-sm text-slate-400">Loading…</p> : !queues.redis ? (
          <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
            No Redis on this server - work runs in this process, so there are no queues to show, and jobs still waiting are lost on a deploy or restart. Set REDIS_URL to keep them.
          </p>
        ) : (
          <>
            {queues.warnings.length > 0 && (
              <div className="mb-4 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                {queues.warnings.map((w) => <div key={w}>⚠ {w}</div>)}
              </div>
            )}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {queues.queues.map((q) => {
                const look = QUEUE_LOOK[q.name] ?? QUEUE_LOOK.mail;
                return (
                  <div key={q.name} className={`flex items-center gap-4 rounded-2xl border bg-gradient-to-br ${look.box} to-white p-5 dark:from-slate-900 dark:to-slate-900`}>
                    <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${look.tile}`}>{look.icon}</span>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-slate-800 dark:text-slate-100">{QUEUE_TITLE[q.name] ?? q.label}</div>
                      <div className="text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{q.waiting + q.running}</div>
                      <div className="text-xs text-slate-500 dark:text-slate-400">
                        Waiting: {q.waiting} <span className="mx-1 text-slate-300">|</span> Running: {q.running}
                      </div>
                      {q.waiting > 0 && q.oldest_wait_seconds !== null && (
                        <div className={`mt-0.5 text-xs ${q.stale ? "font-semibold text-amber-700 dark:text-amber-400" : "text-slate-500 dark:text-slate-400"}`}>
                          Oldest waiting {age(q.oldest_wait_seconds)}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
