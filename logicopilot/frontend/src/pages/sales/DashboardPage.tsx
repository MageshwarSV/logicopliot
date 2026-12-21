/** Sales CRM dashboard (layout agreed 2026-12-11 from the founder's mock-up): six numbers, the pipeline
 * strip, today's tasks, upcoming demos, this month's lead sources and the latest leads - all from the
 * records (backend GET /sales/dashboard). */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle, CalendarCheck2, CalendarClock, CalendarDays, ClipboardList, Layers, MapPin, Monitor,
  Plus, Trophy, UserPlus, Users,
} from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { ErrorText, KIND_LABEL, LeadActions, SOURCE_LABEL, STAGE_LABEL, Section, StagePill, istDateTime, isOverdue, useLoad } from "./crm";
import { LeadFormModal } from "./LeadsPage";
import { DemoFeedbackModal, FollowUpDoneModal } from "./modals";

const TZ = "Asia/Kolkata";
const TIME = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: true });
const DAY = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, day: "numeric" });
const MON = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, month: "short" });

export function DashboardPage() {
  const { data, error, reload } = useLoad(S.getDashboard);
  const nav = useNavigate();
  const [adding, setAdding] = useState(false);
  const [doneFu, setDoneFu] = useState<S.FollowUp | null>(null);
  const [doneDemo, setDoneDemo] = useState<S.Demo | null>(null);
  if (error) return <ErrorText msg={error} />;
  if (!data) return <p className="text-sm text-slate-500">Loading…</p>;
  const k = data.kpis;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Total leads" value={k.total} icon={<Users className="h-5 w-5" />} tone="brand" onClick={() => nav("/sales/leads")} />
        <StatCard label="New leads" value={k.new} icon={<UserPlus className="h-5 w-5" />} tone="emerald" onClick={() => nav("/sales/leads?stage=new")} />
        <StatCard label="Demos scheduled" value={k.demos_scheduled} icon={<CalendarClock className="h-5 w-5" />} tone="violet" onClick={() => nav("/sales/demos")} />
        <StatCard label="Demos completed" value={k.demos_completed} icon={<CalendarCheck2 className="h-5 w-5" />} tone="cyan" onClick={() => nav("/sales/demos?view=completed")} />
        <StatCard label="Active opportunities" value={k.active} icon={<Layers className="h-5 w-5" />} tone="accent" onClick={() => nav("/sales/leads?stage=active")} />
        <StatCard label="Won (customers)" value={k.won} icon={<Trophy className="h-5 w-5" />} tone="emerald" onClick={() => nav("/sales/customers")} />
      </div>

      <Section title="Sales pipeline" actions={<Link to="/sales/pipeline" className="text-sm font-semibold text-brand-600 hover:text-brand-700">View pipeline →</Link>}>
        <PipelineStrip pipeline={data.pipeline} />
      </Section>

      {(data.no_next_step_count > 0 || data.unassigned > 0) && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {data.unassigned > 0 && <Link to="/sales/leads?owner=none" className="font-semibold hover:underline">{data.unassigned} unassigned lead{data.unassigned === 1 ? "" : "s"}</Link>}
          {data.no_next_step_count > 0 && (
            <span>{data.no_next_step_count} open lead{data.no_next_step_count === 1 ? " has" : "s have"} no next follow-up:{" "}
              {data.no_next_step.slice(0, 5).map((l, i) => <span key={l.id}>{i > 0 && ", "}<Link to={`/sales/lead/${l.id}`} className="font-semibold hover:underline">{l.company}</Link></span>)}
              {data.no_next_step_count > 5 && " …"}</span>
          )}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2 xl:grid-cols-3">
        <TodaysTasks data={data} onFollowUp={setDoneFu} onDemo={setDoneDemo} />
        <UpcomingDemos demos={data.upcoming_demos} />
        <LeadSources sources={data.sources_month} />
      </div>

      <Section title="Recent leads" icon={<Users />} actions={<Button size="sm" variant="accent" onClick={() => setAdding(true)}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Add Lead</span></Button>}>
        <div className="-mx-5 -mb-5">
          <DataTable rows={data.recent} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)} emptyMessage="No leads yet."
            columns={[
              { header: "Company name", render: (l) => <span className="font-semibold text-ink">{l.company}</span> },
              { header: "Contact person", render: (l) => l.contact_name || "-" },
              { header: "City", render: (l) => l.city || "-" },
              { header: "Monthly jobs", render: (l) => (l.jobs_month ? l.jobs_month.toLocaleString("en-IN") : "-") },
              { header: "Shipment types", render: (l) => l.streams.length ? (
                <div className="flex flex-wrap gap-1">{l.streams.map((s) => <span key={s} className="rounded-md bg-brand-50 px-1.5 py-0.5 text-xs font-medium text-brand-700">{short(s)}</span>)}</div>
              ) : "-" },
              { header: "Status", render: (l) => <StagePill stage={l.stage} /> },
              { header: "Next follow-up", render: (l) => l.next_followup ? (
                <span className={`inline-flex items-center gap-1.5 whitespace-nowrap ${isOverdue(l.next_followup.due_at) ? "font-semibold text-rose-600" : ""}`}>
                  <CalendarDays className="h-4 w-4 text-slate-400" />{istDateTime(l.next_followup.due_at)}</span>
              ) : <span className="text-slate-400">-</span> },
              { header: "Assigned to", render: (l) => l.owner_name || <span className="text-slate-400">Unassigned</span> },
              { header: "Actions", render: (l) => <LeadActions lead={l} /> },
            ]} />
        </div>
      </Section>

      <Section title="Sales performance" icon={<Trophy />}>
        <div className="-mx-5 -mb-5">
          <DataTable rows={data.people} keyFor={(p) => p.id ?? "none"} emptyMessage="No leads yet."
            columns={[
              { header: "Salesperson", render: (p) => <span className="font-medium text-ink">{p.name}</span> },
              { header: "Leads", render: (p) => p.leads },
              { header: "Open", render: (p) => p.open },
              { header: "Demos done", render: (p) => p.demos },
              { header: "Won", render: (p) => p.won },
              { header: "Lost", render: (p) => p.lost },
              { header: "Conversion", render: (p) => `${p.conversion}%` },
            ]} />
        </div>
      </Section>

      {adding && <LeadFormModal onClose={() => setAdding(false)} onSaved={(id) => nav(`/sales/lead/${id}`)} />}
      {doneFu && <FollowUpDoneModal followup={doneFu} onClose={() => setDoneFu(null)} onDone={() => { setDoneFu(null); reload(); }} />}
      {doneDemo && <DemoFeedbackModal demo={doneDemo} onClose={() => setDoneDemo(null)} onDone={() => { setDoneDemo(null); reload(); }} />}
    </div>
  );
}

