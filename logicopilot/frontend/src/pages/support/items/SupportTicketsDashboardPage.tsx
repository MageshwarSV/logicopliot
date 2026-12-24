/** Production Support - Ticket dashboard (2026-12-24). Made to answer "what do I take next?" for a small
 *  team: one line that says what to focus on, the numbers (each opens the Tickets list with exactly
 *  those tickets), "Do these first" in the order to take them with a Start button, what is being
 *  worked on, and who carries how much. My work / Team at the top.
 *  Numbers and order: GET /support/items/dashboard. */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle, CheckCircle2, CircleDot, ClipboardList, Clock, Hourglass, LayoutDashboard, ListOrdered, MessageSquare,
  Play, Plus, Target, Users,
} from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { Alert } from "../../../components/ui/Alert";
import { Button } from "../../../components/ui/Button";
import { Card, StatCard } from "../../../components/ui/Card";
import { SectionHeading } from "../../../components/ui/SectionHeading";
import { Tabs } from "../../../components/ui/Tabs";
import * as api from "../../../api/supportItems";
import type { DashboardWho, SupportItem, TicketDashboard } from "../../../api/supportItems";
import { AgePill, FromCustomerPill, PriorityPill, errorText } from "./itemsUi";

const tickets = (n: number) => `${n} ticket${n === 1 ? "" : "s"}`;

/** The one line at the top: the most pressing thing, then what follows it. */
function focusText(d: TicketDashboard): { title: string; more: string } {
  const t = d.totals;
  const whose = d.who === "me" ? "You have" : "The team has";
  const title = t.urgent ? `${whose} ${t.urgent} high priority ${t.urgent === 1 ? "ticket" : "tickets"} not fixed yet`
    : t.late ? `${whose} ${tickets(t.late)} waiting over 2 days`
      : t.open + t.in_progress ? `Nothing high priority or late. ${tickets(t.open + t.in_progress)} to do`
        : "All done. Nothing is waiting";
  const more = [
    t.urgent && t.late ? `${tickets(t.late)} waiting over 2 days` : "",
    t.open && !t.in_progress ? "Nothing is in progress: press Start on the one you take" : "",
    `This week ${t.raised_7d} came in, ${t.fixed_7d} fixed`,
  ].filter(Boolean).join(" · ");
  return { title, more };
}

function TicketRows({ rows, empty, action, showPerson }: {
  rows: SupportItem[]; empty: ReactNode; showPerson: boolean; action?: (t: SupportItem) => ReactNode;
}) {
  if (!rows.length) return <div className="py-6 text-center text-sm text-slate-500">{empty}</div>;
  return (
    <ol className="divide-y divide-slate-100">
      {rows.map((t, n) => (
        <li key={t.id} className="-mx-2 flex items-center gap-3 rounded-lg px-2 hover:bg-brand-50/60">
          <Link to={`/support/items/${t.id}`} className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
            <span className="w-5 shrink-0 text-right text-sm tabular-nums text-slate-400">{n + 1}</span>
            <span className="min-w-48 flex-1">
              <span className="block text-sm font-medium text-ink">{t.title}</span>
              <span className="block text-xs text-slate-500">
                <span className="font-semibold text-brand-700">{t.key}</span>
                {[showPerson && (t.assigned_to || "Nobody"), t.customer, t.job_ref, t.module].filter(Boolean).map((x) => ` · ${x}`)}
              </span>
            </span>
            <span className="flex shrink-0 items-center gap-1.5">
              {t.from_customer && <FromCustomerPill />}
              <PriorityPill priority={t.priority} />
              <AgePill item={t} />
            </span>
          </Link>
          {action?.(t)}
        </li>
      ))}
    </ol>
  );
}

function Trend({ rows }: { rows: TicketDashboard["trend"] }) {
  const top = Math.max(1, ...rows.map((r) => Math.max(r.raised, r.fixed)));
  const label = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
  return (
    <div>
      <div className="flex h-28 items-end gap-1.5 border-b border-slate-200 pb-px">
        {rows.map((r) => (
          <div key={r.date} className="flex h-full flex-1 items-end justify-center gap-0.5" title={`${label(r.date)}: ${r.raised} came in, ${r.fixed} fixed`}>
            <span className="w-full max-w-3 rounded-t bg-brand-500" style={{ height: `${(r.raised * 100) / top}%` }} />
            <span className="w-full max-w-3 rounded-t bg-emerald-500" style={{ height: `${(r.fixed * 100) / top}%` }} />
          </div>
        ))}
      </div>
      <div className="mt-1.5 flex justify-between text-xs text-slate-500">
        <span>{rows.length > 0 && label(rows[0].date)}</span><span>Today</span>
      </div>
      <div className="mt-2 flex items-center gap-4 text-xs text-slate-600">
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-brand-500" />Came in</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-emerald-500" />Fixed</span>
      </div>
    </div>
  );
}

