/** Production Support - Tickets: the list. Opens on My tickets (assigned to me or raised by me),
 *  All tickets next to it; then Open / In Progress / Fixed / All, filters, search; + New opens the
 *  chat (type or speak) to raise one. With `archived` it is the Archived tickets page (sidebar):
 *  Fixed tickets that were archived, or Fixed more than archive_after_days ago. The Ticket
 *  dashboard opens it already filtered: ?scope, status, priority, assigned, module, older, customers. */
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Archive, ClipboardList, Plus } from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { Alert } from "../../../components/ui/Alert";
import { Button } from "../../../components/ui/Button";
import { Card } from "../../../components/ui/Card";
import { DataTable, type Column } from "../../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../../components/ui/FilterBar";
import { Tabs } from "../../../components/ui/Tabs";
import * as api from "../../../api/supportItems";
import type { ItemList, ItemOptions, SupportItem } from "../../../api/supportItems";
import { AgePill, FromCustomerPill, KindPill, PriorityPill, StatusPill, cameFrom, errorText, when } from "./itemsUi";

type Scope = "mine" | "all";
type StatusTab = "live" | "open" | "in_progress" | "fixed" | "all";

/** A new address (from the dashboard, or the menu) starts the list afresh with that address's filters. */
export function SupportItemsPage({ archived = false }: { archived?: boolean }) {
  const [params] = useSearchParams();
  return <TicketList key={params.toString()} archived={archived} start={params} />;
}

