/** Production Support - Ticket dashboard (2026-12-24). One look at the Tickets: what is open and
 *  with whom, what needs attention now (urgent and nobody on it, or past its due date), what came in
 *  and what got fixed over the last days, and how long a fix takes. Read-only; every ticket opens
 *  its own page. Numbers: GET /support/items/dashboard. */
import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle, CheckCircle2, CircleDot, ClipboardList, Clock, Hourglass, LayoutDashboard, Plus, Timer, UserX, Users,
} from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { Alert } from "../../../components/ui/Alert";
import { Button } from "../../../components/ui/Button";
import { Card, StatCard } from "../../../components/ui/Card";
import { SectionHeading } from "../../../components/ui/SectionHeading";
import { Tabs } from "../../../components/ui/Tabs";
import * as api from "../../../api/supportItems";
import { PRIORITY_LABEL, type DashboardTicket, type ItemPriority, type TicketDashboard } from "../../../api/supportItems";
import { KindPill, PriorityPill, StatusPill, errorText } from "./itemsUi";

const PRIORITY_BAR: Record<ItemPriority, string> = {
  blocker: "bg-rose-600", critical: "bg-rose-500", high: "bg-accent-500", medium: "bg-brand-500", low: "bg-slate-400",
};

function Bars({ rows, color = "bg-brand-500", empty }: { rows: { name: string; count: number; color?: string }[]; color?: string; empty: string }) {
  const shown = rows.filter((r) => r.count > 0);
  if (!shown.length) return <p className="py-6 text-center text-sm text-slate-500">{empty}</p>;
  const top = Math.max(...shown.map((r) => r.count));
  return (
    <ul className="space-y-2.5">
      {shown.map((r) => (
        <li key={r.name} className="grid grid-cols-[minmax(0,9rem)_1fr_2rem] items-center gap-3 text-sm">
          <span className="truncate text-slate-700">{r.name}</span>
          <span className="h-2.5 overflow-hidden rounded-full bg-slate-100">
            <span className={`block h-full rounded-full ${r.color ?? color}`} style={{ width: `${Math.max((r.count * 100) / top, 4)}%` }} />
          </span>
          <span className="text-right font-semibold tabular-nums text-ink">{r.count}</span>
        </li>
      ))}
    </ul>
  );
}

function Trend({ rows }: { rows: TicketDashboard["trend"] }) {
  const top = Math.max(1, ...rows.map((r) => Math.max(r.raised, r.fixed)));
  const label = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
  return (
    <div>
      <div className="flex h-44 items-end gap-1.5 border-b border-slate-200 pb-px">
        {rows.map((r) => (
          <div key={r.date} className="flex h-full flex-1 items-end justify-center gap-0.5" title={`${label(r.date)}: ${r.raised} raised, ${r.fixed} fixed`}>
            <span className="w-full max-w-3 rounded-t bg-brand-500" style={{ height: `${(r.raised * 100) / top}%` }} />
            <span className="w-full max-w-3 rounded-t bg-emerald-500" style={{ height: `${(r.fixed * 100) / top}%` }} />
          </div>
        ))}
      </div>
      <div className="mt-1.5 flex gap-1.5 text-[11px] text-slate-500">
        {rows.map((r, i) => <span key={r.date} className="flex-1 text-center">{i % 2 === rows.length % 2 ? "" : label(r.date)}</span>)}
      </div>
      <div className="mt-3 flex items-center gap-4 text-xs text-slate-600">
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-brand-500" />Raised</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-emerald-500" />Fixed</span>
      </div>
    </div>
  );
}

