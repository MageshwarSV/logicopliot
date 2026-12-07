import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import {
  BuildingIcon, CheckCircleIcon, DownloadIcon, MapPinIcon, PencilIcon, PlusIcon, PrinterIcon, SearchIcon,
  SortIcon, UserIcon, UsersIcon,
} from "../../components/ui/icons";
import { CreateTenantModal } from "./CreateTenantModal";
import { TenantUsersModal } from "./TenantUsersModal";
import { EditTenantModal } from "./EditTenantModal";
import { AutoErpSettingsPanel } from "../../components/AutoErpSettingsPanel";
import { PrintingSettingsPanel } from "../../components/PrintingSettingsPanel";
import { WhatsAppReportsPanel } from "../../components/WhatsAppReportsPanel";
import { ErpExtensionPanel } from "../../components/ErpExtensionPanel";
import { TrackingSettingsPanel } from "../../modules/tracking/TrackingSettingsPanel";
import { Container, MessageCircle, Puzzle } from "lucide-react";
import * as tenantsApi from "../../api/tenants";
import * as usersApi from "../../api/users";
import type { Tenant } from "../../types/tenant";
import { formatDayMonYear } from "../../utils/dateTime";
import type { User } from "../../types/auth";

/** The full, ready-to-paste IRN Pending link for a tenant that already has its key. */
function irnPendingLink(tenant: Tenant): string {
  return `${window.location.origin}/irn-pending?key=${encodeURIComponent(tenant.irn_pending_access_key ?? "")}`;
}

const ALL = "__all__";
type SortKey = "index" | "name" | "location";

function LinkIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1" /><path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" />
    </svg>
  );
}
function BoltIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden><path d="M13 2 4 14h7l-1 8 9-12h-7z" /></svg>
  );
}
function PauseIcon({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} className={className} aria-hidden>
      <circle cx="12" cy="12" r="9" /><path d="M10 9v6M14 9v6" strokeLinecap="round" />
    </svg>
  );
}
function GridIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} className={className} aria-hidden>
      <rect x="4" y="4" width="7" height="7" rx="1.5" /><rect x="13" y="4" width="7" height="7" rx="1.5" />
      <rect x="4" y="13" width="7" height="7" rx="1.5" /><rect x="13" y="13" width="7" height="7" rx="1.5" />
    </svg>
  );
}
function ListIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" className={className} aria-hidden>
      <path d="M9 6h11M9 12h11M9 18h11" /><circle cx="4.5" cy="6" r="1" /><circle cx="4.5" cy="12" r="1" /><circle cx="4.5" cy="18" r="1" />
    </svg>
  );
}
function DotsIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className="h-4 w-4" aria-hidden>
      <circle cx="12" cy="5" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="12" cy="19" r="1.7" />
    </svg>
  );
}

function StatusPill({ active }: { active: boolean }) {
  return active ? (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300">
      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />Active
    </span>
  ) : (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
      <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />Disabled
    </span>
  );
}

const featureCls = "inline-flex items-center gap-1.5 rounded-full border border-brand-100 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-brand-500/50 dark:hover:bg-brand-500/10";
const selectCls = "h-10 rounded-xl border border-slate-200 bg-white pl-3 pr-8 text-sm text-slate-700 shadow-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:focus:ring-brand-500/20";

/** One row's "⋮" menu - opened in a portal at the button's position, so the table's scroll box
 *  never clips it. */
