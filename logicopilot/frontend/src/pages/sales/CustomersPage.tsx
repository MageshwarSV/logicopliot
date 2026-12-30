/** Customers (won leads), Reports and the Team's levels. */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { BarChart3, IndianRupee, Percent, Trophy, TrendingUp, Users } from "lucide-react";
import { presetRange } from "../../utils/dateRanges";
import { Plus } from "lucide-react";
import { Button } from "../../components/ui/Button";
import { LeadPickerModal, TargetsModal, WonModal } from "./modals";
import { ImplementationCard } from "./Implementation";
import * as S from "../../api/sales";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { DateRangeFilter, FilterBar, FilterSelect } from "../../components/ui/FilterBar";
import { Input } from "../../components/ui/Input";
import { Pill } from "../../components/ui/StatusBadge";
import {
  ErrorText, LEVEL_LABEL, LOST_LABEL, ONBOARDING_LABEL, PLAN_LABEL, PhoneList, SOURCE_LABEL, STAGE_LABEL, Section, StagePill, apiError, edgeOf,
  istDate, plainDate, rupees, useLoad, useSales,
} from "./crm";

export function CustomersPage() {
  const { me } = useSales();
  const nav = useNavigate();
  const { data, error, reload } = useLoad(S.listCustomers);
  const [msg, setMsg] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [winning, setWinning] = useState<S.Lead | null>(null);
  const save = async (c: S.Customer, b: Parameters<typeof S.editCustomer>[1]) => {
    setMsg(null);
    try { await S.editCustomer(c.id, b); reload(); } catch (e) { setMsg(apiError(e, "Could not save.")); }
  };
  const setups = (data?.customers ?? []).filter((c) => c.stage === "implementation_pending");
  const total = (data?.customers ?? []).reduce((s, c) => s + c.est_revenue, 0);
  return (
    <div className="space-y-5">
      <div className="flex justify-end">
        <Button onClick={() => setPicking(true)}><span className="inline-flex items-center gap-1.5"><Plus className="h-4 w-4" />Add Customer</span></Button>
      </div>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard edge label="Customers" value={data?.customers.length ?? "…"} icon={<Trophy className="h-5 w-5" />} tone="emerald" />
        <StatCard edge label="Estimated monthly revenue" value={rupees(total)} icon={<IndianRupee className="h-5 w-5" />} tone="brand" />
        <StatCard edge label="Being set up (Implementation Pending)" value={setups.length} icon={<Users className="h-5 w-5" />} tone="accent" />
        <StatCard edge label="Live" value={(data?.customers ?? []).filter((c) => c.onboarding === "live").length} icon={<Trophy className="h-5 w-5" />} tone="cyan" />
      </div>
      <ErrorText msg={error ?? msg} />
      {setups.length > 0 && <div className="grid gap-5 lg:grid-cols-2">{setups.map((c) => <ImplementationCard key={c.id} customer={c} onSaved={reload} />)}</div>}
      <Card className={`p-5 md:hidden ${edgeOf("emerald")}`}>
        <PhoneList rows={data?.customers ?? []} keyFor={(c) => c.id} to={(c) => `/sales/lead/${c.lead_id}`} title={(c) => c.company} empty="No customers yet - mark a lead Won to add one."
          sub={(c) => [c.city, c.salesperson_name, c.est_revenue ? `${rupees(c.est_revenue)}/month` : ""].filter(Boolean).join(" · ")} right={(c) => c.stage && <StagePill stage={c.stage} />} />
      </Card>
      <Card className={`hidden md:block ${edgeOf("emerald")}`}>
        {data && (
          <DataTable rows={data.customers} keyFor={(c) => c.id} onRowClick={(c) => nav(`/sales/lead/${c.lead_id}`)} emptyMessage="No customers yet - mark a lead Won to add one."
            columns={[
              { header: "Company", render: (c) => <span className="font-medium text-ink">{c.company}</span> },
              { header: "Stage", render: (c) => (c.stage ? <StagePill stage={c.stage} /> : "-") },
              { header: "Contact", render: (c) => <div><div>{c.contact_name || "-"}</div><div className="text-xs text-slate-500">{c.phone}</div></div> },
              { header: "City", render: (c) => c.city || "-" },
              { header: "Shipment types", render: (c) => <span className="text-xs">{c.streams.join(", ") || "-"}</span> },
              { header: "Subscription", render: (c) => <div className="text-sm">{PLAN_LABEL[c.plan] ?? (c.plan || "-")}{c.platform_fee > 0 && <div className="text-xs text-slate-500">{rupees(c.platform_fee)}/month + ₹{c.price_page}/page</div>}</div> },
              { header: "Est. monthly revenue", render: (c) => rupees(c.est_revenue) },
              { header: "Salesperson", render: (c) => c.salesperson_name || "-" },
              { header: "Converted", render: (c) => <div className="text-sm">{istDate(c.won_at)}{c.start_date && <div className="text-xs text-slate-500">starts {plainDate(c.start_date)}</div>}</div> },
              { header: "Onboarding", render: (c) => (
                <div onClick={(e) => e.stopPropagation()} className="w-36">
                  <FilterSelect value={c.onboarding} onChange={(e) => void save(c, { onboarding: e.target.value })} aria-label="Onboarding status">
                    {S.ONBOARDING.map((o) => <option key={o} value={o}>{ONBOARDING_LABEL[o]}</option>)}
                  </FilterSelect>
                </div>) },
              ...(me?.level === "admin" ? [{ header: "Customer account", render: (c: S.Customer) => (
                <div onClick={(e) => e.stopPropagation()} className="w-48">
                  <FilterSelect value={c.tenant_id ?? ""} onChange={(e) => void save(c, { tenant_id: e.target.value || null })} aria-label="Linked customer account">
                    <option value="">Not linked yet</option>
                    {data.tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                  </FilterSelect>
                </div>) }] : []),
            ]} />
        )}
      </Card>
      <p className="text-sm text-slate-500">A customer is a lead marked Won. Nothing is created in Cargora automatically: the Super Admin sets up the customer account, then links it here.</p>
      {picking && <LeadPickerModal title="Add customer - which lead was won?" onClose={() => setPicking(false)} onPick={(l) => { setPicking(false); setWinning(l); }} />}
      {winning && <WonModal lead={winning} onClose={() => setWinning(null)} onDone={() => { setWinning(null); reload(); }} />}
    </div>
  );
}

export function ReportsPage() {
  const month = presetRange("this_month") ?? ["", ""];
  const [range, setRange] = useState({ from: month[0], to: month[1], preset: "this_month" });
  const { data, error } = useLoad(() => S.getReports(range.from, range.to), [range.from, range.to]);
  const maxStage = Math.max(1, ...(data?.pipeline ?? []).map((s) => s.count));
  return (
    <div className="space-y-5">
      <FilterBar onReset={() => setRange({ from: month[0], to: month[1], preset: "this_month" })}>
        <DateRangeFilter label="Period" from={range.from} to={range.to} preset={range.preset} onChange={(from, to, preset) => setRange({ from, to, preset })} />
      </FilterBar>
      <ErrorText msg={error} />
      {!data ? <p className="text-sm text-slate-500">Loading…</p> : (
        <>
          <div className="grid gap-5 lg:grid-cols-5">
            <div className="grid grid-cols-2 gap-4 lg:col-span-2 lg:grid-cols-1">
              <StatCard edge label="Won deals" value={data.won_lost.won} valueCaption={`${rupees(data.won_lost.won_revenue)} a month`} icon={<Trophy className="h-5 w-5" />} tone="amber" />
              <StatCard edge label="Active deals" value={data.pipeline.filter((p) => ["demo_scheduled", "decision_pending", "implementation_pending"].includes(p.stage)).reduce((a, p) => a + p.count, 0)}
                        valueCaption="demo scheduled, decision or implementation pending" icon={<TrendingUp className="h-5 w-5" />} tone="accent" />
              <StatCard edge label="Expected revenue" value={rupees(data.expected_revenue.total)} valueCaption="open proposals, a month" icon={<IndianRupee className="h-5 w-5" />} tone="emerald" />
              <StatCard edge label="Conversion rate" value={`${data.lead_conversion.rate}%`} valueCaption={`${data.lead_conversion.won} of ${data.lead_conversion.leads} leads won`} icon={<Users className="h-5 w-5" />} tone="brand" />
            </div>
            <Section title="Leads by source" className="lg:col-span-3">
              <SourceBars rows={data.by_source} />
            </Section>
          </div>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard edge label="Lead to customer" value={`${data.lead_conversion.rate}%`} valueCaption={`${data.lead_conversion.won} of ${data.lead_conversion.leads} leads`} icon={<Percent className="h-5 w-5" />} tone="brand" />
            <StatCard edge label="Demo to customer" value={`${data.demo_conversion.rate}%`} valueCaption={`${data.demo_conversion.won_after_demo} of ${data.demo_conversion.demos_done} demos`} icon={<Percent className="h-5 w-5" />} tone="violet" />
            <StatCard edge label="Won / lost" value={`${data.won_lost.won} / ${data.won_lost.lost}`} valueCaption={`${rupees(data.won_lost.won_revenue)} a month won`} icon={<Trophy className="h-5 w-5" />} tone="emerald" />
            <StatCard edge label="Lost" value={data.won_lost.lost} valueCaption="see the reasons below" icon={<BarChart3 className="h-5 w-5" />} tone="rose" />
          </div>
          <div className="grid gap-5">
            <Section title="Pipeline distribution" icon={<BarChart3 />}>
              <Bars rows={data.pipeline.map((p) => [STAGE_LABEL[p.stage], p.count])} max={maxStage} empty="No leads in this period." />
            </Section>
          </div>
          <Section title="Leads by salesperson" icon={<Users />}>
            <div className="-mx-5">
              <DataTable rows={data.by_person} keyFor={(p) => p.name} emptyMessage="No leads in this period." columns={[
                { header: "Salesperson", render: (p) => <span className="font-medium text-ink">{p.name}</span> },
                { header: "Leads", render: (p) => p.leads }, { header: "Demos done", render: (p) => p.demos },
                { header: "Won", render: (p) => p.won }, { header: "Lost", render: (p) => p.lost },
                { header: "Won revenue / month", render: (p) => rupees(p.revenue) },
              ]} />
            </div>
          </Section>
          <div className="grid gap-5 lg:grid-cols-2">
            <Section title="Why leads were lost" icon={<BarChart3 />}>
              <Bars rows={data.won_lost.lost_reasons.map((r) => [LOST_LABEL[r.reason] ?? r.reason, r.leads])} max={Math.max(1, ...data.won_lost.lost_reasons.map((r) => r.leads))} empty="No lost leads in this period." tone="bg-rose-400" />
            </Section>
            <Section title="Monthly sales performance" icon={<BarChart3 />}>
              <div className="-mx-5">
                <DataTable rows={data.monthly} keyFor={(m) => m.month} emptyMessage="Nothing in this period." columns={[
                  { header: "Month", render: (m) => <span className="font-medium text-ink">{new Date(`${m.month}-01T12:00:00`).toLocaleDateString("en-GB", { month: "short", year: "numeric" })}</span> },
                  { header: "New leads", render: (m) => m.leads }, { header: "Demos", render: (m) => m.demos },
                  { header: "Won", render: (m) => m.won }, { header: "Revenue / month", render: (m) => rupees(m.revenue) },
                ]} />
              </div>
            </Section>
          </div>
          <Section title="Expected revenue - open proposals" icon={<IndianRupee />}>
            <div className="-mx-5">
              <DataTable rows={data.expected_revenue.leads} keyFor={(e) => e.lead_id} emptyMessage="No open proposals." columns={[
                { header: "Company", render: (e) => <span className="font-medium text-ink">{e.company}</span> },
                { header: "Status", render: (e) => <StagePill stage={e.stage} /> },
                { header: "Salesperson", render: (e) => e.owner_name || "-" },
                { header: "Expected close", render: (e) => plainDate(e.expected_close) || "-" },
                { header: "Revenue / month", render: (e) => rupees(e.est_revenue) },
              ]} />
            </div>
          </Section>
        </>
      )}
    </div>
  );
}

/** Leads by source: the dashboard donut's five colours in the same order, then "Other" in grey. */
const SOURCE_COLOURS = ["bg-brand-600", "bg-cyan-500", "bg-accent-500", "bg-violet-500", "bg-emerald-500"];
function SourceBars({ rows }: { rows: { source: string; leads: number }[] }) {
  const sorted = [...rows].filter((r) => r.leads > 0).sort((a, b) => b.leads - a.leads);
  const total = sorted.reduce((a, r) => a + r.leads, 0);
  if (!total) return <p className="text-sm text-slate-500">No leads in this period.</p>;
  const rest = sorted.slice(5).reduce((a, r) => a + r.leads, 0);
  const shown: [string, number, string][] = [...sorted.slice(0, 5).map((r, i): [string, number, string] => [SOURCE_LABEL[r.source] ?? r.source, r.leads, SOURCE_COLOURS[i]]),
                                             ...(rest ? [["Other", rest, "bg-slate-300"] as [string, number, string]] : [])];
  const max = Math.max(...shown.map(([, n]) => n));
  return (
    <ul className="space-y-3">
      {shown.map(([label, n, colour]) => (
        <li key={label} className="flex items-center gap-3 text-sm" title={`${n} lead${n === 1 ? "" : "s"}`}>
          <span className="w-24 shrink-0 text-right text-slate-700">{label}</span>
          <span className="h-6 flex-1"><span className={`block h-6 rounded-r-md ${colour}`} style={{ width: `${Math.max(2, (n / max) * 100)}%` }} /></span>
          <span className="w-20 shrink-0 tabular-nums"><b className="text-ink">{Math.round((100 * n) / total)}%</b> <span className="text-slate-500">({n})</span></span>
        </li>
      ))}
    </ul>
  );
}

function Bars({ rows, max, empty, tone = "bg-brand-500" }: { rows: [string, number][]; max: number; empty: string; tone?: string }) {
  if (!rows.some(([, n]) => n > 0)) return <p className="text-sm text-slate-500">{empty}</p>;
  return (
    <ul className="space-y-2.5">
      {rows.map(([label, n]) => (
        <li key={label}>
          <div className="mb-1 flex justify-between text-sm"><span className="text-slate-700">{label}</span><span className="tabular-nums text-slate-500">{n}</span></div>
          <div className="h-2 rounded-full bg-slate-100"><div className={`h-2 rounded-full ${tone}`} style={{ width: `${(n / max) * 100}%` }} /></div>
        </li>
      ))}
    </ul>
  );
}

/** The team's one meeting link: every online demo gets it by itself. */
function MeetLink({ saved, canEdit }: { saved: S.Me; canEdit: boolean }) {
  const { reloadMe } = useSales();
  const [link, setLink] = useState(saved.meet_link ?? "");
  const [name, setName] = useState(saved.contact_name ?? "");
  const [phone, setPhone] = useState(saved.contact_phone ?? "");
  const [joinName, setJoinName] = useState(saved.join_name ?? "");
  const [joinPhone, setJoinPhone] = useState(saved.join_phone ?? "");
  const same = joinName.trim() === (saved.join_name ?? "") && joinPhone.trim() === (saved.join_phone ?? "") && link.trim() === (saved.meet_link ?? "") && name.trim() === (saved.contact_name ?? "") && phone.trim() === (saved.contact_phone ?? "");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setError(null); setMsg(null);
    try {
      const r = await S.setMeetLink({ link, contact_name: name, contact_phone: phone, join_name: joinName, join_phone: joinPhone });
      setMsg(r.filled ? `Saved. ${r.filled} coming demo${r.filled === 1 ? "" : "s"} without a link got it too.` : "Saved.");
      reloadMe();
    } catch (e) { setError(apiError(e, "Could not save.")); }
  };
  return (
    <Card className="p-5">
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="min-w-60 flex-1"><Input label="Meeting link for online demos" value={link} disabled={!canEdit} onChange={(e) => setLink(e.target.value)} placeholder="https://meet.google.com/…" /></div>
        <div className="w-full sm:w-40"><Input label="Customers call" value={name} disabled={!canEdit} onChange={(e) => setName(e.target.value)} /></div>
        <div className="w-full sm:w-44"><Input label="Their mobile number" inputMode="tel" value={phone} disabled={!canEdit} onChange={(e) => setPhone(e.target.value)} /></div>
        <div className="w-full sm:w-40"><Input label="Joins every demo" value={joinName} disabled={!canEdit} onChange={(e) => setJoinName(e.target.value)} /></div>
        <div className="w-full sm:w-44"><Input label="Mobile of who joins" inputMode="tel" value={joinPhone} disabled={!canEdit} onChange={(e) => setJoinPhone(e.target.value)} /></div>
        {canEdit && <Button type="submit" disabled={same}>Save</Button>}
      </form>
      <p className="mt-2 text-xs text-slate-500">Every online demo gets this link; a demo can still have its own. The name and number to call go into the messages to customers. Who joins every demo gets a WhatsApp at 9:00 with the day's demos and 1 hour before each one.</p>
      {msg && <p className="mt-2 text-sm text-emerald-700">{msg}</p>}
      <ErrorText msg={error} />
    </Card>
  );
}