function TicketList({ rows, empty, right }: { rows: DashboardTicket[]; empty: ReactNode; right: (t: DashboardTicket) => ReactNode }) {
  if (!rows.length) return <div className="py-6 text-center text-sm text-slate-500">{empty}</div>;
  return (
    <ul className="divide-y divide-slate-100">
      {rows.map((t) => (
        <li key={t.id}>
          <Link to={`/support/items/${t.id}`} className="-mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-brand-50/60">
            <span className="w-16 shrink-0 text-sm font-semibold text-brand-600">{t.key}</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium text-ink">{t.title}</span>
              <span className="block truncate text-xs text-slate-500">
                {[t.customer, t.job_ref, t.module, t.assigned_to ? `with ${t.assigned_to}` : "nobody on it"].filter(Boolean).join(" · ")}
              </span>
            </span>
            <span className="flex shrink-0 items-center gap-1.5">{right(t)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

const ageText = (d: number) => (d === 0 ? "today" : d === 1 ? "1 day" : `${d} days`);

export function SupportTicketsDashboardPage() {
  const navigate = useNavigate();
  const [days, setDays] = useState("14");
  const [d, setD] = useState<TicketDashboard | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.ticketDashboard(Number(days))
      .then((x) => { if (live) { setD(x); setError(null); } })
      .catch((e) => { if (live) setError(errorText(e, "Could not load the dashboard.")); });
    return () => { live = false; };
  }, [days]);

  const t = d?.totals;
  return (
    <AppShell title="Ticket dashboard" icon={<LayoutDashboard className="h-6 w-6" />}
      subtitle="What is open and with whom, what needs attention, and how fast tickets get fixed."
      actions={<>
        <Button variant="secondary" onClick={() => navigate("/support/items")}><ClipboardList className="h-4 w-4" /> All tickets</Button>
        <Button onClick={() => navigate("/support/items/new")}><Plus className="h-4 w-4" /> New</Button>
      </>}>
      <div className="space-y-5">
        {error && <Alert>{error}</Alert>}
        {!d || !t ? (
          !error && <Card className="p-6 text-sm text-slate-500">Loading…</Card>
        ) : (
          <>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-6">
              <StatCard tinted tone="amber" label="Open" value={t.open} icon={<CircleDot className="h-5 w-5" />} valueCaption="waiting to start" />
              <StatCard tinted tone="brand" label="In progress" value={t.in_progress} icon={<Hourglass className="h-5 w-5" />} valueCaption="being worked on" />
              <StatCard tinted tone="rose" label="High priority" value={t.urgent} icon={<AlertTriangle className="h-5 w-5" />} valueCaption="high, critical, blocker" />
              <StatCard tinted tone="violet" label="Nobody on it" value={t.unassigned} icon={<UserX className="h-5 w-5" />} valueCaption="not assigned" />
              <StatCard tinted tone="emerald" label="Fixed this week" value={t.fixed_7d} icon={<CheckCircle2 className="h-5 w-5" />} valueCaption={`${t.raised_7d} raised this week`} />
              <StatCard tinted tone="cyan" label="Time to fix" value={t.avg_fix_days == null ? "—" : `${t.avg_fix_days} d`} icon={<Timer className="h-5 w-5" />}
                valueCaption={t.fixed_30d ? `average of ${t.fixed_30d} fixed, 30 days` : "nothing fixed in 30 days"} />
            </div>

            <div className="grid gap-5 xl:grid-cols-3">
              <Card className="p-5 xl:col-span-2">
                <SectionHeading icon={<LayoutDashboard />} title="Raised and fixed per day"
                  actions={<Tabs value={days} onChange={setDays} items={[{ key: "14", label: "14 days" }, { key: "30", label: "30 days" }]} />} />
                <Trend rows={d.trend} />
              </Card>
              <Card className="p-5">
                <SectionHeading icon={<AlertTriangle />} title="Needs attention" />
                <p className="mb-2 text-xs text-slate-500">High priority with nobody on it, or past its due date.</p>
                <TicketList rows={d.attention}
                  empty={<span className="flex items-center justify-center gap-2 text-emerald-700"><CheckCircle2 className="h-4 w-4" />Nothing urgent is waiting</span>}
                  right={(x) => <PriorityPill priority={x.priority} />} />
              </Card>
            </div>

            <div className="grid gap-5 lg:grid-cols-3">
              <Card className="p-5">
                <SectionHeading icon={<AlertTriangle />} title="Open by priority" />
                <Bars empty="Nothing open" rows={d.by_priority.map((p) => ({ name: PRIORITY_LABEL[p.name], count: p.count, color: PRIORITY_BAR[p.name] }))} />
              </Card>
              <Card className="p-5">
                <SectionHeading icon={<ClipboardList />} title="Open by area" />
                <Bars empty="Nothing open" rows={d.by_module} color="bg-cyan-500" />
              </Card>
              <Card className="p-5">
                <SectionHeading icon={<Users />} title="Open by customer" />
                <Bars empty="Nothing open" rows={d.by_customer} color="bg-accent-500" />
              </Card>
            </div>

            <div className="grid gap-5 xl:grid-cols-2">
              <Card className="p-5">
                <SectionHeading icon={<Users />} title="Team" />
                {d.people.length === 0 ? (
                  <p className="py-6 text-center text-sm text-slate-500">No ticket is assigned to anyone yet.</p>
                ) : (
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-xs text-slate-500">
                        <th className="pb-2 text-left font-medium">Person</th>
                        <th className="pb-2 text-right font-medium">Open</th>
                        <th className="pb-2 text-right font-medium">In progress</th>
                        <th className="pb-2 text-right font-medium">High priority</th>
                        <th className="pb-2 text-right font-medium">Fixed, 30 days</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {d.people.map((p) => (
                        <tr key={p.name}>
                          <td className="py-2.5 font-medium text-ink">{p.name}</td>
                          <td className="py-2.5 text-right tabular-nums">{p.open}</td>
                          <td className="py-2.5 text-right tabular-nums">{p.in_progress}</td>
                          <td className={`py-2.5 text-right tabular-nums ${p.urgent ? "font-semibold text-rose-600" : ""}`}>{p.urgent}</td>
                          <td className="py-2.5 text-right tabular-nums text-emerald-700">{p.fixed_30d}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {t.unassigned > 0 && <p className="mt-3 text-xs text-slate-500">{t.unassigned} open ticket{t.unassigned === 1 ? " has" : "s have"} nobody on {t.unassigned === 1 ? "it" : "them"}.</p>}
              </Card>
              <Card className="p-5">
                <SectionHeading icon={<Clock />} title="Waiting longest" />
                <TicketList rows={d.oldest} empty="Nothing open"
                  right={(x) => <><StatusPill status={x.status} /><span className="w-14 text-right text-xs font-semibold text-slate-600">{ageText(x.age_days)}</span></>} />
              </Card>
            </div>

            <Card className="p-5">
              <SectionHeading icon={<CheckCircle2 />} title="Recently fixed" />
              <TicketList rows={d.recent_fixed} empty="Nothing fixed yet"
                right={(x) => <><KindPill kind={x.kind} /><StatusPill status={x.status} /></>} />
            </Card>
          </>
        )}
      </div>
    </AppShell>
  );
}
