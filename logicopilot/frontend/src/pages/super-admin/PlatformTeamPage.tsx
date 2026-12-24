import { useEffect, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { UsersIcon } from "../../components/ui/icons";
import { Alert } from "../../components/ui/Alert";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Tabs } from "../../components/ui/Tabs";
import { Plus, Search } from "lucide-react";
import { CreateFinanceUserModal } from "./CreateFinanceUserModal";
import { PeopleTable } from "./PeopleTable";
import * as usersApi from "../../api/users";
import type { User } from "../../types/auth";

/** Platform Settings > Platform Users: Axiora's OWN staff, working across every customer -
 *  Finance (usage, billing, invoices) and Production Support (every job, read-only, plus Retry).
 *  Customer administrators are on Customers > Tenant Admins. Split 2026-11-29. */
export function PlatformTeamPage() {
  const [users, setUsers] = useState<User[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [role, setRole] = useState("all");
  const [search, setSearch] = useState("");
  const [financeOpen, setFinanceOpen] = useState(false);
  const [editFinance, setEditFinance] = useState<User | null>(null);
  const [supportOpen, setSupportOpen] = useState(false);
  const [salesOpen, setSalesOpen] = useState(false);
  const [editSales, setEditSales] = useState<User | null>(null);
  const [editSupport, setEditSupport] = useState<User | null>(null);

  async function refresh() {
    setError(null);
    try {
      setUsers(await usersApi.listUsers());
    } catch {
      setError("Failed to load data. Try refreshing the page.");
    } finally {
      setIsLoading(false);
    }
  }
  useEffect(() => { refresh(); }, []);

  async function toggle(u: User) {
    try {
      await usersApi.setUserActive(u.id, !u.is_active);
      refresh();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not update that account.");
    }
  }

  const kinds: { key: string; label: string; text: string; create?: () => void; createLabel?: string }[] = [
    { key: "saas_finance", label: "Finance", text: "Read-only access to every customer's usage, billing and invoices.",
      createLabel: "New Finance User", create: () => { setEditFinance(null); setFinanceOpen(true); } },
    { key: "support", label: "Production Support", text: "Every customer's jobs, read-only, plus Retry on a failed job, and Tickets. Developers are added here too - one login per person, with their company email.",
      createLabel: "New Support User", create: () => { setEditSupport(null); setSupportOpen(true); } },
    { key: "sales", label: "Sales", text: "Axiora's own sales team: the sales portal only (leads, calls, meetings) - no customer data.",
      createLabel: "New Sales User", create: () => { setEditSales(null); setSalesOpen(true); } },
    { key: "super_admin", label: "Super Admins", text: "Full access to every customer and every setting. Listed for reference." },
  ];
  const staff = users.filter((u) => kinds.some((k) => k.key === u.role))
    .sort((a, b) => kinds.findIndex((k) => k.key === a.role) - kinds.findIndex((k) => k.key === b.role) || a.full_name.localeCompare(b.full_name));
  const kind = kinds.find((k) => k.key === role);
  const words = search.trim().toLowerCase();
  const rows = staff.filter((u) => (!kind || u.role === kind.key) && (!words || `${u.full_name} ${u.email}`.toLowerCase().includes(words)));

  function edit(u: User) {
    if (u.role === "saas_finance") { setEditFinance(u); setFinanceOpen(true); }
    else if (u.role === "support") { setEditSupport(u); setSupportOpen(true); }
    else if (u.role === "sales") { setEditSales(u); setSalesOpen(true); }
  }

  return (
    <AppShell title="Platform Users" subtitle="Axiora's own staff who work across every customer."
      icon={<UsersIcon className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-6">
        {error && <Alert>{error}</Alert>}

        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4">
            <Tabs value={role} onChange={setRole} items={[{ key: "all", label: "All", count: staff.length },
              ...kinds.map((k) => ({ key: k.key, label: k.label, count: staff.filter((u) => u.role === k.key).length }))]} />
            <div className="flex flex-wrap gap-2">
              {(kind ? [kind] : kinds).filter((k) => k.create).map((k) => (
                <Button key={k.key} size="sm" variant={kind ? "primary" : "secondary"} onClick={k.create}><Plus className="h-4 w-4" /> {k.createLabel}</Button>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap items-end justify-between gap-3 px-5 py-4">
            <p className="max-w-2xl text-sm text-slate-500">{kind?.text ?? "Finance, Production Support, Sales and Super Admin logins. Choose a role to see what it can do."}</p>
            <div className="w-72">
              <Input label="Search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name or email"
                trailingAdornment={<Search className="h-4 w-4 text-slate-400" />} />
            </div>
          </div>
          <div className="pb-3">
            {isLoading ? <p className="px-5 py-8 text-center text-sm text-slate-400">Loading…</p>
              : <PeopleTable rows={rows} onEdit={edit} onToggle={toggle} locked={(u) => u.role === "super_admin"}
                  empty={words ? "Nobody matches this search." : "No users yet."} />}
          </div>
        </Card>
      </div>

      <CreateFinanceUserModal open={financeOpen} editUser={editFinance}
        onClose={() => { setFinanceOpen(false); setEditFinance(null); }}
        onCreated={() => { setFinanceOpen(false); setEditFinance(null); refresh(); }} />
      <CreateFinanceUserModal role="sales" open={salesOpen} editUser={editSales}
        onClose={() => { setSalesOpen(false); setEditSales(null); }}
        onCreated={() => { setSalesOpen(false); setEditSales(null); refresh(); }} />
      <CreateFinanceUserModal role="support" open={supportOpen} editUser={editSupport}
        onClose={() => { setSupportOpen(false); setEditSupport(null); }}
        onCreated={() => { setSupportOpen(false); setEditSupport(null); refresh(); }} />
    </AppShell>
  );
}
