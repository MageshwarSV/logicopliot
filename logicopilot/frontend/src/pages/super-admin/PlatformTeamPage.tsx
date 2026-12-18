import { useEffect, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { PlusIcon, UsersIcon } from "../../components/ui/icons";
import { CreateFinanceUserModal } from "./CreateFinanceUserModal";
import { PeopleTable, newBtnCls, sectionCls } from "./PeopleTable";
import * as usersApi from "../../api/users";
import type { User } from "../../types/auth";

/** Platform Settings > Platform Users: Axiora's OWN staff, working across every customer -
 *  Finance (usage, billing, invoices) and Production Support (every job, read-only, plus Retry).
 *  Customer administrators are on Customers > Tenant Admins. Split 2026-11-29. */
export function PlatformTeamPage() {
  const [users, setUsers] = useState<User[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [financeOpen, setFinanceOpen] = useState(false);
  const [editFinance, setEditFinance] = useState<User | null>(null);
  const [supportOpen, setSupportOpen] = useState(false);
  const [salesOpen, setSalesOpen] = useState(false);
  const [editSales, setEditSales] = useState<User | null>(null);
  const [editSupport, setEditSupport] = useState<User | null>(null);
  const [devOpen, setDevOpen] = useState(false);
  const [editDev, setEditDev] = useState<User | null>(null);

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

  const finance = users.filter((u) => u.role === "saas_finance");
  const support = users.filter((u) => u.role === "support");
  const sales = users.filter((u) => u.role === "sales");
  const developers = users.filter((u) => u.role === "developer");
  const superAdmins = users.filter((u) => u.role === "super_admin");

  const section = (title: string, text: string, button: React.ReactNode, body: React.ReactNode) => (
    <section className={sectionCls}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4 dark:border-slate-800">
        <div>
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">{title}</h2>
          <p className="mt-0.5 text-xs text-slate-500">{text}</p>
        </div>
        {button}
      </div>
      <div className="pb-3">{isLoading ? <p className="px-5 py-8 text-center text-sm text-slate-400">Loading…</p> : body}</div>
    </section>
  );

  return (
    <AppShell title="Platform Users" subtitle="Axiora's own staff who work across every customer."
      icon={<UsersIcon className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-6">
        {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">{error}</div>}

        {section("Finance Users", "Cross-tenant, read-only access to usage, billing and invoices for the finance team.",
          <button type="button" className={newBtnCls} onClick={() => { setEditFinance(null); setFinanceOpen(true); }}><PlusIcon className="h-4 w-4" /> New Finance User</button>,
          <PeopleTable rows={finance} onEdit={(u) => { setEditFinance(u); setFinanceOpen(true); }} onToggle={toggle} empty="No Finance users yet." />)}

        {section("Production Support Users", "Every customer's jobs, read-only, plus Retry on a failed job. They land on the Production Support screen.",
          <button type="button" className={newBtnCls} onClick={() => { setEditSupport(null); setSupportOpen(true); }}><PlusIcon className="h-4 w-4" /> New Support User</button>,
          <PeopleTable rows={support} onEdit={(u) => { setEditSupport(u); setSupportOpen(true); }} onToggle={toggle} empty="No Production Support users yet." />)}

        {section("Sales Users", "Axiora's own sales team: the sales portal (leads, calls, meetings) only - no customer data. They land on /sales.",
          <button type="button" className={newBtnCls} onClick={() => { setEditSales(null); setSalesOpen(true); }}><PlusIcon className="h-4 w-4" /> New Sales User</button>,
          <PeopleTable rows={sales} onEdit={(u) => { setEditSales(u); setSalesOpen(true); }} onToggle={toggle} empty="No Sales users yet." />)}

        {section("Developers", "Axiora's own developers: the Requirements & Defects list only - no customer data. One login per person, with their company email.",
          <button type="button" className={newBtnCls} onClick={() => { setEditDev(null); setDevOpen(true); }}><PlusIcon className="h-4 w-4" /> New Developer</button>,
          <PeopleTable rows={developers} onEdit={(u) => { setEditDev(u); setDevOpen(true); }} onToggle={toggle} empty="No developers yet." />)}

        {superAdmins.length > 0 && section("Super Admins", "Full access to every customer and every setting. Listed for reference.", null,
          <PeopleTable rows={superAdmins} readOnly empty="" />)}
      </div>

      <CreateFinanceUserModal open={financeOpen} editUser={editFinance}
        onClose={() => { setFinanceOpen(false); setEditFinance(null); }}
        onCreated={() => { setFinanceOpen(false); setEditFinance(null); refresh(); }} />
      <CreateFinanceUserModal role="sales" open={salesOpen} editUser={editSales}
        onClose={() => { setSalesOpen(false); setEditSales(null); }}
        onCreated={() => { setSalesOpen(false); setEditSales(null); refresh(); }} />
      <CreateFinanceUserModal role="developer" open={devOpen} editUser={editDev}
        onClose={() => { setDevOpen(false); setEditDev(null); }}
        onCreated={() => { setDevOpen(false); setEditDev(null); refresh(); }} />
      <CreateFinanceUserModal role="support" open={supportOpen} editUser={editSupport}
        onClose={() => { setSupportOpen(false); setEditSupport(null); }}
        onCreated={() => { setSupportOpen(false); setEditSupport(null); refresh(); }} />
    </AppShell>
  );
}
