/** Production Support - Tickets: the list. Opens on My tickets (assigned to me or raised by me),
 *  All tickets next to it; then Open / In Progress / Fixed / All, filters, search; + New opens the
 *  chat (type or speak) to raise one. */
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ClipboardList, Plus } from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { Alert } from "../../../components/ui/Alert";
import { Button } from "../../../components/ui/Button";
import { Card } from "../../../components/ui/Card";
import { DataTable, type Column } from "../../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../../components/ui/FilterBar";
import { Tabs } from "../../../components/ui/Tabs";
import * as api from "../../../api/supportItems";
import type { ItemList, ItemOptions, SupportItem } from "../../../api/supportItems";
import { FromCustomerPill, KindPill, PriorityPill, StatusPill, errorText, when } from "./itemsUi";

type Scope = "mine" | "all";
type StatusTab = "open" | "in_progress" | "fixed" | "all";

export function SupportItemsPage() {
  const navigate = useNavigate();
  const [scope, setScope] = useState<Scope>("mine");
  const [tab, setTab] = useState<StatusTab>("open");
  const [kind, setKind] = useState("");
  const [priority, setPriority] = useState("");
  const [assigned, setAssigned] = useState("");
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
        status: tab === "all" ? undefined : tab,
        assigned: scope === "mine" ? "mine" : assigned || undefined,
        kind: kind || undefined, priority: priority || undefined,
        tenant_id: customer || undefined, q: search || undefined,
      }));
    } catch (err) {
      setError(errorText(err, "Could not load the list."));
    }
  }, [scope, tab, kind, priority, assigned, customer, search]);
  useEffect(() => { load(); }, [load]);

  const rows = data?.items ?? [];
  const counts = data?.counts;
  const total = counts ? counts.open + counts.in_progress + counts.fixed : undefined;

  const columns: Column<SupportItem>[] = [
    { header: "ID", render: (i) => <span className="font-semibold text-brand-700">{i.key}</span>, className: "w-24" },
    { header: "Type", render: (i) => <KindPill kind={i.kind} /> },
    {
      header: "Title",
      render: (i) => (
        <div className="min-w-[16rem]">
          <p className="font-medium text-ink">
            {i.title}{i.from_customer && <span className="ml-2 align-middle"><FromCustomerPill /></span>}
          </p>
          <p className="text-xs text-slate-500">
            {[i.customer, i.job_ref, i.module].filter(Boolean).join(" · ") || i.product}
          </p>
        </div>
      ),
    },
    { header: "Priority", render: (i) => <PriorityPill priority={i.priority} /> },
    { header: "Status", render: (i) => <StatusPill status={i.status} /> },
    { header: "Assigned to", render: (i) => i.assigned_to || <span className="text-slate-400">Nobody</span> },
    { header: "Raised by", render: (i) => <span className="text-slate-600">{i.raised_by}</span> },
    { header: "Updated", render: (i) => <span className="whitespace-nowrap text-slate-500">{when(i.updated_at)}</span> },
  ];

  return (
    <AppShell title="Tickets" subtitle="Raise one by typing or speaking - the AI writes it up. Open, In Progress, Fixed."
      icon={<ClipboardList className="h-6 w-6" />}
      actions={<Button onClick={() => navigate("/support/items/new")}><Plus className="h-4 w-4" /> New</Button>}>
      <div className="mx-auto max-w-[1400px] space-y-4">
        {error && <Alert>{error}</Alert>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs value={scope} onChange={(k) => setScope(k as Scope)} items={[
            { key: "mine", label: "My tickets", count: data?.mine_open },
            { key: "all", label: "All tickets" },
          ]} />
          <Tabs value={tab} onChange={(k) => setTab(k as StatusTab)} items={[
            { key: "open", label: "Open", count: counts?.open },
            { key: "in_progress", label: "In Progress", count: counts?.in_progress },
            { key: "fixed", label: "Fixed", count: counts?.fixed },
            { key: "all", label: "All", count: total },
          ]} />
        </div>
        <FilterBar onReset={() => { setKind(""); setPriority(""); setAssigned(""); setCustomer(""); setQ(""); setSearch(""); }}>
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
              {(opts?.priorities ?? []).map((p) => <option key={p} value={p}>{api.PRIORITY_LABEL[p]}</option>)}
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
            emptyMessage={data ? "Nothing here. Press New to raise a requirement or a defect." : "Loading…"} />
        </Card>
      </div>
    </AppShell>
  );
}
