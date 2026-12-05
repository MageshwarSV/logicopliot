import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { ActionMenu } from "../../components/ActionMenu";
import { DocumentIcon, EyeIcon, GearIcon, PencilIcon, PlusIcon, SearchIcon, SortIcon, TrashIcon } from "../../components/ui/icons";
import * as onboardingApi from "../../api/onboarding";
import * as tenantsApi from "../../api/tenants";
import { getSystemSettings, type SystemSettings } from "../../api/systemSettings";
import type { TemplateGroup } from "../../types/onboarding";
import { formatDayMonYear } from "../../utils/dateTime";
import type { Tenant } from "../../types/tenant";

const STATUS_STYLE: Record<string, { pill: string; dot: string }> = {
  draft: { pill: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300", dot: "bg-slate-400" },
  ready: { pill: "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300", dot: "bg-indigo-500" },
  approved: { pill: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300", dot: "bg-emerald-500" },
  changes_requested: { pill: "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300", dot: "bg-amber-500" },
};
const statusLabel = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

function CopyIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinejoin="round" className={className} aria-hidden>
      <rect x="8" y="8" width="12" height="12" rx="2" /><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
    </svg>
  );
}
function ChipIcon({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" className={className} aria-hidden>
      <rect x="6" y="6" width="12" height="12" rx="2" /><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3" />
      <text x="12" y="14.5" textAnchor="middle" fontSize="6.5" fontWeight="700" fill="currentColor" stroke="none">AI</text>
    </svg>
  );
}
type SortKey = "name" | "tenant" | "status" | "jobs";

