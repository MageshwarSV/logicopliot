/** Customers (won leads), Reports and the Team's levels. */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { BarChart3, IndianRupee, Percent, Trophy, Users } from "lucide-react";
import * as S from "../../api/sales";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { DateRangeFilter, FilterBar, FilterSelect } from "../../components/ui/FilterBar";
import { Pill } from "../../components/ui/StatusBadge";
import {
  ErrorText, LEVEL_LABEL, LOST_LABEL, ONBOARDING_LABEL, PLAN_LABEL, SOURCE_LABEL, STAGE_LABEL, Section, StagePill, apiError,
  istDate, plainDate, rupees, useLoad, useSales,
} from "./crm";

export function CustomersPage() {
  const { me } = useSales();
  const nav = useNavigate();
  const { data, error, reload } = useLoad(S.listCustomers);
  const [msg, setMsg] = useState<string | null>(null);
  const save = async (c: S.Customer, b: Parameters<typeof S.editCustomer>[1]) => {
    setMsg(null);
    try { await S.editCustomer(c.id, b); reload(); } catch (e) { setMsg(apiError(e, "Could not save.")); }
  };
  const total = (data?.customers ?? []).reduce((s, c) => s + c.est_revenue, 0);
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard label="Customers" value={data?.customers.length ?? "…"} icon={<Trophy className="h-5 w-5" />} tone="emerald" />
        <StatCard label="Estimated monthly revenue" value={rupees(total)} icon={<IndianRupee className="h-5 w-5" />} tone="brand" />
        <StatCard label="Onboarding" value={(data?.customers ?? []).filter((c) => c.onboarding !== "live").length} icon={<Users className="h-5 w-5" />} tone="accent" />
        <StatCard label="Live" value={(data?.customers ?? []).filter((c) => c.onboarding === "live").length} icon={<Trophy className="h-5 w-5" />} tone="cyan" />
      </div>
      <ErrorText msg={error ?? msg} />
      <Card>
        {data && (
          <DataTable rows={data.customers} keyFor={(c) => c.id} onRowClick={(c) => nav(`/sales/lead/${c.lead_id}`)} emptyMessage="No customers yet - mark a lead Won to add one."
            columns={[
              { header: "Company", render: (c) => <span className="font-medium text-ink">{c.company}</span> },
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
      <p className="text-sm text-slate-500">Nothing is created in Cargora automatically: the Super Admin sets up the customer account, then links it here.</p>
    </div>
  );
}

export function ReportsPage() {
  const [range, setRange] = useState({ from: "", to: "", preset: "custom" });
  const { data, error } = useLoad(() => S.getReports(range.from, range.to), [range.from, range.to]);
  const maxSrc = Math.max(1, ...(data?.by_source ?? []).map((s) => s.leads));
  const maxStage = Math.max(1, ...(data?.pipeline ?? []).map((s) => s.count));
  return (
    <div className="space-y-5">
      <FilterBar onReset={() => setRange({ from: "", to: "", preset: "custom" })}>
        <DateRangeFilter label="Period" from={range.from} to={range.to} preset={range.preset} onChange={(from, to, preset) => setRange({ from, to, preset })} />
      </FilterBar>
      <ErrorText msg={error} />
      {!data ? <p className="text-sm text-slate-500">Loading…</p> : (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard label="Lead to customer" value={`${data.lead_conversion.rate}%`} valueCaption={`${data.lead_conversion.won} of ${data.lead_conversion.leads} leads`} icon={<Percent className="h-5 w-5" />} tone="brand" />
            <StatCard label="Demo to customer" value={`${data.demo_conversion.rate}%`} valueCaption={`${data.demo_conversion.won_after_demo} of ${data.demo_conversion.demos_done} demos`} icon={<Percent className="h-5 w-5" />} tone="violet" />
            <StatCard label="Won / lost" value={`${data.won_lost.won} / ${data.won_lost.lost}`} valueCaption={`${rupees(data.won_lost.won_revenue)} a month won`} icon={<Trophy className="h-5 w-5" />} tone="emerald" />
            <StatCard label="Expected revenue" value={rupees(data.expected_revenue.total)} valueCaption="open proposals, a month" icon={<IndianRupee className="h-5 w-5" />} tone="accent" />
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <Section title="Leads by source" icon={<BarChart3 />}>
              <Bars rows={data.by_source.map((s) => [SOURCE_LABEL[s.source] ?? s.source, s.leads])} max={maxSrc} empty="No leads in this period." />
            </Section>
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

export function TeamPage() {
  const { me, team, reloadTeam } = useSales();
  const [msg, setMsg] = useState<string | null>(null);
  const change = async (m: S.Member, level: S.Level) => {
    setMsg(null);
    try { await S.setLevel(m.id, level); reloadTeam(); } catch (e) { setMsg(apiError(e, "Could not save.")); }
  };
  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-600">
        <b>Admin</b>: everything, and sets levels. <b>Sales Manager</b>: sees every lead, assigns and reassigns. <b>Sales Executive</b>: their own
        leads and unassigned ones (the first to act on an unassigned lead owns it). New sales logins are made in Super Admin &gt; Platform Users &gt; Sales Users.
      </p>
      <ErrorText msg={msg} />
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
        ]} />
      </Card>
    </div>
  );
}
