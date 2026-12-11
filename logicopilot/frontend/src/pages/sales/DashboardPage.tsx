/** Sales CRM dashboard: six numbers, the pipeline, today's work, leads with no next step, the latest
 * leads and each salesperson's numbers - all from the records (backend GET /sales/dashboard). */
import { Link, useNavigate } from "react-router-dom";
import { AlertTriangle, CalendarClock, CalendarCheck2, Clock, Phone, Presentation, Target, Trophy, UserPlus, Users, Briefcase } from "lucide-react";
import * as S from "../../api/sales";
import { StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { Pill } from "../../components/ui/StatusBadge";
import { ErrorText, KIND_LABEL, Section, StagePill, STAGE_LABEL, istDateTime, isOverdue, rupees, useLoad } from "./crm";

export function DashboardPage() {
  const { data, error } = useLoad(S.getDashboard);
  const nav = useNavigate();
  if (error) return <ErrorText msg={error} />;
  if (!data) return <p className="text-sm text-slate-500">Loading…</p>;
  const k = data.kpis;
  const maxCount = Math.max(1, ...data.pipeline.map((p) => p.count));
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Total leads" value={k.total} icon={<Users className="h-5 w-5" />} tone="brand" onClick={() => nav("/sales/leads")} />
        <StatCard label="New leads" value={k.new} icon={<UserPlus className="h-5 w-5" />} tone="cyan" onClick={() => nav("/sales/leads?stage=new")} />
        <StatCard label="Demos scheduled" value={k.demos_scheduled} icon={<CalendarClock className="h-5 w-5" />} tone="violet" onClick={() => nav("/sales/demos")} />
        <StatCard label="Demos completed" value={k.demos_completed} icon={<CalendarCheck2 className="h-5 w-5" />} tone="violet" onClick={() => nav("/sales/demos?view=completed")} />
        <StatCard label="Active opportunities" value={k.active} icon={<Target className="h-5 w-5" />} tone="accent" onClick={() => nav("/sales/leads?stage=open")} />
        <StatCard label="Customers won" value={k.won} icon={<Trophy className="h-5 w-5" />} tone="emerald" onClick={() => nav("/sales/customers")} />
      </div>

      <div className="grid gap-6 xl:grid-cols-5">
        <Section title="Today's activities" icon={<Clock />} className="xl:col-span-3"
                 actions={<Link to="/sales/followups" className="text-sm font-medium text-brand-600 hover:text-brand-700">All follow-ups</Link>}>
          <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Tile label="Calls pending" value={data.today.calls_pending} icon={<Phone className="h-4 w-4" />} />
            <Tile label="Demos today" value={data.today.demos} icon={<Presentation className="h-4 w-4" />} />
            <Tile label="Follow-ups due" value={data.today.followups_due} icon={<CalendarClock className="h-4 w-4" />} />
            <Tile label="Overdue" value={data.today.overdue} icon={<AlertTriangle className="h-4 w-4" />} alert={data.today.overdue > 0} />
          </div>
          {data.today.items.length === 0 && data.today.demo_items.length === 0 ? (
            <EmptyState title="Nothing due today" text="Every open lead has its next follow-up planned for later." />
          ) : (
            <ul className="divide-y divide-slate-100">
              {data.today.demo_items.map((d) => (
                <li key={d.id}>
                  <Link to={`/sales/lead/${d.lead_id}`} className="flex items-center gap-3 py-2.5 hover:bg-slate-50">
                    <Pill tone="violet">Demo</Pill>
                    <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink">{d.company}</span>
                    <span className="text-sm text-slate-500">{istDateTime(d.at)} · {d.with_name}</span>
                  </Link>
                </li>
              ))}
              {data.today.items.map((f) => (
                <li key={f.id}>
                  <Link to={`/sales/lead/${f.lead_id}`} className="flex items-center gap-3 py-2.5 hover:bg-slate-50">
                    <Pill tone={isOverdue(f.due_at) ? "rose" : "brand"}>{KIND_LABEL[f.kind]}</Pill>
                    <span className="min-w-0 flex-1 truncate text-sm"><span className="font-medium text-ink">{f.company}</span>
                      {f.note && <span className="text-slate-500"> - {f.note}</span>}</span>
                    <span className={`whitespace-nowrap text-sm ${isOverdue(f.due_at) ? "font-semibold text-rose-600" : "text-slate-500"}`}>{istDateTime(f.due_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Sales pipeline" icon={<Briefcase />} className="xl:col-span-2">
          <ul className="space-y-2.5">
            {data.pipeline.map((p) => (
              <li key={p.stage}>
                <Link to={`/sales/leads?stage=${p.stage}`} className="block rounded-lg px-1 py-0.5 hover:bg-slate-50">
                  <div className="mb-1 flex justify-between text-sm">
                    <span className="font-medium text-slate-700">{STAGE_LABEL[p.stage]}</span>
                    <span className="tabular-nums text-slate-500">{p.count}{p.monthly_value > 0 && p.stage !== "lost" ? ` · ${rupees(p.monthly_value)}/mo` : ""}</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-100">
                    <div className={`h-2 rounded-full ${p.stage === "won" ? "bg-emerald-500" : p.stage === "lost" ? "bg-rose-400" : "bg-brand-500"}`}
                         style={{ width: `${(p.count / maxCount) * 100}%` }} />
                  </div>
                </Link>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-slate-500">Value before a proposal = jobs a month × 10 pages × ₹2.50.</p>
        </Section>
      </div>

      {(data.no_next_step_count > 0 || data.unassigned > 0) && (
        <Section title="Needs attention" icon={<AlertTriangle />}>
          {data.unassigned > 0 && (
            <p className="mb-3 text-sm text-slate-700">
              <Link to="/sales/leads?owner=none" className="font-semibold text-brand-600 hover:text-brand-700">{data.unassigned} unassigned lead{data.unassigned === 1 ? "" : "s"}</Link>
              {" "}- website requests and imported lists waiting for a salesperson.
            </p>
          )}
          {data.no_next_step_count > 0 && (
            <>
              <p className="mb-2 text-sm text-slate-700">{data.no_next_step_count} open lead{data.no_next_step_count === 1 ? " has" : "s have"} no next follow-up and no reason given:</p>
              <div className="flex flex-wrap gap-2">
                {data.no_next_step.map((l) => (
                  <Link key={l.id} to={`/sales/lead/${l.id}`} className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-sm text-amber-800 hover:bg-amber-100">
                    {l.company}{l.owner_name ? ` · ${l.owner_name}` : ""}
                  </Link>
                ))}
              </div>
            </>
          )}
        </Section>
      )}

      <div className="grid gap-6 xl:grid-cols-5">
        <Section title="Recent leads" icon={<UserPlus />} className="xl:col-span-3"
                 actions={<Link to="/sales/leads" className="text-sm font-medium text-brand-600 hover:text-brand-700">All leads</Link>}>
          <div className="-mx-5">
            <DataTable rows={data.recent} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)} emptyMessage="No leads yet."
              columns={[
                { header: "Company", render: (l) => <span className="font-medium text-ink">{l.company}</span> },
                { header: "Contact", render: (l) => l.contact_name || "-" },
                { header: "Salesperson", render: (l) => l.owner_name || <span className="text-slate-400">Unassigned</span> },
                { header: "Status", render: (l) => <StagePill stage={l.stage} /> },
                { header: "Next follow-up", render: (l) => l.next_followup
                  ? <span className={isOverdue(l.next_followup.due_at) ? "font-semibold text-rose-600" : ""}>{istDateTime(l.next_followup.due_at)}</span>
                  : <span className="text-slate-400">-</span> },
              ]} />
          </div>
        </Section>
        <Section title="Sales performance" icon={<Trophy />} className="xl:col-span-2">
          <div className="-mx-5">
            <DataTable rows={data.people} keyFor={(p) => p.id ?? "none"} emptyMessage="No leads yet."
              columns={[
                { header: "Salesperson", render: (p) => <span className="font-medium text-ink">{p.name}</span> },
                { header: "Leads", render: (p) => p.leads },
                { header: "Demos", render: (p) => p.demos },
                { header: "Won", render: (p) => p.won },
                { header: "Conversion", render: (p) => `${p.conversion}%` },
              ]} />
          </div>
        </Section>
      </div>
    </div>
  );
}

function Tile({ label, value, icon, alert }: { label: string; value: number; icon: React.ReactNode; alert?: boolean }) {
  return (
    <div className={`rounded-xl border px-3.5 py-3 ${alert ? "border-rose-200 bg-rose-50" : "border-slate-200 bg-slate-50"}`}>
      <div className={`flex items-center gap-1.5 text-xs font-medium ${alert ? "text-rose-700" : "text-slate-500"}`}>{icon}{label}</div>
      <div className={`mt-1 text-2xl font-bold tabular-nums ${alert ? "text-rose-700" : "text-ink"}`}>{value}</div>
    </div>
  );
}