export function TemplateListPage() {
  const navigate = useNavigate();
  const [groups, setGroups] = useState<TemplateGroup[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TemplateGroup | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [copyTarget, setCopyTarget] = useState<TemplateGroup | null>(null);
  const [copyName, setCopyName] = useState("");
  const [copyDestTenantId, setCopyDestTenantId] = useState("");
  const [copying, setCopying] = useState(false);
  const [tenantFilter, setTenantFilter] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "name", dir: 1 });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [renameTarget, setRenameTarget] = useState<TemplateGroup | null>(null);
  const [renameName, setRenameName] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [renameError, setRenameError] = useState<string | null>(null);

  async function load() {
    try {
      const [g, t] = await Promise.all([onboardingApi.listGroups(), tenantsApi.listTenants()]);
      setGroups(g);
      setTenants(t);
    } catch {
      setError("Failed to load templates. Is the backend running?");
    } finally {
      setLoading(false);
    }
  }

  const [models, setModels] = useState<SystemSettings["ai_models"] | null>(null);

  useEffect(() => {
    load();
    // Shown, never required: the list still works if this one call fails.
    getSystemSettings().then((s) => setModels(s.ai_models ?? null)).catch(() => setModels(null));
  }, []);

  const tenantName = useMemo(() => new Map(tenants.map((t) => [t.id, t.name])), [tenants]);

  const filteredGroups = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const rows = groups
      .filter((g) => !tenantFilter || g.tenant_id === tenantFilter)
      .filter((g) => !needle || g.name.toLowerCase().includes(needle));
    if (sort.key === "jobs") return [...rows].sort((a, b) => ((a.job_count ?? 0) - (b.job_count ?? 0)) * sort.dir);
    const val = (g: TemplateGroup) => (sort.key === "name" ? g.name : sort.key === "tenant" ? tenantName.get(g.tenant_id) ?? "" : g.status).toLowerCase();
    return [...rows].sort((a, b) => val(a).localeCompare(val(b)) * sort.dir);
  }, [groups, tenantFilter, q, sort, tenantName]);
  useEffect(() => { setPage(1); }, [tenantFilter, q, pageSize]);
  const lastPage = Math.max(1, Math.ceil(filteredGroups.length / pageSize));
  const current = Math.min(page, lastPage);
  const pageRows = filteredGroups.slice((current - 1) * pageSize, current * pageSize);

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    setError(null);
    try {
      await onboardingApi.deleteGroup(deleteTarget.id);
      setDeleteTarget(null);
      await load();
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setDeleteTarget(null);
      setError(typeof detail === "string" ? detail : "Could not delete that template.");
    } finally {
      setDeleting(false);
    }
  }

  async function confirmCopy() {
    if (!copyTarget) return;
    setCopying(true);
    setError(null);
    try {
      // Only sent when it actually differs from the source - same wording the backend uses
      // to decide "same tenant" (its own only behavior before this picker existed) vs. a real
      // cross-tenant copy, so leaving the picker on the default tenant changes nothing.
      const destTenantId = copyDestTenantId && copyDestTenantId !== copyTarget.tenant_id
        ? copyDestTenantId
        : undefined;
      const copy = await onboardingApi.duplicateGroup(copyTarget.id, copyName.trim(), destTenantId);
      setCopyTarget(null);
      await load();
      // Straight into the copy: the only reason to make one is to change something in it.
      navigate(`/super-admin/template-creation?edit=${copy.id}`);
    } catch (err: any) {
      setError(err?.response?.data?.detail ?? "Could not copy that template.");
    } finally {
      setCopying(false);
    }
  }

  async function confirmRename() {
    if (!renameTarget) return;
    setRenaming(true);
    setRenameError(null);
    try {
      await onboardingApi.renameGroup(renameTarget.id, renameName.trim());
      setRenameTarget(null);
      await load();
    } catch (err: any) {
      setRenameError(err?.response?.data?.detail ?? "Could not rename that template.");
    } finally {
      setRenaming(false);
    }
  }

  // The naming standard, checked as you type (advice only - the server refuses just an empty
  // name or one this customer already uses).
  const renameChecks = useMemo(() => {
    const n = renameName.trim();
    const mode = renameTarget?.mode ?? "";
    const others = groups.filter((g) => renameTarget && g.tenant_id === renameTarget.tenant_id && g.id !== renameTarget.id);
    const out: { ok: boolean; text: string }[] = [];
    if (!n) return out;
    out.push(mode
      ? { ok: n.toLowerCase().startsWith(mode.toLowerCase()), text: `Starts with the shipment mode ("${mode}")` }
      : { ok: /^(air|sea|road|train)\s+(import|export)/i.test(n), text: "Starts with the shipment mode (e.g. Air Import)" });
    out.push({ ok: !/(january|february|march|april|may|june|july|august|september|october|november|december|\b20\d\d\b|\b\d{1,2}[/-]\d{1,2})/i.test(n), text: "No dates in the name" });
    out.push({ ok: !/\b(copy|test|new|final|old|temp)\b|\(excel\)/i.test(n), text: 'No "copy", "test", "new", "final" or "(excel)"' });
    const tenant = renameTarget ? tenantName.get(renameTarget.tenant_id) ?? "" : "";
    out.push({ ok: !tenant || !n.toLowerCase().includes(tenant.toLowerCase()), text: "No customer name (it already shows in the Tenant column)" });
    out.push({ ok: n.length <= 40, text: `40 characters or fewer (${n.length})` });
    out.push({ ok: !others.some((g) => g.name.trim().toLowerCase() === n.toLowerCase()), text: "Not already used by this customer" });
    return out;
  }, [renameName, renameTarget, groups, tenantName]);
  const duplicateName = renameChecks.length > 0 && !renameChecks[renameChecks.length - 1].ok;

  const sortHead = (key: SortKey, label: string) => (
    <button type="button" onClick={() => setSort((x) => (x.key === key ? { key, dir: x.dir === 1 ? -1 : 1 } : { key, dir: 1 }))}
      className="inline-flex items-center gap-1.5 hover:text-slate-900 dark:hover:text-slate-100">
      {label}<SortIcon className={`h-3.5 w-3.5 ${sort.key === key ? "text-indigo-600 dark:text-indigo-400" : "text-slate-300 dark:text-slate-600"}`} />
    </button>
  );
  const openRename = (g: TemplateGroup) => { setRenameTarget(g); setRenameName(g.name); setRenameError(null); };
  const openCopy = (g: TemplateGroup) => { setCopyTarget(g); setCopyName(`${g.name}(excel)`); setCopyDestTenantId(g.tenant_id); };

  return (
    <AppShell title="Template List" subtitle="Every template you've configured. Open one to view its crops and edit."
      icon={<DocumentIcon className="h-6 w-6" />}>
      <div className="mx-auto max-w-[1400px] space-y-5">
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">
            {error}
          </div>
        )}

        {models && (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-2xl border border-indigo-100 bg-gradient-to-r from-indigo-50/80 to-violet-50/60 px-5 py-4 dark:border-indigo-500/20 dark:from-indigo-500/10 dark:to-violet-500/5">
            <span className="text-indigo-600 dark:text-indigo-300"><ChipIcon /></span>
            <div className="flex min-w-0 flex-1 flex-col gap-1 text-sm text-slate-700 dark:text-slate-200">
              <p className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
                <span className="font-semibold text-slate-900 dark:text-slate-50">AI model used by every template</span>
                <span>Documents (classify + extract): <b className="font-semibold text-slate-900 dark:text-slate-50">{models.document_model}</b>
                  <span className="text-slate-500">{models.reads_page_images ? " · reads page images" : " · reads OCR text"}</span></span>
              </p>
              <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <span>Text calls (computed fields, helpers): <b className="font-semibold text-slate-900 dark:text-slate-50">{models.text_model}</b></span>
                <span className="hidden text-slate-300 sm:inline">|</span>
                <span className="text-xs text-indigo-700/80 dark:text-indigo-300/80">Set per server in .env (OPENAI_MODEL, VISION_ENGINE_MODEL)</span>
              </p>
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[14rem] flex-1">
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search template name…" aria-label="Search template name"
              className="h-11 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-indigo-500/20" />
          </div>
          <label className="flex items-center gap-2 text-sm font-medium text-slate-600 dark:text-slate-300">
            Tenant
            <select value={tenantFilter} onChange={(e) => setTenantFilter(e.target.value)}
              className="h-11 min-w-[14rem] rounded-xl border border-slate-200 bg-white pl-3 pr-8 text-sm text-slate-700 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
              <option value="">All tenants</option>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
          <button type="button" title="Opens in a new window" onClick={() => window.open("/super-admin/template-creation", "_blank", "noopener")}
            className="ml-auto inline-flex h-11 items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 text-sm font-semibold text-white shadow-md shadow-indigo-500/20 transition hover:from-indigo-700 hover:to-violet-700">
            <PlusIcon className="h-4 w-4" /> New Template
          </button>
        </div>

        <section className="rounded-2xl border border-slate-200/80 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
          {loading ? (
            <p className="px-5 py-10 text-center text-sm text-slate-400">Loading templates…</p>
          ) : filteredGroups.length === 0 ? (
            <p className="px-5 py-12 text-center text-sm text-slate-500">
              {groups.length === 0 ? "No templates yet — create one with New Template." : "No template matches these filters."}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead>
                  <tr className="bg-slate-50/80 text-left text-[13px] font-semibold text-slate-700 dark:bg-slate-800/40 dark:text-slate-200">
                    <th className="py-3.5 pl-20 pr-4">{sortHead("name", "Template")}</th>
                    <th className="px-4 py-3.5">{sortHead("tenant", "Tenant")}</th>
                    <th className="px-4 py-3.5">AI Model</th>
                    <th className="px-4 py-3.5">{sortHead("jobs", "Jobs")}</th>
                    <th className="px-4 py-3.5">{sortHead("status", "Status")}</th>
                    <th className="px-6 py-3.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((g) => {
                    const st = STATUS_STYLE[g.status] ?? STATUS_STYLE.draft;
                    return (
                      <tr key={g.id} className="border-t border-slate-100 transition-colors hover:bg-indigo-50/40 dark:border-slate-800 dark:hover:bg-indigo-500/5">
                        <td className="px-4 py-3.5">
                          <button type="button" onClick={() => navigate(`/super-admin/template-creation?edit=${g.id}`)} className="flex items-center gap-4 text-left">
                            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-300">
                              <DocumentIcon className="h-5 w-5" />
                            </span>
                            <span className="min-w-0">
                              <span className="block font-semibold text-slate-900 hover:text-indigo-700 dark:text-slate-100 dark:hover:text-indigo-300">{g.name}</span>
                              {g.created_at && <span className="mt-0.5 block text-xs font-normal text-slate-500 dark:text-slate-400">Created: {formatDayMonYear(g.created_at)}</span>}
                            </span>
                          </button>
                        </td>
                        <td className="px-4 py-3.5 text-slate-700 dark:text-slate-300">{tenantName.get(g.tenant_id) ?? "—"}</td>
                        <td className="px-4 py-3.5">
                          {models ? (
                            <span className="inline-flex items-center rounded-full border border-indigo-100 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-500/10 dark:text-indigo-200"
                              title={models.reads_page_images ? "Reads the page images" : "Reads the OCR text"}>
                              {models.document_model}
                            </span>
                          ) : <span className="text-xs text-slate-400">—</span>}
                        </td>
                        <td className="px-4 py-3.5 font-semibold tabular-nums text-slate-800 dark:text-slate-100" title="Jobs run on this template">
                          {g.job_count == null ? <span className="text-xs font-normal text-slate-400">—</span> : g.job_count.toLocaleString("en-IN")}
                        </td>
                        <td className="px-4 py-3.5">
                          <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${st.pill}`}>
                            <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />{statusLabel(g.status)}
                          </span>
                        </td>
                        <td className="px-6 py-3.5 text-right">
                          <ActionMenu label={`Actions for ${g.name}`} items={[
                            { label: "View / Edit", icon: <EyeIcon className="h-4 w-4" />, onClick: () => navigate(`/super-admin/template-creation?edit=${g.id}`) },
                            { label: "Document Processing", icon: <GearIcon className="h-4 w-4" />, onClick: () => navigate(`/super-admin/document-processing?template=${g.id}`) },
                            { label: "Rename", icon: <PencilIcon className="h-4 w-4" />, onClick: () => openRename(g) },
                            { label: "Duplicate", icon: <CopyIcon />, onClick: () => openCopy(g) },
                            (g.job_count ?? 0) > 0
                              // A template with jobs is never deleted (the server refuses too).
                              ? { label: `Delete - not allowed, has ${g.job_count} job${g.job_count === 1 ? "" : "s"}`, icon: <TrashIcon className="h-4 w-4" />, onClick: () => {}, disabled: true, divider: true }
                              : { label: "Delete", icon: <TrashIcon className="h-4 w-4" />, onClick: () => setDeleteTarget(g), danger: true, divider: true },
                          ]} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {!loading && filteredGroups.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-4 text-sm dark:border-slate-800">
              <p className="text-slate-500">
                Showing {(current - 1) * pageSize + 1} – {Math.min(current * pageSize, filteredGroups.length)} of {filteredGroups.length} template{filteredGroups.length === 1 ? "" : "s"}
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

      <Modal open={copyTarget !== null} onClose={() => setCopyTarget(null)} title="Duplicate template?">
        <div className="flex flex-col gap-4">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Copy <b>{copyTarget?.name}</b> &mdash; its documents and sample files, every field with
            its prompts, the custom fields and the cross-document links. Use this when the same
            paperwork has to reach the ERP a second way, e.g. typed field by field on one and
            imported as a workbook on the other &mdash; or when a brand-new customer's paperwork is
            close to one already trained, so their own template starts from this one instead of
            from scratch.
          </p>
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
              Name for the copy
            </label>
            <input
              value={copyName}
              onChange={(e) => setCopyName(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-900"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
              Destination tenant
            </label>
            <select
              value={copyDestTenantId}
              onChange={(e) => setCopyDestTenantId(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-900"
            >
              {tenants.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.id === copyTarget?.tenant_id ? `${t.name} (same tenant)` : t.name}
                </option>
              ))}
            </select>
          </div>
          <p className="text-xs text-slate-500">
            The email address and operator that route incoming documents are <b>not</b> copied
            &mdash; set those on the copy if it should pull its own mail. Picking a{" "}
            <b>different</b> tenant also leaves behind any hardcoded values (they belong to{" "}
            {copyTarget?.name ?? "the original"}, not the new customer), the material-master
            workbook, and any ERP automation script &mdash; the new tenant's copy is otherwise
            fully independent and editing it never affects the original.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setCopyTarget(null)}>Cancel</Button>
            <Button onClick={confirmCopy} isLoading={copying} disabled={!copyName.trim() || !copyDestTenantId}>
              Make the copy
            </Button>
          </div>
        </div>
      </Modal>

      <Modal open={renameTarget !== null} onClose={() => setRenameTarget(null)} title="Rename template">
        <div className="flex flex-col gap-4">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Only the name changes. Jobs, fields, ERP scripts, users and email routing all refer to the template
            itself, so nothing else is touched and past jobs keep working.
          </p>
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">New name</label>
            <input
              autoFocus
              value={renameName}
              onChange={(e) => setRenameName(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && renameName.trim() && !duplicateName) confirmRename(); }}
              maxLength={200}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-600 dark:bg-slate-900"
            />
            {renameTarget?.mode && !renameName.trim().toLowerCase().startsWith(renameTarget.mode.toLowerCase()) && (
              <button type="button" onClick={() => setRenameName(renameTarget.mode ?? "")}
                className="mt-1 text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-400">
                Use "{renameTarget.mode}"
              </button>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-300">
            <p className="mb-1.5 font-semibold text-slate-800 dark:text-slate-100">Naming standard</p>
            <p className="mb-1"><b>Shipment mode</b> first, then <b>– what makes it different</b> only if the customer has more than one of that mode.</p>
            <ul className="mb-2 list-disc space-y-0.5 pl-4">
              <li><span className="font-mono">Air Import</span>, <span className="font-mono">Sea Export</span> - the customer's only template of that mode</li>
              <li><span className="font-mono">Sea Import – Excel</span>, <span className="font-mono">Air Import – Bangalore</span>, <span className="font-mono">Sea Import – Nokia</span> - when there are two</li>
              <li>Title Case, short (40 characters or fewer). No dates, no customer name, no "copy / test / final".</li>
            </ul>
            {renameChecks.length > 0 && (
              <ul className="space-y-0.5 border-t border-slate-200 pt-2 dark:border-slate-700">
                {renameChecks.map((c) => (
                  <li key={c.text} className={c.ok ? "text-emerald-700 dark:text-emerald-300" : "text-amber-700 dark:text-amber-300"}>
                    {c.ok ? "✓" : "!"} {c.text}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {renameError && <p className="text-sm text-rose-600">{renameError}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setRenameTarget(null)}>Cancel</Button>
            <Button onClick={confirmRename} isLoading={renaming}
              disabled={!renameName.trim() || renameName.trim() === renameTarget?.name || duplicateName}>
              Rename
            </Button>
          </div>
        </div>
      </Modal>

      <Modal open={deleteTarget !== null} onClose={() => setDeleteTarget(null)} title="Delete template?">
        <div className="flex flex-col gap-4">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Delete <b>{deleteTarget?.name}</b>? This permanently removes the template, its documents and crops,
            cross-document links and operator assignments. It has no jobs. This can't be undone.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="danger" onClick={confirmDelete} isLoading={deleting}>Delete template</Button>
          </div>
        </div>
      </Modal>
    </AppShell>
  );
}
