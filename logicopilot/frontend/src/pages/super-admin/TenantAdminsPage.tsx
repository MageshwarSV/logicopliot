import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { PlusIcon, SearchIcon, UsersIcon } from "../../components/ui/icons";
import { CreateTenantAdminModal } from "./CreateTenantAdminModal";
import { PeopleTable, newBtnCls, sectionCls } from "./PeopleTable";
import * as tenantsApi from "../../api/tenants";
import * as usersApi from "../../api/users";
import type { Tenant } from "../../types/tenant";
import type { User } from "../../types/auth";

const ALL = "__all__";

/** Customers > Tenant Admins: the CUSTOMER's administrators - one per company, managing that
 *  company's users and settings. Axiora's own staff (Finance, Production Support) are on
 *  Platform Settings > Platform Users. Split from the old "Users & Tenant Admins" page (2026-11-29). */
export function TenantAdminsPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editUser, setEditUser] = useState<User | null>(null);
  const [q, setQ] = useState("");
  const [tenantF, setTenantF] = useState(ALL);
  const [statusF, setStatusF] = useState(ALL);

  async function refresh() {
    setError(null);
    try {
      const [tenantList, userList] = await Promise.all([tenantsApi.listTenants(), usersApi.listUsers()]);
      setTenants(tenantList);
      setUsers(userList);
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

  const tenantName = useMemo(() => new Map(tenants.map((t) => [t.id, t.name])), [tenants]);
  const admins = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return users
      .filter((u) => u.role === "tenant_admin")
      .filter((u) => tenantF === ALL || u.tenant_id === tenantF)
      .filter((u) => statusF === ALL || (statusF === "active") === u.is_active)
      .filter((u) => !needle || `${u.full_name} ${u.email}`.toLowerCase().includes(needle))
      .sort((a, b) => (tenantName.get(a.tenant_id ?? "") ?? "").localeCompare(tenantName.get(b.tenant_id ?? "") ?? "") || a.full_name.localeCompare(b.full_name));
  }, [users, q, tenantF, statusF, tenantName]);
  const select = "h-10 rounded-xl border border-slate-200 bg-white pl-3 pr-8 text-sm text-slate-700 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200";

  return (
    <AppShell title="Tenant Admins" subtitle="Each customer's own administrators - they manage that company's users and settings."
      icon={<UsersIcon className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-6">
        {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">{error}</div>}
        <section className={sectionCls}>
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-5">
            <div>
              <h2 className="text-xl font-bold text-slate-900 dark:text-slate-50">Tenant Admins</h2>
              <p className="text-xs text-slate-500">Axiora&apos;s own Finance and Support staff are under Platform Settings → Platform Users.</p>
            </div>
            <button type="button" className={newBtnCls} disabled={tenants.length === 0}
              title={tenants.length === 0 ? "Create a tenant first" : undefined}
              onClick={() => { setEditUser(null); setModalOpen(true); }}>
              <PlusIcon className="h-4 w-4" /> New Tenant Admin
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-4 dark:border-slate-800">
            <div className="relative min-w-[14rem] flex-1">
              <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or email…" aria-label="Search"
                className="h-10 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm shadow-sm dark:border-slate-700 dark:bg-slate-900" />
            </div>
            <select className={select} value={tenantF} onChange={(e) => setTenantF(e.target.value)} aria-label="Tenant">
              <option value={ALL}>Tenant: All</option>{tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
            <select className={select} value={statusF} onChange={(e) => setStatusF(e.target.value)} aria-label="Status">
              <option value={ALL}>Status: All</option><option value="active">Active</option><option value="disabled">Disabled</option>
            </select>
          </div>
          {isLoading ? <p className="px-5 py-8 text-center text-sm text-slate-400">Loading…</p> : (
            <div className="pb-3">
              <PeopleTable rows={admins} tenantName={(u) => tenantName.get(u.tenant_id ?? "") ?? "—"}
                onEdit={(u) => { setEditUser(u); setModalOpen(true); }} onToggle={toggle}
                empty={users.some((u) => u.role === "tenant_admin") ? "No tenant admin matches these filters." : "No tenant admins yet - press New Tenant Admin."} />
            </div>
          )}
        </section>
      </div>
      <CreateTenantAdminModal open={modalOpen} tenants={tenants} editUser={editUser}
        onClose={() => { setModalOpen(false); setEditUser(null); }}
        onCreated={() => { setModalOpen(false); setEditUser(null); refresh(); }} />
    </AppShell>
  );
}