function TicketList({ archived, start }: { archived: boolean; start: URLSearchParams }) {
  const navigate = useNavigate();
  const [scope, setScope] = useState<Scope>(archived || start.get("scope") === "all" ? "all" : "mine");
  const [tab, setTab] = useState<StatusTab>((start.get("status") as StatusTab | null) ?? "open");
  const [module, setModule] = useState(start.get("module") ?? "");
  const [older, setOlder] = useState(start.get("older") ?? "");
  const [customers, setCustomers] = useState(start.get("customers") ?? "");
  const [kind, setKind] = useState("");
  const [priority, setPriority] = useState(start.get("priority") ?? "");
  const [assigned, setAssigned] = useState(start.get("assigned") ?? "");
  const [customer, setCustomer] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [data, setData] = useState<ItemList | null>(null);
  const [opts, setOpts] = useState<ItemOptions | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.itemOptions().then(setOpts).catch(() => undefined); }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await api.listItems({
        status: archived || tab === "all" ? undefined : tab,
        archived: archived ? "true" : undefined,
        assigned: scope === "mine" ? "mine" : assigned || undefined,
        kind: kind || undefined, priority: priority || undefined,
        tenant_id: customer || undefined, q: search || undefined,
        module: module || undefined, older_hours: older || undefined, from_customer: customers || undefined,
      }));
    } catch (err) {
      setError(errorText(err, "Could not load the list."));
    }
  }, [archived, scope, tab, kind, priority, assigned, customer, search, module, older, customers]);
  useEffect(() => { load(); }, [load]);

  const rows = data?.items ?? [];
  const counts = data?.counts;
  const total = counts ? counts.open + counts.in_progress + counts.fixed : undefined;

  const serial = new Map(rows.map((i, n) => [i.id, n + 1]));

  const columns: Column<SupportItem>[] = [
    { header: "No.", render: (i) => <span className="text-slate-500">{serial.get(i.id)}</span> },
    { header: "ID", render: (i) => <span className="font-semibold text-brand-700">{i.key}</span>, className: "w-24" },
    {
      header: "Age",
      render: (i) => <div className="flex flex-col items-start gap-1"><AgePill item={i} />
        {(tab === "all" || tab === "live") && !archived && i.status !== "fixed" && <StatusPill status={i.status} />}</div>,
    },
    {
      header: "Came in",
      render: (i) => <><p className="text-slate-600">{when(i.created_at)}</p>
        {i.fixed_at && <p className="text-xs text-emerald-700">Fixed {when(i.fixed_at)}</p>}</>,
    },
    {
      header: "Title",
      render: (i) => (
        <div className="min-w-56 whitespace-normal">
          <p className="font-medium text-ink">
            {i.title}{i.from_customer && <span className="ml-2 align-middle"><FromCustomerPill /></span>}
          </p>
          <p className="text-xs text-slate-500">
            {[i.customer, i.job_ref, i.module].filter(Boolean).join(" · ") || i.product}
          </p>
        </div>
      ),
    },
    {
      header: "Type / Priority",
      render: (i) => <div className="flex flex-col items-start gap-1"><KindPill kind={i.kind} /><PriorityPill priority={i.priority} /></div>,
    },
    { header: "Assigned to", render: (i) => i.assigned_to || <span className="text-slate-400">Nobody</span> },
    {
      header: "Raised by",
      render: (i) => <><p className="text-ink">{i.raised_by}</p><p className="text-xs text-slate-500">{cameFrom(i.source)}</p></>,
    },
  ];

  return (
    <AppShell title={archived ? "Archived tickets" : "Tickets"}
      subtitle={archived
        ? `Fixed tickets move here ${data?.archive_after_days ?? 7} days after they were fixed, or when someone presses Archive.`
        : "Raise one by typing or speaking - the AI writes it up. Open, In Progress, Fixed."}
      icon={archived ? <Archive className="h-6 w-6" /> : <ClipboardList className="h-6 w-6" />}
      actions={archived ? undefined : <Button onClick={() => navigate("/support/items/new")}><Plus className="h-4 w-4" /> New</Button>}>
      <div className="mx-auto max-w-[1400px] space-y-4">
        {error && <Alert>{error}</Alert>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs value={scope} onChange={(k) => setScope(k as Scope)} items={[
            { key: "mine", label: "My tickets", count: data?.mine_open },
            { key: "all", label: "All tickets" },
          ]} />
          {!archived && <Tabs value={tab} onChange={(k) => setTab(k as StatusTab)} items={[
            { key: "live", label: "Not fixed", count: counts && counts.open + counts.in_progress },
            { key: "open", label: "Open", count: counts?.open },
            { key: "in_progress", label: "In Progress", count: counts?.in_progress },
            { key: "fixed", label: "Fixed", count: counts?.fixed },
            { key: "all", label: "All", count: total },
          ]} />}
        </div>
        <FilterBar onReset={() => { setKind(""); setPriority(""); setAssigned(""); setCustomer(""); setModule(""); setOlder(""); setCustomers(""); setQ(""); setSearch(""); }}>
          <FilterField label="Search" width="w-64">
            <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") setSearch(q.trim()); }}
              placeholder="RD-0012, words, job number" onBlur={() => setSearch(q.trim())}
              className="rounded-lg border border-slate-200 px-3 py-2 text-sm shadow-sm focus:border-brand-500 focus:outline-none" />
          </FilterField>
          <FilterField label="Type" width="w-40">
            <FilterSelect value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">All</option>
              <option value="defect">Defect</option>
              <option value="requirement">Requirement</option>
            </FilterSelect>
          </FilterField>
          <FilterField label="Priority" width="w-40">
            <FilterSelect value={priority} onChange={(e) => setPriority(e.target.value)}>
              <option value="">All</option>
              <option value="urgent">High and above</option>
              {(opts?.priorities ?? []).map((p) => <option key={p} value={p}>{api.PRIORITY_LABEL[p]}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Age" width="w-40">
            <FilterSelect value={older} onChange={(e) => setOlder(e.target.value)}>
              <option value="">Any</option>
              <option value="24">Over 1 day</option>
              <option value="48">Over 2 days</option>
            </FilterSelect>
          </FilterField>
          <FilterField label="Area" width="w-40">
            <FilterSelect value={module} onChange={(e) => setModule(e.target.value)}>
              <option value="">All</option>
              {(opts?.modules ?? []).map((m) => <option key={m} value={m}>{m}</option>)}
              <option value="none">Not set</option>
            </FilterSelect>
          </FilterField>
          <FilterField label="Raised by" width="w-40">
            <FilterSelect value={customers} onChange={(e) => setCustomers(e.target.value)}>
              <option value="">Anyone</option>
              <option value="true">Customers</option>
            </FilterSelect>
          </FilterField>
          {scope === "all" && (
            <FilterField label="Assigned to" width="w-48">
              <FilterSelect value={assigned} onChange={(e) => setAssigned(e.target.value)}>
                <option value="">Anyone</option>
                <option value="none">Nobody yet</option>
                {(opts?.people ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </FilterSelect>
            </FilterField>
          )}
          <FilterField label="Customer" width="w-48">
            <FilterSelect value={customer} onChange={(e) => setCustomer(e.target.value)}>
              <option value="">All</option>
              {(opts?.customers ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </FilterSelect>
          </FilterField>
        </FilterBar>
        <Card className="overflow-hidden">
          <DataTable columns={columns} rows={rows} keyFor={(i) => i.id} headClassName="bg-slate-50"
            onRowClick={(i) => navigate(`/support/items/${i.id}`)}
            emptyMessage={data ? (archived ? "No archived tickets." : "Nothing here. Press New to raise a requirement or a defect.") : "Loading…"} />
        </Card>
        {!archived && !!data?.archived_count && (
          <p className="text-center text-xs text-slate-500">
            {data.archived_count} older Fixed {data.archived_count === 1 ? "ticket is" : "tickets are"} in{" "}
            <button type="button" className="font-medium text-brand-700 hover:underline" onClick={() => navigate("/support/items/archived")}>Archived tickets</button>.
          </p>
        )}
      </div>
    </AppShell>
  );
}
