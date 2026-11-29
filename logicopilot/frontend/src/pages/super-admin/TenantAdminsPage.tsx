import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { ActionMenu } from "../../components/ActionMenu";
import { RoleBadge } from "../../components/ui/Badge";
import {
  BuildingIcon, CheckCircleIcon, LockIcon, PencilIcon, PlusIcon, SearchIcon, SortIcon, TrashIcon, UsersIcon,
} from "../../components/ui/icons";
import { CreateTenantAdminModal } from "./CreateTenantAdminModal";
import * as tenantsApi from "../../api/tenants";
import * as usersApi from "../../api/users";
import type { Tenant } from "../../types/tenant";
import type { User } from "../../types/auth";
import { formatDayMonYear } from "../../utils/dateTime";

const ALL = "__all__";
type SortKey = "name" | "tenant" | "status" | "created";

function XCircleIcon({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" className={className} aria-hidden>
      <circle cx="12" cy="12" r="9" /><path d="m9 9 6 6M15 9l-6 6" />
    </svg>
  );
}
function PauseIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" className={className} aria-hidden>
      <circle cx="12" cy="12" r="9" /><path d="M10 9v6M14 9v6" />
    </svg>
  );
}
function ResetIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <path d="M4 12a8 8 0 1 0 2.4-5.7M4 4v4h4" />
    </svg>
  );
}