export function TeamPage() {
  const { me, team, reloadTeam } = useSales();
  const [msg, setMsg] = useState<string | null>(null);
  const [editing, setEditing] = useState<S.Member | null>(null);
  const change = async (m: S.Member, level: S.Level) => {
    setMsg(null);
    try { await S.setLevel(m.id, level); reloadTeam(); } catch (e) { setMsg(apiError(e, "Could not save.")); }
  };
  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-600">
        Everyone sees and works every lead and every number, whoever owns it. Only an <b>Admin</b> changes the settings: levels, targets and
        the ERP list. The first to act on an unassigned lead owns it. New sales logins are made in Super Admin &gt; Platform Users &gt; Sales Users.
      </p>
      <ErrorText msg={msg} />
      {me && <MeetLink saved={me} canEdit={me.level === "admin"} />}
      <Card>
        <DataTable rows={team} keyFor={(m) => m.id} emptyMessage="No sales users yet." columns={[
          { header: "Name", render: (m) => <span className="font-medium text-ink">{m.name}</span> },
          { header: "Email", render: (m) => m.email },
          { header: "Level", render: (m) => m.role === "super_admin" ? <Pill tone="brand">Admin (Super Admin)</Pill>
            : me?.level === "admin" ? (
              <div className="w-48"><FilterSelect value={m.level} onChange={(e) => void change(m, e.target.value as S.Level)} aria-label={`Level of ${m.name}`}>
                {(["admin", "manager", "executive"] as const).map((l) => <option key={l} value={l}>{LEVEL_LABEL[l]}</option>)}
              </FilterSelect></div>)
            : <Pill>{LEVEL_LABEL[m.level]}</Pill> },
          { header: "Targets", render: (m) => (
            <div className="flex items-center gap-3">
              <span className="text-sm text-slate-600">
                {m.targets.daily_new} new a day · a week: {m.targets.calls} calls, {m.targets.discussions} discussions, {m.targets.demos} demos, {m.targets.decisions} decisions, {m.targets.handovers} handed over
              </span>
              {me?.level === "admin" && <Button variant="secondary" size="sm" onClick={() => setEditing(m)}>Set</Button>}
            </div>
          ) },
        ]} />
      </Card>
      {editing && <TargetsModal member={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); reloadTeam(); }} />}
    </div>
  );
}