const short = (s: string) => s.replace("Import", "Imp").replace("Export", "Exp");

// ------------------------------------------------------------------ the pipeline strip

/** Each stage's own wash (design tokens). */
export const STAGE_WASH: Record<S.Stage, string> = {
  new: "bg-brand-100 text-brand-900", discussion: "bg-brand-50 text-brand-900", demo_scheduled: "bg-cyan-100 text-cyan-900",
  decision_pending: "bg-amber-100 text-amber-900", on_hold: "bg-slate-200 text-slate-800",
  implementation_pending: "bg-accent-100 text-accent-900", won: "bg-emerald-100 text-emerald-900", lost: "bg-rose-100 text-rose-900",
};
const ARROW = 14;
const chevron = (first: boolean, last: boolean) => ({
  clipPath: `polygon(0 0, ${last ? "100%" : `calc(100% - ${ARROW}px)`} 0, 100% 50%, ${last ? "100%" : `calc(100% - ${ARROW}px)`} 100%, 0 100%, ${first ? "0" : `${ARROW}px`} 50%)`,
});

export function PipelineStrip({ pipeline, active, onPick }: { pipeline: { stage: S.Stage; count: number }[]; active?: string; onPick?: (s: S.Stage) => void }) {
  const total = pipeline.reduce((a, p) => a + p.count, 0);
  return (
    <div className="-mx-1 overflow-x-auto px-1 pb-1">
      <div className="flex min-w-[880px] gap-1">
        {pipeline.map((p, i) => {
          const body = (
            <>
              <span className="text-sm font-semibold leading-tight">{STAGE_LABEL[p.stage]}</span>
              <span className="mt-0.5 text-sm"><b className="tabular-nums">{p.count}</b> <span className="opacity-70">({total ? Math.round((100 * p.count) / total) : 0}%)</span></span>
            </>
          );
          const cls = `flex min-h-[68px] flex-1 flex-col items-center justify-center px-6 text-center transition hover:brightness-95 ${STAGE_WASH[p.stage]} ${active === p.stage ? "ring-2 ring-inset ring-brand-600" : ""}`;
          return onPick
            ? <button key={p.stage} type="button" onClick={() => onPick(p.stage)} className={cls} style={chevron(i === 0, i === pipeline.length - 1)}>{body}</button>
            : <Link key={p.stage} to={`/sales/leads?stage=${p.stage}`} className={cls} style={chevron(i === 0, i === pipeline.length - 1)}>{body}</Link>;
        })}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ today's tasks, upcoming demos, sources

function TodaysTasks({ data, onFollowUp, onDemo }: { data: S.Dashboard; onFollowUp: (f: S.FollowUp) => void; onDemo: (d: S.Demo) => void }) {
  type Task = { key: string; at: string; label: string; leadId: string; late: boolean; done: () => void };
  const tasks: Task[] = [
    ...data.today.demo_items.map((d) => ({ key: `d${d.id}`, at: d.at, label: `Demo - ${d.company ?? ""} (${d.demo_type === "online" ? "Online" : "In person"})`,
                                           leadId: d.lead_id, late: false, done: () => onDemo(d) })),
    ...data.today.items.map((f) => ({ key: `f${f.id}`, at: f.due_at, label: `${KIND_LABEL[f.kind]} - ${f.company}`, leadId: f.lead_id,
                                      late: isOverdue(f.due_at), done: () => onFollowUp(f) })),
  ].sort((a, b) => a.at.localeCompare(b.at));
  return (
    <Section title={<span className="flex items-center gap-2">Today's tasks <Count n={tasks.length} /></span>} icon={<ClipboardList />}
             actions={<Link to="/sales/followups" className="text-sm font-medium text-brand-600 hover:text-brand-700">All</Link>}>
      {tasks.length === 0 ? <EmptyState title="Nothing due today" text="Every open lead has its next step planned for later." /> : (
        <ul className="-my-1 divide-y divide-slate-100">
          {tasks.slice(0, 8).map((t) => (
            <li key={t.key} className="flex items-center gap-3 py-2">
              <input type="checkbox" checked={false} onChange={t.done} title="Mark done" aria-label={`Mark done: ${t.label}`}
                     className="h-4 w-4 shrink-0 cursor-pointer rounded border-slate-300 accent-brand-600" />
              <Link to={`/sales/lead/${t.leadId}`} className="min-w-0 flex-1 truncate text-sm text-slate-800 hover:text-brand-700">{t.label}</Link>
              <span className={`whitespace-nowrap text-sm tabular-nums ${t.late ? "font-semibold text-rose-600" : "text-slate-500"}`}>
                {t.late ? istDateTime(t.at) : TIME.format(new Date(t.at))}</span>
            </li>
          ))}
          {tasks.length > 8 && <li className="pt-2 text-sm"><Link to="/sales/followups" className="font-medium text-brand-600">{tasks.length - 8} more…</Link></li>}
        </ul>
      )}
    </Section>
  );
}

function UpcomingDemos({ demos }: { demos: S.Demo[] }) {
  return (
    <Section title={<span className="flex items-center gap-2">Upcoming demos <Count n={demos.length} /></span>} icon={<CalendarDays />}
             actions={<Link to="/sales/demos" className="text-sm font-medium text-brand-600 hover:text-brand-700">All</Link>}>
      {demos.length === 0 ? <EmptyState title="No demos booked" text="Book one from a lead's page." /> : (
        <ul className="-my-1 divide-y divide-slate-100">
          {demos.map((d) => (
            <li key={d.id}>
              <Link to={`/sales/lead/${d.lead_id}`} className="flex items-center gap-3 py-2 hover:bg-slate-50">
                <span className="grid w-12 shrink-0 place-items-center rounded-lg bg-brand-50 py-1 text-brand-700">
                  <b className="text-lg leading-none">{DAY.format(new Date(d.at))}</b><span className="text-xs">{MON.format(new Date(d.at))}</span>
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-ink">{d.company}</span>
                  <span className="flex items-center gap-1.5 truncate text-xs text-slate-500">
                    {d.demo_type === "online" ? <Monitor className="h-3.5 w-3.5" /> : <MapPin className="h-3.5 w-3.5" />}
                    {d.demo_type === "online" ? "Online demo" : `In-person demo${d.place ? ` · ${d.place}` : ""}`} · {TIME.format(new Date(d.at))}
                    {d.with_name && ` · ${d.with_name}`}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

/** Five fixed source colours in this order, then "Other" in neutral grey (dataviz: categorical, never
 * cycled; validated on the white card - labels carry the share, so no colour is read alone). */
const SOURCE_COLOURS = ["var(--color-brand-600)", "var(--color-cyan-500)", "var(--color-accent-500)", "var(--color-violet-500)", "var(--color-emerald-500)"];
const OTHER_COLOUR = "var(--color-slate-300)";

function LeadSources({ sources }: { sources: { source: string; leads: number }[] }) {
  const total = sources.reduce((a, s) => a + s.leads, 0);
  const top = sources.slice(0, 5);
  const rest = sources.slice(5).reduce((a, s) => a + s.leads, 0);
  const rows = [...top.map((s, i) => ({ label: SOURCE_LABEL[s.source] ?? s.source, n: s.leads, colour: SOURCE_COLOURS[i] })),
                ...(rest ? [{ label: "Other", n: rest, colour: OTHER_COLOUR }] : [])];
  let acc = 0;
  // 0.6% white gap between slices so neighbours never touch.
  const stops = rows.map((r) => { const a = (100 * acc) / total; acc += r.n; const b = (100 * acc) / total;
    return `${r.colour} ${a}% ${Math.max(a, b - (rows.length > 1 ? 0.6 : 0))}%, white 0 ${b}%`; }).join(", ");
  return (
    <Section title="Lead source (this month)" className="lg:col-span-2 xl:col-span-1">
      {total === 0 ? <EmptyState title="No new leads this month" text="Sources show here as leads come in." /> : (
        <div className="flex flex-wrap items-center gap-6">
          <div className="relative h-36 w-36 shrink-0 rounded-full" style={{ background: `conic-gradient(${stops})` }}
               role="img" aria-label={rows.map((r) => `${r.label} ${r.n}`).join(", ")}>
            <div className="absolute inset-5 grid place-items-center rounded-full bg-white text-center">
              <span><b className="block text-2xl leading-none text-ink">{total}</b><span className="text-xs text-slate-500">leads</span></span>
            </div>
          </div>
          <ul className="min-w-[150px] flex-1 space-y-1.5">
            {rows.map((r) => (
              <li key={r.label} className="flex items-center gap-2 text-sm" title={`${r.n} lead${r.n === 1 ? "" : "s"}`}>
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: r.colour }} />
                <span className="flex-1 text-slate-700">{r.label}</span>
                <span className="tabular-nums text-slate-500">{r.n}</span>
                <span className="w-10 text-right font-semibold tabular-nums text-ink">{Math.round((100 * r.n) / total)}%</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  );
}

function Count({ n }: { n: number }) {
  return <span className="rounded-full bg-brand-50 px-2 py-0.5 text-xs font-semibold tabular-nums text-brand-700">{n}</span>;
}