/** Customers > Tenant Admins: the CUSTOMER's administrators - one per company, managing that
 *  company's users and settings. Axiora's own staff (Finance, Production Support) are on
 *  Platform Settings > Platform Users. Same data and actions as before (2026-11-29 redesign). */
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
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "tenant", dir: 1 });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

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
    if (u.is_active && !window.confirm(`Disable ${u.full_name}? They can no longer sign in. Nothing is deleted.`)) return;
    try {
      await usersApi.setUserActive(u.id, !u.is_active);
      refresh();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not update that account.");
    }
  }
  async function remove(u: User) {
    if (!window.confirm(`Delete ${u.full_name} (${u.email})? This removes their login for good. Disable instead if they may come back.`)) return;
    try {
      await usersApi.deleteUser(u.id);
      refresh();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not delete that account.");
    }
  }
  const openEdit = (u: User) => { setEditUser(u); setModalOpen(true); };

  const tenantName = useMemo(() => new Map(tenants.map((t) => [t.id, t.name])), [tenants]);
  const allAdmins = useMemo(() => users.filter((u) => u.role === "tenant_admin"), [users]);
  const kpi = {
    total: allAdmins.length,
    active: allAdmins.filter((u) => u.is_active).length,
    disabled: allAdmins.filter((u) => !u.is_active).length,
    tenants: tenants.length,
  };

  const admins = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const rows = allAdmins
      .filter((u) => tenantF === ALL || u.tenant_id === tenantF)
      .filter((u) => statusF === ALL || (statusF === "active") === u.is_active)
      .filter((u) => !needle || `${u.full_name} ${u.email}`.toLowerCase().includes(needle));
    const val = (u: User): string =>
      sort.key === "name" ? u.full_name.toLowerCase()
        : sort.key === "tenant" ? (tenantName.get(u.tenant_id ?? "") ?? "").toLowerCase()
        : sort.key === "status" ? (u.is_active ? "a" : "d")
        : (u.created_at ?? "");
    return [...rows].sort((a, b) => val(a).localeCompare(val(b)) * sort.dir || a.full_name.localeCompare(b.full_name));
  }, [allAdmins, q, tenantF, statusF, sort, tenantName]);
  useEffect(() => { setPage(1); }, [q, tenantF, statusF, pageSize]);
  const lastPage = Math.max(1, Math.ceil(admins.length / pageSize));
  const current = Math.min(page, lastPage);
  const pageRows = admins.slice((current - 1) * pageSize, current * pageSize);
  const filtersOn = q.trim() !== "" || tenantF !== ALL || statusF !== ALL;

  const select = "h-11 rounded-xl border border-slate-200 bg-white pl-3 pr-8 text-sm text-slate-700 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200";
  const sortHead = (key: SortKey, label: string) => (
    <button type="button" onClick={() => setSort((x) => (x.key === key ? { key, dir: x.dir === 1 ? -1 : 1 } : { key, dir: 1 }))}
      className="inline-flex items-center gap-1.5 hover:text-slate-900 dark:hover:text-slate-100">
      {label}<SortIcon className={`h-3.5 w-3.5 ${sort.key === key ? "text-indigo-600 dark:text-indigo-400" : "text-slate-300 dark:text-slate-600"}`} />
    </button>
  );
  const cards = [
    { label: "Total Admins", value: kpi.total, Icon: UsersIcon, box: "from-violet-50/70 border-violet-100 dark:border-slate-800", icon: "bg-violet-100/70 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300" },
    { label: "Active Admins", value: kpi.active, Icon: CheckCircleIcon, box: "from-emerald-50/70 border-emerald-100 dark:border-slate-800", icon: "bg-emerald-100/70 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300" },
    { label: "Disabled Admins", value: kpi.disabled, Icon: XCircleIcon, box: "from-rose-50/70 border-rose-100 dark:border-slate-800", icon: "bg-rose-100/70 text-rose-600 dark:bg-rose-500/15 dark:text-rose-300" },
    { label: "Tenants", value: kpi.tenants, Icon: BuildingIcon, box: "from-sky-50/70 border-sky-100 dark:border-slate-800", icon: "bg-sky-100/70 text-sky-600 dark:bg-sky-500/15 dark:text-sky-300" },
  ];

  return (
    <AppShell title="Tenant Admins" subtitle="Each customer's own administrators - they manage that company's users and settings."
      icon={<UsersIcon className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-6">
        {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">{error}</div>}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {cards.map((c) => (
            <div key={c.label} className={`flex items-center gap-4 rounded-2xl border bg-gradient-to-br ${c.box} to-white p-5 shadow-sm dark:from-slate-900 dark:to-slate-900`}>
              <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${c.icon}`}><c.Icon className="h-6 w-6" /></span>
              <span>
                <span className="block text-sm font-medium text-slate-600 dark:text-slate-300">{c.label}</span>
                <span className="block text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{isLoading ? "–" : c.value}</span>
              </span>
            </div>
          ))}
        </div>

        <section className="rounded-2xl border border-slate-200/80 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center gap-3 p-5">
            <div className="relative min-w-[14rem] flex-1">
              <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or email…" aria-label="Search"
                className="h-11 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-indigo-500/20" />
            </div>
            <select className={select} value={tenantF} onChange={(e) => setTenantF(e.target.value)} aria-label="Tenant">
              <option value={ALL}>Tenant: All</option>{tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
            <select className={select} value={statusF} onChange={(e) => setStatusF(e.target.value)} aria-label="Status">
              <option value={ALL}>Status: All</option><option value="active">Active</option><option value="disabled">Disabled</option>
            </select>
            <button type="button" onClick={() => { setQ(""); setTenantF(ALL); setStatusF(ALL); }} disabled={!filtersOn}
              className="inline-flex items-center gap-1.5 px-2 text-sm font-medium text-indigo-600 hover:underline disabled:text-slate-400 disabled:no-underline dark:text-indigo-400">
              <ResetIcon /> Clear
            </button>
            <button type="button" disabled={tenants.length === 0} title={tenants.length === 0 ? "Create a tenant first" : undefined}
              onClick={() => { setEditUser(null); setModalOpen(true); }}
              className="ml-auto inline-flex h-11 items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 text-sm font-semibold text-white shadow-md shadow-indigo-500/20 transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-50">
              <PlusIcon className="h-4 w-4" /> New Tenant Admin
            </button>
          </div>

          {isLoading ? <p className="px-5 py-10 text-center text-sm text-slate-400">Loading…</p> : admins.length === 0 ? (
            <p className="px-5 py-12 text-center text-sm text-slate-500">
              {allAdmins.length ? "No tenant admin matches these filters." : "No tenant admins yet - press New Tenant Admin."}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[960px] text-sm">
                <thead>
                  <tr className="border-y border-slate-100 bg-slate-50/80 text-left text-[13px] font-semibold text-slate-700 dark:border-slate-800 dark:bg-slate-800/40 dark:text-slate-200">
                    <th className="py-3.5 pl-5 pr-4">{sortHead("name", "Name")}</th>
                    <th className="px-4 py-3.5">Email</th>
                    <th className="px-4 py-3.5">{sortHead("tenant", "Tenant")}</th>
                    <th className="px-4 py-3.5">Role</th>
                    <th className="px-4 py-3.5">{sortHead("status", "Status")}</th>
                    <th className="px-4 py-3.5">{sortHead("created", "Created At")}</th>
                    <th className="px-5 py-3.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((u) => (
                    <tr key={u.id} className="border-b border-slate-100 transition-colors hover:bg-indigo-50/40 dark:border-slate-800 dark:hover:bg-indigo-500/5">
                      <td className="py-3.5 pl-5 pr-4">
                        <div className="flex items-center gap-3">
                          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-sm font-semibold text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300">
                            {(u.full_name.trim()[0] ?? "?").toUpperCase()}
                          </span>
                          <span className="font-semibold text-slate-900 dark:text-slate-100">{u.full_name}</span>
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-slate-700 dark:text-slate-300">{u.email}</td>
                      <td className="px-4 py-3.5">
                        <span className="inline-flex items-center gap-2 text-slate-700 dark:text-slate-300">
                          <BuildingIcon className="h-4 w-4 text-indigo-500" />{tenantName.get(u.tenant_id ?? "") ?? "—"}
                        </span>
                      </td>
                      <td className="px-4 py-3.5"><RoleBadge role={u.role} /></td>
                      <td className="px-4 py-3.5">
                        <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${u.is_active
                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
                          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>
                          <span className={`h-1.5 w-1.5 rounded-full ${u.is_active ? "bg-emerald-500" : "bg-slate-400"}`} />{u.is_active ? "Active" : "Disabled"}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 text-slate-700 dark:text-slate-300">{u.created_at ? formatDayMonYear(u.created_at) : "—"}</td>
                      <td className="px-5 py-3.5 text-right">
                        <ActionMenu label={`Actions for ${u.full_name}`} items={[
                          { label: "Edit", icon: <PencilIcon className="h-4 w-4" />, onClick: () => openEdit(u) },
                          { label: "Reset Password", icon: <LockIcon className="h-4 w-4" />, onClick: () => openEdit(u) },
                          u.is_active
                            ? { label: "Disable", icon: <PauseIcon />, onClick: () => toggle(u), divider: true }
                            : { label: "Enable", icon: <CheckCircleIcon className="h-4 w-4 text-emerald-600" />, onClick: () => toggle(u), divider: true },
                          { label: "Delete", icon: <TrashIcon className="h-4 w-4" />, onClick: () => remove(u), danger: true },
                        ]} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {!isLoading && admins.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
              <p className="text-slate-500">
                Showing {(current - 1) * pageSize + 1} – {Math.min(current * pageSize, admins.length)} of {admins.length} admin{admins.length === 1 ? "" : "s"}
              </p>
              <div className="flex items-center gap-2">
                <select value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))} aria-label="Rows per page"
                  className="h-10 rounded-xl border border-slate-200 bg-white pl-3 pr-8 text-sm shadow-sm dark:border-slate-700 dark:bg-slate-900">
                  {[10, 25, 50].map((n) => <option key={n} value={n}>{n} per page</option>)}
                </select>
                <button type="button" disabled={current <= 1} onClick={() => setPage(current - 1)} aria-label="Previous page"
                  className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">‹</button>
                {Array.from({ length: lastPage }, (_, i) => i + 1).slice(Math.max(0, current - 3), Math.max(0, current - 3) + 5).map((n) => (
                  <button key={n} type="button" onClick={() => setPage(n)} aria-current={n === current ? "page" : undefined}
                    className={`flex h-10 min-w-10 items-center justify-center rounded-xl px-3 font-semibold ${n === current ? "bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-sm" : "border border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"}`}>{n}</button>
                ))}
                <button type="button" disabled={current >= lastPage} onClick={() => setPage(current + 1)} aria-label="Next page"
                  className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">›</button>
              </div>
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