function RowMenu({ tenant, busy, onEdit, onUsers, onIrn, onAutoErp, onPrinting, onWhatsApp, onExtension, onTracking, onToggle, onDelete }: {
  tenant: Tenant; busy: boolean; onEdit: () => void; onUsers: () => void; onIrn: () => void; onAutoErp: () => void;
  onPrinting: () => void; onWhatsApp: () => void; onExtension: () => void; onTracking: () => void; onToggle: () => void; onDelete: () => void;
}) {
  const [pos, setPos] = useState<{ top: number; right: number; up: boolean } | null>(null);
  const btn = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (!pos) return;
    const close = () => setPos(null);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => { window.removeEventListener("scroll", close, true); window.removeEventListener("resize", close); };
  }, [pos]);
  const open = () => {
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const up = window.innerHeight - r.bottom < 300;
    setPos({ top: up ? r.top - 6 : r.bottom + 6, right: window.innerWidth - r.right, up });
  };
  const item = "flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-sm text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800";
  const act = (fn: () => void) => () => { setPos(null); fn(); };
  return (
    <>
      <button ref={btn} type="button" onClick={() => (pos ? setPos(null) : open())} aria-label={`Actions for ${tenant.name}`}
        aria-haspopup="menu" aria-expanded={!!pos}
        className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 shadow-sm transition hover:bg-slate-50 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800">
        <DotsIcon />
      </button>
      {pos && createPortal(
        <>
          <div className="fixed inset-0 z-40" onClick={() => setPos(null)} />
          <div role="menu" style={{ top: pos.top, right: pos.right, transform: pos.up ? "translateY(-100%)" : undefined }}
            className="fixed z-50 w-60 overflow-hidden rounded-xl border border-slate-200 bg-white py-1 shadow-xl shadow-slate-900/10 dark:border-slate-700 dark:bg-slate-900">
            <button role="menuitem" className={item} onClick={act(onEdit)}><PencilIcon className="h-4 w-4 text-slate-400" /> Edit tenant</button>
            <button role="menuitem" className={item} onClick={act(onUsers)}><UsersIcon className="h-4 w-4 text-slate-400" /> Manage users</button>
            <button role="menuitem" className={item} disabled={busy} onClick={act(onIrn)}>
              <LinkIcon className="h-4 w-4 text-slate-400" /> {tenant.irn_pending_access_key ? "IRN link" : "Generate IRN link"}
            </button>
            <button role="menuitem" className={item} onClick={act(onAutoErp)}><BoltIcon className="h-4 w-4 text-slate-400" /> Auto ERP settings</button>
            <button role="menuitem" className={item} onClick={act(onPrinting)}><PrinterIcon className="h-4 w-4 text-slate-400" /> Printing settings</button>
            <button role="menuitem" className={item} onClick={act(onWhatsApp)}><MessageCircle className="h-4 w-4 text-slate-400" /> WhatsApp reports</button>
            <button role="menuitem" className={item} onClick={act(onExtension)}><Puzzle className="h-4 w-4 text-slate-400" /> ERP extension</button>
            <button role="menuitem" className={item} onClick={act(onTracking)}><Container className="h-4 w-4 text-slate-400" /> Container tracking</button>
            <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
            <button role="menuitem" className={`${item} ${tenant.is_active ? "text-amber-700 dark:text-amber-300" : "text-emerald-700 dark:text-emerald-300"}`} onClick={act(onToggle)}>
              {tenant.is_active ? <PauseIcon className="h-4 w-4" /> : <CheckCircleIcon className="h-4 w-4" />} {tenant.is_active ? "Disable tenant" : "Enable tenant"}
            </button>
            <button role="menuitem" className={`${item} text-rose-600 dark:text-rose-400`} onClick={act(onDelete)}>
              <span className="w-4 text-center">✕</span> Delete tenant
            </button>
          </div>
        </>,
        document.body,
      )}
    </>
  );
}

/** Super Admin > Tenants: KPI cards, a toolbar (search, status / region / currency filters,
 *  list or grid, export), the tenants table with feature badges and a per-row action menu.
 *  Same data and actions as before (2026-11-29 redesign) - only the presentation changed. */
