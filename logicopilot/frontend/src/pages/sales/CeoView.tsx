/** The Dashboard's CEO view (30 Dec 2026): where the business stands and what needs a push. Opens by itself for the
 * Sales admin; everyone can switch between the two views (every number is for everyone). Made for the iPhone first. */
import { Link } from "react-router-dom";
import * as S from "../../api/sales";
import { Card } from "../../components/ui/Card";
import { Pill } from "../../components/ui/StatusBadge";
import { STAGE_LABEL, STAGE_WASH, Section, istDateTime } from "./crm";

export type View = "ceo" | "sales";
const KEPT = "sales-dashboard-view";
export function firstView(level?: S.Level): View {
  try { const v = localStorage.getItem(KEPT); if (v === "ceo" || v === "sales") return v; } catch { /* private window */ }
  return level === "admin" ? "ceo" : "sales";
}
export function ViewSwitch({ view, onPick }: { view: View; onPick: (v: View) => void }) {
  const pick = (v: View) => { try { localStorage.setItem(KEPT, v); } catch { /* private window */ } onPick(v); };
  return (
    <div role="group" aria-label="Dashboard view" className="inline-flex overflow-hidden rounded-lg border border-slate-200 bg-white">
      {([["ceo", "CEO view"], ["sales", "Sales view"]] as const).map(([k, label]) => (
        <button key={k} type="button" aria-pressed={view === k} onClick={() => pick(k)}
          className={`min-h-11 px-3.5 text-sm font-semibold ${view === k ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-50"}`}>{label}</button>
      ))}
    </div>
  );
}

const PIPE: { stage: S.Stage; label: string }[] = [
  { stage: "new", label: "New" }, { stage: "trying", label: "Trying" }, { stage: "discussion", label: "Discussion" }, { stage: "demo_scheduled", label: "Demo" },
  { stage: "decision_pending", label: "Decision" }, { stage: "implementation_pending", label: "Setting up" }, { stage: "won", label: "Won" }, { stage: "on_hold", label: "On Hold" },
];

function Number({ label, value, note, red, to }: { label: string; value: number; note: string; red?: boolean; to: string }) {
  return (
    <Link to={to}><Card className="h-full p-4 hover:border-slate-300">
      <p className="text-xs font-medium text-slate-500">{label}</p>
      <p className="mt-1 text-3xl font-bold tabular-nums text-ink">{value}</p>
      <p className={`mt-1 text-xs font-semibold ${red ? "text-rose-600" : "text-slate-500"}`}>{note}</p>
    </Card></Link>
  );
}

export function CeoView({ data }: { data: S.Home }) {
  const c = data.ceo;
  const p = data.pipeline;
  const row = "flex min-h-14 items-center justify-between gap-3 rounded-lg px-2 py-2.5 hover:bg-slate-50";
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Number label="Customers won" value={p.won} note={`${p.implementation_pending} being set up`} to="/sales/customers" />
        <Number label="Waiting for decision" value={p.decision_pending} note={c.decision_late ? `${c.decision_late} late` : "none late"} red={c.decision_late > 0} to="/sales/leads?stage=decision_pending" />
        <Number label="Demos coming" value={c.coming_count} note={c.coming[0] ? `next ${istDateTime(c.coming[0].at)}` : "none booked"} to="/sales/demo" />
        <Number label="Open leads" value={data.tiles.open} note={`${p.new} not called yet`} to="/sales/leads?stage=open" />
      </div>

      <Section title={`Needs your attention · ${c.attention_count}`}>
        {c.attention.length === 0 ? <p className="text-sm text-slate-500">Nothing is late or stuck.</p> : (
          <ul className="-mx-2 divide-y divide-slate-100">
            {c.attention.map((a) => (
              <li key={a.lead_id}>
                <Link to={`/sales/lead/${a.lead_id}`} className={row}>
                  <span className="min-w-0">
                    <span className="block truncate font-semibold text-ink">{a.company}</span>
                    <span className="block text-xs text-slate-500">{[STAGE_LABEL[a.stage], a.owner_name || "Nobody", a.note].filter(Boolean).join(" · ")}</span>
                  </span>
                  <span className="shrink-0"><Pill tone={a.late ? "rose" : "amber"}>{a.why}</Pill></span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {c.attention_count > c.attention.length && <p className="mt-2 text-xs text-slate-500">{c.attention_count - c.attention.length} more in Leads.</p>}
      </Section>

      <Section title="Pipeline" actions={<Link to="/sales/pipeline" className="text-sm font-semibold text-brand-600 hover:text-brand-700">Open the board ›</Link>}>
        <div className="grid grid-cols-4 gap-2 lg:grid-cols-8">
          {PIPE.map((x) => (
            <Link key={x.stage} to={`/sales/leads?stage=${x.stage}`} className={`rounded-xl px-0.5 py-3 text-center ${STAGE_WASH[x.stage]}`}>
              <span className="block text-2xl font-bold tabular-nums">{p[x.stage] ?? 0}</span>
              <span className="block truncate text-xs font-medium tracking-tight">{x.label}</span>
            </Link>
          ))}
        </div>
        <p className="mt-3 text-xs text-slate-500"><Link to="/sales/leads?stage=lost" className="hover:underline">Lost {p.lost ?? 0}</Link></p>
      </Section>

      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Team this week">
          <ul className="divide-y divide-slate-100">
            {c.people.map((x) => (
              <li key={x.name} className="py-3 first:pt-0">
                <p className="flex items-center justify-between gap-3 font-semibold text-ink">{x.name}{x.late > 0 && <Pill tone="rose">{x.late} next steps late</Pill>}</p>
                <p className="mt-1 flex flex-wrap gap-x-4 text-sm text-slate-600">
                  <span>{x.calls} calls, {x.connected} spoke</span><span>{x.demos} demos booked</span><span>{x.won} won</span><span>{x.lost} lost</span></p>
              </li>
            ))}
          </ul>
          {c.people.length === 0 && <p className="text-sm text-slate-500">Nothing yet this week.</p>}
        </Section>
        <Section title="Coming demos" actions={<Link to="/sales/calendar" className="text-sm font-semibold text-brand-600 hover:text-brand-700">Calendar ›</Link>}>
          {c.coming.length === 0 ? <p className="text-sm text-slate-500">No demo booked.</p> : (
            <ul className="-mx-2 divide-y divide-slate-100">
              {c.coming.map((d) => (
                <li key={`${d.lead_id}-${d.at}`}>
                  <Link to={`/sales/lead/${d.lead_id}`} className={row}>
                    <span className="min-w-0"><span className="block truncate font-semibold text-ink">{d.company}</span>
                      <span className="block text-xs text-slate-500">With {d.with_name || "nobody yet"}</span></span>
                    <span className="shrink-0 text-sm text-slate-600">{istDateTime(d.at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>
    </div>
  );
}
