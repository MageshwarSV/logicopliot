/** The live dashboard's board: today's shipments in a broker's words. Used by the Tenant Admin's
 *  Live page (light, with client names) and by the TV screen (dark, big, counts only). */
import type { LiveData } from "../../api/liveDashboard";

const STREAMS = ["Air Import", "Sea Import", "Air Export", "Sea Export"];
const dayName = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short" });

export function LiveBoard({ d, tv = false }: { d: LiveData; tv?: boolean }) {
  const card = tv ? "rounded-2xl border border-white/10 bg-white/5 p-5" : "rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";
  const soft = tv ? "text-brand-200/80" : "text-slate-500";
  const big = tv ? "text-[clamp(44px,6vw,88px)]" : "text-4xl";
  const streams = [...STREAMS, ...Object.keys(d.received_by_stream).filter((s) => !STREAMS.includes(s))];
  const attn = [
    { k: "arriving_soon", label: "Arriving today or tomorrow, not ready", n: d.attention.arriving_soon, red: true },
    { k: "waiting_documents", label: "Waiting for documents", n: d.attention.waiting_documents, red: false },
    { k: "not_entered", label: "Not entered in the ERP - needs a look", n: d.attention.not_entered, red: true },
    { k: "duplicates", label: "Possible duplicate to check", n: d.attention.duplicates, red: false },
  ];
  const work = [
    { label: "Being read", n: d.work.reading }, { label: "Checklist being prepared", n: d.work.checklist },
    { label: "Waiting approval", n: d.work.approval }, { label: "Going into the ERP", n: d.work.to_erp },
  ];
  const max = Math.max(1, ...d.week.map((w) => Math.max(w.received, w.done)));
  const diff = (_now: number, then: number) => `yesterday ${then}`;
  return (
    <div className={`grid gap-4 ${tv ? "min-h-[calc(100vh-7rem)] grid-rows-[auto_auto_1fr] text-white" : ""}`}>
      <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className={card}>
          <p className={`${tv ? "text-base" : "text-sm"} font-semibold uppercase tracking-wide ${soft}`}>Shipments today</p>
          <p className={`${big} font-bold tabular-nums leading-none`}>{d.received}</p>
          <p className={`mt-1 ${tv ? "text-lg" : "text-sm"} ${soft}`}>{diff(d.received, d.yesterday.received)}</p>
          <div className={`mt-3 flex flex-wrap gap-x-5 gap-y-1 ${tv ? "text-xl" : "text-sm"}`}>
            {streams.filter((s) => d.received_by_stream[s]).map((s) => <span key={s}>{s} <b className="tabular-nums">{d.received_by_stream[s]}</b></span>)}
            {d.received === 0 && <span className={soft}>No shipments yet today</span>}
          </div>
        </div>
        <div className={card}>
          <p className={`${tv ? "text-base" : "text-sm"} font-semibold uppercase tracking-wide ${soft}`}>Done today</p>
          <p className={`${big} font-bold tabular-nums leading-none ${tv ? "text-emerald-300" : "text-emerald-700 dark:text-emerald-300"}`}>{d.done}</p>
          <p className={`mt-1 ${tv ? "text-lg" : "text-sm"} ${soft}`}>checklist complete and in the ERP · {diff(d.done, d.yesterday.done)}</p>
          <div className={`mt-3 flex flex-wrap gap-x-5 gap-y-1 ${tv ? "text-xl" : "text-sm"}`}>
            {Object.entries(d.done_by_branch).map(([b, n]) => <span key={b}>{b} <b className="tabular-nums">{n}</b></span>)}
          </div>
        </div>
      </div>

      <div className={card}>
        <p className={`mb-2 ${tv ? "text-base" : "text-sm"} font-semibold uppercase tracking-wide ${soft}`}>Needs attention</p>
        <div className="grid gap-2 sm:grid-cols-2">
          {attn.map((a) => (
            <div key={a.k} className={`flex items-center justify-between gap-3 rounded-lg px-3 py-2 ${a.n && a.red
              ? (tv ? "bg-rose-500/20 ring-1 ring-rose-400/60" : "bg-rose-50 ring-1 ring-rose-200 dark:bg-rose-500/10 dark:ring-rose-500/30")
              : (tv ? "bg-white/5" : "bg-slate-50 dark:bg-slate-800/50")}`}>
              <span className={tv ? "text-2xl" : "text-sm"}>{a.label}</span>
              <b className={`tabular-nums ${tv ? "text-5xl" : "text-2xl"} ${a.n && a.red ? (tv ? "text-rose-300" : "text-rose-700 dark:text-rose-300") : ""}`}>{a.n}</b>
            </div>
          ))}
        </div>
      </div>

      <div className={`grid gap-4 ${tv ? "md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]" : "md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)]"}`}>
        <div className={card}>
          <p className={`mb-2 ${tv ? "text-base" : "text-sm"} font-semibold uppercase tracking-wide ${soft}`}>Work in progress</p>
          {work.map((w) => (
            <div key={w.label} className={`flex items-center justify-between border-b last:border-0 ${tv ? "border-white/10 py-3 text-2xl" : "border-slate-100 py-1.5 text-sm dark:border-slate-800"}`}>
              <span>{w.label}</span><b className="tabular-nums">{w.n}</b>
            </div>
          ))}
        </div>
        <div className={card}>
          <p className={`mb-2 ${tv ? "text-base" : "text-sm"} font-semibold uppercase tracking-wide ${soft}`}>This week · received vs done</p>
          <div className={`flex items-end gap-2 ${tv ? "h-[30vh]" : "h-36"}`}>
            {d.week.map((w) => (
              <div key={w.day} className="flex min-w-0 flex-1 flex-col items-center gap-1">
                <div className={`flex w-full items-end justify-center gap-0.5 ${tv ? "h-[26vh]" : "h-28"}`}>
                  <div className={`w-1/2 rounded-t ${tv ? "bg-cyan-400" : "bg-cyan-500"}`} style={{ height: `${(w.received / max) * 100}%` }} title={`${w.received} received`} />
                  <div className={`w-1/2 rounded-t ${tv ? "bg-emerald-400" : "bg-emerald-500"}`} style={{ height: `${(w.done / max) * 100}%` }} title={`${w.done} done`} />
                </div>
                <span className={`${tv ? "text-base" : "text-xs"} ${w.day === d.date ? "font-bold" : soft}`}>{w.day === d.date ? "Today" : dayName(w.day)}</span>
              </div>
            ))}
          </div>
          <p className={`mt-1 flex gap-3 text-xs ${soft}`}><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-cyan-500" />received</span><span><i className="mr-1 inline-block h-2.5 w-2.5 rounded-sm bg-emerald-500" />done</span></p>
        </div>
        {!tv && (
          <div className={card}>
            <p className={`mb-2 ${tv ? "text-base" : "text-sm"} font-semibold uppercase tracking-wide ${soft}`}>Busiest clients today</p>
            {(d.top_clients || []).length === 0 ? <p className={`text-sm ${soft}`}>No shipments yet today</p> :
              (d.top_clients || []).map((c) => (
                <div key={c.name} className="flex items-center justify-between gap-3 border-b border-slate-100 py-1.5 text-sm last:border-0 dark:border-slate-800">
                  <span className="min-w-0 truncate" title={c.name}>{c.name}</span><b className="tabular-nums">{c.jobs}</b>
                </div>))}
          </div>
        )}
      </div>
    </div>
  );
}