export function SupportTicketsDashboardPage() {
  const navigate = useNavigate();
  const [who, setWho] = useState<DashboardWho | "auto">("auto");
  const [d, setD] = useState<TicketDashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState<string | null>(null);

  const load = useCallback(() => api.ticketDashboard(who)
    .then((x) => { setD(x); setError(null); })
    .catch((e) => setError(errorText(e, "Could not load the dashboard."))), [who]);
  useEffect(() => { load(); }, [load]);

  const start = async (t: SupportItem) => {
    setStarting(t.id);
    try {
      await api.setItemStatus(t.id, "in_progress");
      await load();
    } catch (e) {
      setError(errorText(e, "Could not start this ticket."));
    } finally {
      setStarting(null);
    }
  };

  /** The Tickets list with exactly the tickets a number counts. */
  const open = (filters: Record<string, string>, person = d?.who === "me" ? d.me : "") =>
    navigate(`/support/items?${new URLSearchParams({ scope: "all", ...(person ? { assigned: person } : {}), ...filters })}`);

  const t = d?.totals;
  const focus = d && focusText(d);
  const calm = !!t && !t.urgent && !t.late;
  const topArea = Math.max(1, ...(d?.by_module ?? []).map((m) => m.count));
  return (
    <AppShell title="Ticket dashboard" icon={<LayoutDashboard className="h-6 w-6" />}
      subtitle="What to take first, what is being worked on, and who has how much."
      actions={<>
        <Button variant="secondary" onClick={() => navigate("/support/items")}><ClipboardList className="h-4 w-4" /> Tickets</Button>
        <Button onClick={() => navigate("/support/items/new")}><Plus className="h-4 w-4" /> New</Button>
      </>}>
      <div className="mx-auto max-w-[1400px] space-y-5">
        {error && <Alert>{error}</Alert>}
        {!d || !t || !focus ? (
          !error && <Card className="p-6 text-sm text-slate-500">Loading…</Card>
        ) : (
          <>
            <Card className={`flex flex-wrap items-center justify-between gap-4 p-5 ${calm ? "border-emerald-100 bg-emerald-50/40" : "border-accent-100 bg-accent-50/40"}`}>
              <div className="flex items-center gap-4">
                <span className={calm ? "text-emerald-600" : "text-accent-600"}>
                  {calm ? <CheckCircle2 className="h-7 w-7" /> : <Target className="h-7 w-7" />}
                </span>
                <div>
                  <p className="text-lg font-semibold text-ink">{focus.title}</p>
                  <p className="text-sm text-slate-600">{focus.more}</p>
                </div>
              </div>
              <Tabs value={d.who} onChange={(k) => setWho(k as DashboardWho)}
                items={[{ key: "me", label: "My work" }, { key: "all", label: "Team" }]} />
            </Card>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
              <StatCard tinted tone="rose" label="High priority" value={t.urgent} icon={<AlertTriangle className="h-5 w-5" />}
                valueCaption="not fixed yet" onClick={() => open({ status: "live", priority: "urgent" })} />
              <StatCard tinted tone="accent" label="Over 2 days" value={t.late} icon={<Clock className="h-5 w-5" />}
                valueCaption="not fixed yet" onClick={() => open({ status: "live", older: String(d.late_hours) })} />
              <StatCard tinted tone="cyan" label="From customers" value={t.from_customer} icon={<MessageSquare className="h-5 w-5" />}
                valueCaption="not fixed yet" onClick={() => open({ status: "live", customers: "true" })} />
              <StatCard tinted tone="amber" label="Open" value={t.open} icon={<CircleDot className="h-5 w-5" />}
                valueCaption="not started" onClick={() => open({ status: "open" })} />
              <StatCard tinted tone="brand" label="In progress" value={t.in_progress} icon={<Hourglass className="h-5 w-5" />}
                valueCaption="being worked on" onClick={() => open({ status: "in_progress" })} />
              <StatCard tinted tone="emerald" label="Fixed this week" value={t.fixed_7d} icon={<CheckCircle2 className="h-5 w-5" />}
                valueCaption={`${t.raised_7d} came in`} onClick={() => open({ status: "fixed" })} />
            </div>

            <div className="grid items-start gap-5 xl:grid-cols-3">
              <div className="space-y-5 xl:col-span-2">
                <Card className="p-5">
                  <SectionHeading icon={<ListOrdered />} title="Do these first"
                    actions={t.open > d.do_first.length && <Button size="sm" variant="ghost" onClick={() => open({ status: "open" })}>See all {t.open}</Button>} />
                  <p className="mb-2 text-xs text-slate-500">High priority first, then what waits over 2 days. A customer's ticket comes before ours, the oldest on top.</p>
                  <TicketRows rows={d.do_first} showPerson={d.who === "all"} empty="Nothing is waiting to be started"
                    action={(x) => (!x.assigned_to_id || x.assigned_to_id === d.me) && (
                      <Button size="sm" variant="secondary" isLoading={starting === x.id} disabled={!!starting} onClick={() => start(x)}
                        title={x.from_customer ? "Moves it to In Progress and tells the customer we are working on it" : "Moves it to In Progress"}>
                        {starting !== x.id && <Play className="h-3.5 w-3.5" />} Start
                      </Button>
                    )} />
                </Card>
                <Card className="p-5">
                  <SectionHeading icon={<Hourglass />} title="Being worked on" />
                  <TicketRows rows={d.working} showPerson={d.who === "all"} empty="Nobody has started a ticket. Press Start on the one you take." />
                </Card>
                <Card className="p-5">
                  <SectionHeading icon={<CheckCircle2 />} title="Recently fixed" />
                  <TicketRows rows={d.recent_fixed} showPerson={d.who === "all"} empty="Nothing fixed yet" />
                </Card>
              </div>
              <div className="space-y-5">
                <Card className="p-5">
                  <SectionHeading icon={<Users />} title="Team" />
                  <p className="mb-2 text-xs text-slate-500">Press a name to see that person's tickets. Fixed = last 7 days.</p>
                  {d.people.length === 0 ? (
                    <p className="py-6 text-center text-sm text-slate-500">No ticket is assigned to anyone yet.</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-xs text-slate-500">
                          <th className="pb-2 text-left font-medium">Person</th>
                          <th className="pb-2 pl-2 text-right font-medium">Open</th>
                          <th className="pb-2 pl-2 text-right font-medium">Doing</th>
                          <th className="pb-2 pl-2 text-right font-medium">High</th>
                          <th className="pb-2 pl-2 text-right font-medium">Over 2 days</th>
                          <th className="pb-2 pl-2 text-right font-medium">Fixed</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {d.people.map((p) => (
                          <tr key={p.id} className="hover:bg-brand-50/60">
                            <td className="py-2.5"><button type="button" className="font-medium text-brand-700 hover:underline" onClick={() => open({ status: "live" }, p.id)}>{p.name}</button></td>
                            <td className="py-2.5 text-right tabular-nums">{p.open}</td>
                            <td className="py-2.5 text-right tabular-nums">{p.in_progress}</td>
                            <td className={`py-2.5 text-right tabular-nums ${p.urgent ? "font-semibold text-rose-600" : ""}`}>{p.urgent}</td>
                            <td className={`py-2.5 text-right tabular-nums ${p.late ? "font-semibold text-rose-600" : ""}`}>{p.late}</td>
                            <td className="py-2.5 text-right tabular-nums text-emerald-700">{p.fixed_7d}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </Card>
                <Card className="p-5">
                  <SectionHeading icon={<ClipboardList />} title="Where the problems are" />
                  {d.by_module.length === 0 ? <p className="py-6 text-center text-sm text-slate-500">Nothing open</p> : (
                    <ul className="space-y-1">
                      {d.by_module.map((m) => (
                        <li key={m.name}>
                          <button type="button" onClick={() => open({ status: "live", module: m.name || "none" })}
                            className="-mx-2 grid w-[calc(100%+1rem)] grid-cols-[minmax(0,7rem)_1fr_2rem] items-center gap-3 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-brand-50/60">
                            <span className="truncate text-slate-700">{m.name || "Not set"}</span>
                            <span className="h-2.5 overflow-hidden rounded-full bg-slate-100">
                              <span className="block h-full rounded-full bg-brand-500" style={{ width: `${Math.max((m.count * 100) / topArea, 4)}%` }} />
                            </span>
                            <span className="text-right font-semibold tabular-nums text-ink">{m.count}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </Card>
                <Card className="p-5">
                  <SectionHeading icon={<LayoutDashboard />} title="Last 14 days" />
                  <Trend rows={d.trend} />
                </Card>
              </div>
            </div>

          </>
        )}
      </div>
    </AppShell>
  );
}