export function TenantsPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tenantModalOpen, setTenantModalOpen] = useState(false);
  const [usersOfTenant, setUsersOfTenant] = useState<Tenant | null>(null);
  const [editTenant, setEditTenant] = useState<Tenant | null>(null);
  const [irnLinkTenant, setIrnLinkTenant] = useState<Tenant | null>(null);
  const [autoErpTenant, setAutoErpTenant] = useState<Tenant | null>(null);
  const [printTenant, setPrintTenant] = useState<Tenant | null>(null);
  const [waTenant, setWaTenant] = useState<Tenant | null>(null);
  const [extTenant, setExtTenant] = useState<Tenant | null>(null);
  const [trkTenant, setTrkTenant] = useState<Tenant | null>(null);
  const [irnLinkBusy, setIrnLinkBusy] = useState(false);
  const [irnLinkCopied, setIrnLinkCopied] = useState(false);

  const [q, setQ] = useState("");
  const [status, setStatus] = useState(ALL);
  const [stateF, setStateF] = useState(ALL);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "index", dir: 1 });
  const [view, setView] = useState<"list" | "grid">(() => {
    try { return window.localStorage.getItem("cargora-tenants-view") === "grid" ? "grid" : "list"; } catch { return "list"; }
  });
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

  useEffect(() => {
    refresh();
  }, []);

  async function handleToggleActive(t: Tenant) {
    const off = t.is_active;
    const ok = window.confirm(off
      ? `Disable "${t.name}"?\n\nNone of its users can sign in (anyone signed in is signed out), its mailboxes are not read, its ERP logins are closed, and no monthly platform fee is charged while disabled (usage it already had is still billed).\n\nNothing is deleted - Enable brings everything back.`
      : `Enable "${t.name}" again?\n\nIts users can sign in, its mailboxes are read again (unless paused) and it is billed from now on.`);
    if (!ok) return;
    try {
      await tenantsApi.setTenantActive(t.id, !t.is_active);
      refresh();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not change that tenant.");
    }
  }

  async function handleDeleteTenant(t: Tenant) {
    const count = userCount[t.id] ?? 0;
    const ok = window.confirm(
      `Delete "${t.name}"?\n\nThis permanently removes the tenant and everything scoped to it: ` +
        `${count} user(s), all templates, ERP scripts, and jobs. This cannot be undone.`,
    );
    if (!ok) return;
    try {
      await tenantsApi.deleteTenant(t.id);
      refresh();
    } catch (err) {
      if (axios.isAxiosError(err)) {
        setError(err.response?.data?.detail ?? "Could not delete that tenant.");
      }
    }
  }

  /** Generates the tenant's key on first press (a no-op on every press after that - it never
   *  rotates), then opens the modal to show/copy the link. */
  async function handleShowIrnLink(t: Tenant) {
    setIrnLinkCopied(false);
    if (t.irn_pending_access_key) {
      setIrnLinkTenant(t);
      return;
    }
    setIrnLinkBusy(true);
    try {
      const updated = await tenantsApi.generateIrnPendingKey(t.id);
      setTenants((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      setIrnLinkTenant(updated);
    } catch (err) {
      if (axios.isAxiosError(err)) {
        setError(err.response?.data?.detail ?? "Could not generate the IRN link.");
      }
    } finally {
      setIrnLinkBusy(false);
    }
  }

  async function handleCopyIrnLink() {
    if (!irnLinkTenant) return;
    try {
      await navigator.clipboard.writeText(irnPendingLink(irnLinkTenant));
      setIrnLinkCopied(true);
    } catch {
      /* clipboard permission denied - the link is still selectable in the field below */
    }
  }

  // ---------------------------------------------------------------- derived data
  const userCount = useMemo(() => {
    const m: Record<string, number> = {};
    for (const u of users) if (u.tenant_id) m[u.tenant_id] = (m[u.tenant_id] ?? 0) + 1;
    return m;
  }, [users]);
  const indexOf = useMemo(() => Object.fromEntries(tenants.map((t, i) => [t.id, i + 1])), [tenants]);
  const states = useMemo(() => [...new Set(tenants.map((t) => t.billing_state_name).filter(Boolean) as string[])].sort(), [tenants]);
  const location = (t: Tenant) => [t.hq_city, t.billing_state_name].filter(Boolean).join(", ");
  const kpi = {
    total: tenants.length,
    active: tenants.filter((t) => t.is_active).length,
    disabled: tenants.filter((t) => !t.is_active).length,
    users: Object.values(userCount).reduce((a, b) => a + b, 0),
  };

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const rows = tenants.filter((t) => {
      if (needle && !t.name.toLowerCase().includes(needle)) return false;
      if (status !== ALL && (status === "active") !== t.is_active) return false;
      if (stateF !== ALL && (t.billing_state_name ?? "") !== stateF) return false;
      return true;
    });
    const val = (t: Tenant): string | number =>
      sort.key === "index" ? indexOf[t.id] : sort.key === "name" ? t.name.toLowerCase() : (location(t).toLowerCase() || "~");
    return [...rows].sort((a, b) => (val(a) < val(b) ? -1 : val(a) > val(b) ? 1 : 0) * sort.dir);
  }, [tenants, q, status, stateF, sort, indexOf]);

  useEffect(() => { setPage(1); }, [q, status, stateF, pageSize, view]);
  const lastPage = Math.max(1, Math.ceil(filtered.length / pageSize));
  const current = Math.min(page, lastPage);
  const pageRows = filtered.slice((current - 1) * pageSize, current * pageSize);
  const filtersOn = q.trim() !== "" || status !== ALL || stateF !== ALL;

  function setViewSaved(v: "list" | "grid") {
    setView(v);
    try { window.localStorage.setItem("cargora-tenants-view", v); } catch { /* private window */ }
  }
  function toggleSort(key: SortKey) {
    setSort((s) => (s.key === key ? { key, dir: s.dir === 1 ? -1 : 1 } : { key, dir: 1 }));
  }
  function exportCsv() {
    const esc = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`;
    const head = ["#", "Tenant Name", "Headquarters City", "State", "Address", "Status", "Users", "IRN Link", "Auto ERP", "Printing"];
    const lines = filtered.map((t) => [indexOf[t.id], t.name, t.hq_city ?? "", t.billing_state_name ?? "", t.billing_address ?? "", t.is_active ? "Active" : "Disabled",
      userCount[t.id] ?? 0, t.irn_pending_access_key ? "Yes" : "No", t.auto_erp_allowed ? "Yes" : "No", t.print_allowed ? "Yes" : "No"].map(esc).join(","));
    const blob = new Blob([[head.map(esc).join(","), ...lines].join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `tenants-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  const features = (t: Tenant) => (
    <div className="flex flex-wrap gap-1.5">
      {t.irn_pending_access_key && (
        <button type="button" className={featureCls} onClick={() => handleShowIrnLink(t)} title="Open the IRN Pending link">
          <LinkIcon /> IRN Link
        </button>
      )}
      {t.auto_erp_allowed && (
        <button type="button" className={featureCls} onClick={() => setAutoErpTenant(t)} title="Auto ERP Submission settings">
          <BoltIcon className="h-3.5 w-3.5 text-amber-500" /> Auto ERP
        </button>
      )}
      {t.print_allowed && (
        <button type="button" className={featureCls} onClick={() => setPrintTenant(t)} title="Office printing settings">
          <PrinterIcon className="h-3.5 w-3.5 text-violet-500" /> Printing
        </button>
      )}
      {!t.irn_pending_access_key && !t.auto_erp_allowed && !t.print_allowed && <span className="text-xs text-slate-400">—</span>}
    </div>
  );
  const menu = (t: Tenant) => (
    <RowMenu tenant={t} busy={irnLinkBusy} onEdit={() => setEditTenant(t)} onUsers={() => setUsersOfTenant(t)} onIrn={() => handleShowIrnLink(t)}
      onAutoErp={() => setAutoErpTenant(t)} onPrinting={() => setPrintTenant(t)} onWhatsApp={() => setWaTenant(t)} onExtension={() => setExtTenant(t)} onTracking={() => setTrkTenant(t)}
      onToggle={() => handleToggleActive(t)} onDelete={() => handleDeleteTenant(t)} />
  );
  const sortHead = (key: SortKey, label: string, cls = "") => (
    <th className={`px-4 py-3 ${cls}`}>
      <button type="button" onClick={() => toggleSort(key)} className="inline-flex items-center gap-1.5 hover:text-slate-900 dark:hover:text-slate-100">
        {label}<SortIcon className={`h-3.5 w-3.5 ${sort.key === key ? "text-brand-600 dark:text-brand-400" : "text-slate-300 dark:text-slate-600"}`} />
      </button>
    </th>
  );

  const cards = [
    { label: "Total Tenants", value: kpi.total, Icon: UsersIcon, tone: "from-violet-50 text-violet-600 dark:from-violet-500/10 dark:text-violet-300", ring: "from-violet-50/60" },
    { label: "Active", value: kpi.active, Icon: CheckCircleIcon, tone: "from-emerald-50 text-emerald-600 dark:from-emerald-500/10 dark:text-emerald-300", ring: "from-emerald-50/60" },
    { label: "Disabled", value: kpi.disabled, Icon: PauseIcon, tone: "from-slate-100 text-slate-500 dark:from-slate-800 dark:text-slate-300", ring: "from-slate-50" },
    { label: "Total Users", value: kpi.users, Icon: UserIcon, tone: "from-cyan-50 text-cyan-600 dark:from-cyan-500/10 dark:text-cyan-300", ring: "from-cyan-50/60" },
  ];

  return (
    <AppShell title="Tenants" subtitle="Create and manage the customers on this platform."
      icon={<UsersIcon className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-6">
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">
            {error}
          </div>
        )}

        {/* KPI cards - straight from the tenants and users already loaded */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {cards.map((c) => (
            <div key={c.label} className={`flex items-center gap-4 rounded-2xl border border-slate-200/80 bg-gradient-to-br ${c.ring} to-white p-5 shadow-sm dark:border-slate-800 dark:from-slate-900 dark:to-slate-900`}>
              <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br to-white dark:to-slate-900 ${c.tone}`}>
                <c.Icon className="h-6 w-6" />
              </span>
              <span>
                <span className="block text-sm text-slate-500 dark:text-slate-400">{c.label}</span>
                <span className="block text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{isLoading ? "–" : c.value}</span>
              </span>
            </div>
          ))}
        </div>

        <section className="rounded-2xl border border-slate-200/80 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-5">
            <h2 className="text-xl font-bold text-slate-900 dark:text-slate-50">Tenants</h2>
            <button type="button" onClick={() => setTenantModalOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-brand-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-md shadow-brand-500/20 transition hover:from-brand-700 hover:to-violet-700">
              <PlusIcon className="h-4 w-4" /> New Tenant
            </button>
          </div>

          {/* Toolbar */}
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-4 dark:border-slate-800">
            <div className="relative min-w-[14rem] flex-1">
              <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by tenant name…" aria-label="Search by tenant name"
                className="h-10 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm shadow-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-brand-500/20" />
            </div>
            <select className={selectCls} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value={ALL}>Status: All</option><option value="active">Active</option><option value="disabled">Disabled</option>
            </select>
            <select className={selectCls} value={stateF} onChange={(e) => setStateF(e.target.value)} aria-label="State">
              <option value={ALL}>State: All</option>{states.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
            {filtersOn && (
              <button type="button" onClick={() => { setQ(""); setStatus(ALL); setStateF(ALL); }}
                className="text-sm font-medium text-brand-600 hover:underline dark:text-brand-400">Clear filters</button>
            )}
            <div className="ml-auto flex items-center gap-2">
              <div className="flex overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700" role="group" aria-label="View">
                {(["list", "grid"] as const).map((v) => (
                  <button key={v} type="button" onClick={() => setViewSaved(v)} aria-pressed={view === v} title={v === "list" ? "List view" : "Grid view"}
                    className={`flex h-10 w-11 items-center justify-center ${view === v ? "bg-brand-50 text-brand-700 dark:bg-brand-500/15 dark:text-brand-300" : "bg-white text-slate-500 hover:bg-slate-50 dark:bg-slate-900 dark:hover:bg-slate-800"}`}>
                    {v === "list" ? <ListIcon /> : <GridIcon />}
                  </button>
                ))}
              </div>
              <button type="button" onClick={exportCsv} disabled={filtered.length === 0}
                className="inline-flex h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800">
                <DownloadIcon className="h-4 w-4" /> Export
              </button>
            </div>
          </div>

          {isLoading ? (
            <p className="px-5 py-10 text-center text-sm text-slate-400">Loading tenants…</p>
          ) : filtered.length === 0 ? (
            <div className="px-5 py-12 text-center">
              <BuildingIcon className="mx-auto h-10 w-10 text-slate-300" />
              <p className="mt-2 text-sm text-slate-500">
                {tenants.length === 0 ? "No tenants yet — create your first customer to get started." : "No tenant matches these filters."}
              </p>
            </div>
          ) : view === "list" ? (
            <div className="overflow-x-auto px-3">
              <table className="w-full min-w-[820px] text-sm">
                <thead>
                  <tr className="bg-slate-50/80 text-left text-[13px] font-semibold text-slate-600 dark:bg-slate-800/40 dark:text-slate-300">
                    {sortHead("index", "#", "w-14")}
                    {sortHead("name", "Tenant Name")}
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Users</th>
                    <th className="px-4 py-3">Features</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((t) => (
                    <tr key={t.id} className="border-t border-slate-100 transition-colors hover:bg-brand-50/40 dark:border-slate-800 dark:hover:bg-brand-500/5">
                      <td className="px-4 py-4 tabular-nums text-slate-500">{indexOf[t.id]}</td>
                      <td className="px-4 py-4">
                        <div className="flex items-center gap-3">
                          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300">
                            <BuildingIcon className="h-5 w-5" />
                          </span>
                          <span className="min-w-0">
                            <span className="block font-semibold text-slate-900 dark:text-slate-100">{t.name}</span>
                            {t.created_at && <span className="mt-0.5 block text-xs text-slate-500 dark:text-slate-400">Created: {formatDayMonYear(t.created_at)}</span>}
                            {location(t) ? (
                              <span className="mt-0.5 flex items-center gap-1 text-xs text-slate-500 dark:text-slate-400" title={t.billing_address ?? undefined}>
                                <MapPinIcon className="h-3.5 w-3.5 shrink-0" />{location(t)}
                              </span>
                            ) : (
                              <button type="button" onClick={() => setEditTenant(t)} className="mt-0.5 text-xs font-medium text-brand-600 hover:underline dark:text-brand-400">
                                + Add headquarters city &amp; state
                              </button>
                            )}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-4"><StatusPill active={t.is_active} /></td>
                      <td className="px-4 py-4">
                        <button type="button" onClick={() => setUsersOfTenant(t)} title="Manage users"
                          className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800">
                          <UsersIcon className="h-4 w-4 text-slate-400" />{userCount[t.id] ?? 0}
                        </button>
                      </td>
                      <td className="px-4 py-4">{features(t)}</td>
                      <td className="px-4 py-4 text-right">{menu(t)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 p-5 md:grid-cols-2 xl:grid-cols-3">
              {pageRows.map((t) => (
                <div key={t.id} className="flex flex-col gap-4 rounded-2xl border border-slate-200 p-4 transition hover:border-brand-200 hover:shadow-md dark:border-slate-800 dark:hover:border-brand-500/40">
                  <div className="flex items-start gap-3">
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300">
                      <BuildingIcon className="h-5 w-5" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-semibold text-slate-900 dark:text-slate-100" title={t.name}>{t.name}</p>
                      <p className="flex items-center gap-1 text-xs text-slate-500"><MapPinIcon className="h-3.5 w-3.5 shrink-0" />{location(t) || "No city / state yet"}</p>
                      {t.created_at && <p className="text-xs text-slate-400">Created: {formatDayMonYear(t.created_at)}</p>}
                    </div>
                    {menu(t)}
                  </div>
                  <div className="flex items-center justify-between">
                    <StatusPill active={t.is_active} />
                    <button type="button" onClick={() => setUsersOfTenant(t)} className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-700 hover:text-brand-700 dark:text-slate-200">
                      <UsersIcon className="h-4 w-4 text-slate-400" />{userCount[t.id] ?? 0} users
                    </button>
                  </div>
                  {features(t)}
                </div>
              ))}
            </div>
          )}

          {/* Pagination */}
          {!isLoading && filtered.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-4 text-sm dark:border-slate-800">
              <p className="text-slate-500">
                Showing {(current - 1) * pageSize + 1} – {Math.min(current * pageSize, filtered.length)} of {filtered.length} tenant{filtered.length === 1 ? "" : "s"}
              </p>
              <div className="flex items-center gap-2">
                <select className={selectCls} value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))} aria-label="Rows per page">
                  {[10, 25, 50].map((n) => <option key={n} value={n}>{n} per page</option>)}
                </select>
                <button type="button" disabled={current <= 1} onClick={() => setPage(current - 1)} aria-label="Previous page"
                  className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">‹</button>
                {Array.from({ length: lastPage }, (_, i) => i + 1).slice(Math.max(0, current - 3), Math.max(0, current - 3) + 5).map((n) => (
                  <button key={n} type="button" onClick={() => setPage(n)} aria-current={n === current ? "page" : undefined}
                    className={`flex h-10 min-w-10 items-center justify-center rounded-xl px-3 font-semibold ${n === current ? "bg-gradient-to-r from-brand-600 to-violet-600 text-white shadow-sm" : "border border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
                    {n}
                  </button>
                ))}
                <button type="button" disabled={current >= lastPage} onClick={() => setPage(current + 1)} aria-label="Next page"
                  className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">›</button>
              </div>
            </div>
          )}
        </section>
      </div>

      <CreateTenantModal
        open={tenantModalOpen}
        onClose={() => setTenantModalOpen(false)}
        onCreated={() => {
          setTenantModalOpen(false);
          refresh();
        }}
      />
      <EditTenantModal tenant={editTenant} onClose={() => setEditTenant(null)}
        onSaved={(saved) => { setTenants((prev) => prev.map((row) => (row.id === saved.id ? saved : row))); setEditTenant(null); }} />
      <TenantUsersModal
        tenant={usersOfTenant}
        users={users}
        onClose={() => setUsersOfTenant(null)}
        onChanged={refresh}
      />

      <Modal open={autoErpTenant !== null} onClose={() => { setAutoErpTenant(null); refresh(); }}
        title={`Auto ERP Submission${autoErpTenant ? ` · ${autoErpTenant.name}` : ""}`} maxWidth="max-w-3xl">
        {autoErpTenant && <AutoErpSettingsPanel tenantId={autoErpTenant.id} canAllow />}
      </Modal>

      <Modal open={printTenant !== null} onClose={() => { setPrintTenant(null); refresh(); }}
        title={`Office printing${printTenant ? ` · ${printTenant.name}` : ""}`} maxWidth="max-w-4xl">
        {printTenant && <PrintingSettingsPanel tenantId={printTenant.id} canAllow />}
      </Modal>

      <Modal open={waTenant !== null} onClose={() => setWaTenant(null)}
        title={`WhatsApp reports${waTenant ? ` · ${waTenant.name}` : ""}`} maxWidth="max-w-4xl">
        {waTenant && <WhatsAppReportsPanel tenantId={waTenant.id} canAllow />}
      </Modal>

      <Modal open={extTenant !== null} onClose={() => setExtTenant(null)}
        title={`ERP extension${extTenant ? ` · ${extTenant.name}` : ""}`} maxWidth="max-w-3xl">
        {extTenant && <ErpExtensionPanel tenantId={extTenant.id} canAllow />}
      </Modal>

      <Modal open={trkTenant !== null} onClose={() => setTrkTenant(null)}
        title={`Container tracking${trkTenant ? ` · ${trkTenant.name}` : ""}`} maxWidth="max-w-2xl">
        {trkTenant && <TrackingSettingsPanel tenantId={trkTenant.id} />}
      </Modal>

      <Modal open={irnLinkTenant !== null} onClose={() => setIrnLinkTenant(null)} title="IRN Pending link">
        {irnLinkTenant && (
          <div className="space-y-3">
            <p className="text-sm text-slate-600 dark:text-slate-300">
              Shows only <span className="font-medium text-slate-900 dark:text-slate-100">{irnLinkTenant.name}</span>'s
              jobs in IRN Document Process — no login required. Anyone with this link can open it, so share it only
              with whoever handles DSC signing for this tenant.
            </p>
            <div className="flex items-center gap-2">
              <input
                type="text"
                readOnly
                value={irnPendingLink(irnLinkTenant)}
                onFocus={(e) => e.currentTarget.select()}
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700 outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              />
              <Button size="sm" onClick={handleCopyIrnLink}>
                {irnLinkCopied ? "Copied" : "Copy"}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </AppShell>
  );
}

