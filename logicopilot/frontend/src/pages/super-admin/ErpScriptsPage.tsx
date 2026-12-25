import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { Pill } from "../../components/ui/StatusBadge";
import { RowMenu } from "../../components/ui/RowMenu";
import { Tabs } from "../../components/ui/Tabs";
import * as erpApi from "../../api/erpScripts";
import * as tenantsApi from "../../api/tenants";
import * as onboardingApi from "../../api/onboarding";
import type { ErpScript } from "../../types/erpScript";
import type { Tenant } from "../../types/tenant";
import type { TemplateGroup } from "../../types/onboarding";
import type { BranchLogin } from "../../api/erpBranchSessions";
import { BranchLoginsCard } from "./BranchLoginsCard";
import { SpareLoginCard, SpareLoginPill } from "./SpareLoginCard";
import type { SpareLogin } from "../../api/erpSpareLogin";

type PageTab = "scripts" | "branches" | "spare" | "templates";
type ScriptView = "ready" | "draft" | "all";

export function ErpScriptsPage() {
  const navigate = useNavigate();
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState("");
  const [groups, setGroups] = useState<TemplateGroup[]>([]);
  const [scripts, setScripts] = useState<ErpScript[]>([]);
  const [error, setError] = useState<string | null>(null);

  // The open tab is in the address, so Back from the recorder returns to the same tab.
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: PageTab = asked === "branches" || asked === "spare" || asked === "templates" ? asked : "scripts";
  const [picked, setPicked] = useState<ScriptView | null>(null);
  const [search, setSearch] = useState("");
  const [branches, setBranches] = useState<BranchLogin[]>([]);
  const onBranchRows = useCallback((rows: BranchLogin[]) => setBranches(rows), []);

  const [spare, setSpare] = useState<SpareLogin | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [hasLogin, setHasLogin] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);

  const [editOpen, setEditOpen] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editUrl, setEditUrl] = useState("");
  const [editHasLogin, setEditHasLogin] = useState(false);
  const [editUsername, setEditUsername] = useState("");
  const [editPassword, setEditPassword] = useState("");
  const [editSelected, setEditSelected] = useState<string[]>([]);
  const [editSubmitting, setEditSubmitting] = useState(false);
  const [editBranchField, setEditBranchField] = useState("");
  // Job action: this script is a button on finished jobs instead of (or as well as) an entry script.
  const [editActionLabel, setEditActionLabel] = useState("");
  const [editActionTemplates, setEditActionTemplates] = useState<string[]>([]);

  useEffect(() => {
    tenantsApi.listTenants().then((t) => {
      setTenants(t);
      if (t[0]) setTenantId(t[0].id);
    }).catch(() => setError("Failed to load tenants."));
  }, []);

  async function refresh(tid: string) {
    if (!tid) return;
    try {
      const [g, s] = await Promise.all([onboardingApi.listGroups(tid), erpApi.listErpScripts(tid)]);
      setGroups(g);
      setScripts(s);
    } catch {
      setError("Failed to load templates / scripts.");
    }
  }

  useEffect(() => {
    if (tenantId) refresh(tenantId);
  }, [tenantId]);

  const groupName = useMemo(() => new Map(groups.map((g) => [g.id, g.name])), [groups]);
  // group ids covered by a READY script (what operators can be assigned)
  const readyCovered = useMemo(() => {
    const s = new Set<string>();
    scripts.forEach((sc) => sc.status === "ready" && (sc.template_ids ?? []).forEach((id) => s.add(id)));
    return s;
  }, [scripts]);

  const readyCount = scripts.filter((s) => s.status === "ready").length;
  // Ready scripts first; a customer with none yet sees all of them.
  const view: ScriptView = picked ?? (readyCount > 0 ? "ready" : "all");
  const q = search.trim().toLowerCase();
  const shown = scripts.filter((s) =>
    (view === "all" || (s.status === "ready") === (view === "ready"))
    && (!q || s.name.toLowerCase().includes(q) || s.url.toLowerCase().includes(q)
      || (s.template_ids ?? []).some((id) => (groupName.get(id) ?? "").toLowerCase().includes(q))));
  const names = (ids: string[] | null | undefined) =>
    (ids ?? []).map((id) => groupName.get(id) ?? "Deleted template").join(", ") || "—";

  const branchesNotLive = branches.filter((b) => b.enabled && b.status === "error").length;
  const branchesOff = branches.filter((b) => !b.enabled).length;
  const templatesReady = groups.filter((g) => readyCovered.has(g.id)).length;

  async function createScript(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const script = await erpApi.createErpScript(tenantId, {
        name,
        url,
        has_login: hasLogin,
        login_username: hasLogin ? username : null,
        login_password: hasLogin ? password : null,
        template_ids: selected,
      });
      setModalOpen(false);
      setName(""); setUrl(""); setHasLogin(false); setUsername(""); setPassword(""); setSelected([]);
      navigate(`/super-admin/erp-scripts/${script.id}`);
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not create ERP script.");
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleReady(s: ErpScript) {
    await erpApi.updateErpScript(s.id, { status: s.status === "ready" ? "draft" : "ready" });
    refresh(tenantId);
  }

  async function remove(s: ErpScript) {
    if (!window.confirm(`Delete the ERP script "${s.name}"? This cannot be undone.`)) return;
    await erpApi.deleteErpScript(s.id);
    refresh(tenantId);
  }

  async function duplicate(s: ErpScript) {
    try {
      const copy = await erpApi.duplicateErpScript(s.id);
      await refresh(tenantId);
      navigate(`/super-admin/erp-scripts/${copy.id}`);
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not duplicate ERP script.");
    }
  }

  function openEdit(s: ErpScript) {
    setEditId(s.id);
    setEditName(s.name);
    setEditUrl(s.url);
    setEditHasLogin(s.has_login);
    setEditUsername(s.login_username ?? "");
    // login_password is never sent back by the API - leave blank, keeps the saved one unless typed.
    setEditPassword("");
    setEditSelected(s.template_ids ?? []);
    setEditBranchField(s.branch_field ?? "");
    setEditActionLabel(s.action_label ?? "");
    setEditActionTemplates(s.action_template_ids ?? []);
    setEditOpen(true);
  }

  async function saveEdit(e: FormEvent) {
    e.preventDefault();
    if (!editId) return;
    setEditSubmitting(true);
    setError(null);
    try {
      await erpApi.updateErpScript(editId, {
        name: editName,
        url: editUrl,
        has_login: editHasLogin,
        login_username: editHasLogin ? editUsername : null,
        // Omitted (not null) when left blank, so a saved password is kept rather than wiped.
        ...(editHasLogin && editPassword ? { login_password: editPassword } : {}),
        template_ids: editSelected,
        branch_field: editBranchField.trim() || null,
        action_label: editActionLabel.trim() || null,
        action_template_ids: editActionLabel.trim() ? editActionTemplates : [],
      });
      setEditOpen(false);
      refresh(tenantId);
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not save changes.");
    } finally {
      setEditSubmitting(false);
    }
  }

  const scriptColumns: Column<ErpScript>[] = [
    {
      header: "Script",
      className: "whitespace-normal",
      render: (s) => (
        <div className="min-w-56">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-ink">{s.name}</span>
            {s.branch_field && <Pill tone="brand">by branch: {s.branch_field}</Pill>}
            {s.action_label && <Pill tone="violet">job action: {s.action_label}</Pill>}
          </div>
          <p className="mt-0.5 break-all text-xs text-slate-500">{s.url}</p>
        </div>
      ),
    },
    {
      header: "Templates",
      className: "whitespace-normal",
      render: (s) => (
        <div className="min-w-40">
          <p>{names(s.template_ids)}</p>
          {s.action_label && <p className="text-xs text-slate-500">Button on finished jobs of: {names(s.action_template_ids)}</p>}
        </div>
      ),
    },
    { header: "Steps", render: (s) => s.steps?.length ?? 0 },
    { header: "Status", render: (s) => <Pill tone={s.status === "ready" ? "emerald" : "slate"}>{s.status === "ready" ? "Ready" : "Draft"}</Pill> },
    {
      header: "Actions",
      headerNode: <span className="sr-only">Actions</span>,
      className: "text-right",
      render: (s) => (
        <div className="flex items-center justify-end gap-1">
          <Button size="sm" variant="secondary" onClick={() => navigate(`/super-admin/erp-scripts/${s.id}`)}>Open recorder</Button>
          <RowMenu label={`More actions for ${s.name}`} items={[
            { label: "Edit", onSelect: () => openEdit(s) },
            { label: s.status === "ready" ? "Set draft" : "Mark ready", onSelect: () => toggleReady(s) },
            { label: "Duplicate", onSelect: () => duplicate(s) },
            { label: "Delete", danger: true, onSelect: () => remove(s) },
          ]} />
        </div>
      ),
    },
  ];

  const templateColumns: Column<TemplateGroup>[] = [
    { header: "Template", render: (g) => <span className="font-medium text-ink">{g.name}</span> },
    {
      header: "Ready script",
      className: "whitespace-normal",
      render: (g) => scripts.filter((s) => s.status === "ready" && (s.template_ids ?? []).includes(g.id)).map((s) => s.name).join(", ") || "—",
    },
    {
      header: "Status",
      render: (g) => readyCovered.has(g.id) ? <Pill tone="emerald">ERP script ready</Pill> : <Pill tone="amber">Needs ERP script</Pill>,
    },
  ];

  return (
    <AppShell
      title="ERP Script Management"
      subtitle="Record how each template's data is entered into the ERP."
      actions={tab === "branches" || tab === "spare" ? undefined : <Button size="sm" onClick={() => setModalOpen(true)} disabled={!tenantId}>+ New ERP Script</Button>}
    >
      {error && <div className="mb-6"><Alert>{error}</Alert></div>}

      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <Tabs
          value={tab}
          onChange={(k) => setParams(k === "scripts" ? {} : { tab: k }, { replace: true })}
          items={[
            { key: "scripts", label: "ERP scripts", count: scripts.length },
            {
              key: "branches",
              label: "Branch logins",
              badge: branchesNotLive > 0 ? <Pill tone="rose">{branchesNotLive} can't log in</Pill>
                : branchesOff > 0 ? <Pill tone="amber">{branchesOff} off</Pill>
                : branches.length > 0 ? <Pill tone="emerald">All on</Pill> : undefined,
            },
            { key: "spare", label: "Spare login", badge: spare ? <SpareLoginPill login={spare} /> : undefined },
            {
              key: "templates",
              label: "Templates",
              badge: groups.length > 0
                ? <Pill tone={templatesReady === groups.length ? "emerald" : "amber"}>{templatesReady} of {groups.length} ready</Pill>
                : undefined,
            },
          ]}
        />
        <div className={tab === "spare" ? "hidden" : "w-64"}>
          <Select label="Tenant" className="w-full" value={tenantId} onChange={(e) => { setTenantId(e.target.value); setPicked(null); setSearch(""); setBranches([]); }}>
            {tenants.length === 0 && <option value="">No tenants</option>}
            {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
        </div>
      </div>

      {tab === "scripts" && (
        <Card>
          <div className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 px-5 py-4">
            <div className="w-72">
              <Input label="Search" placeholder="Script, template or ERP address" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <Tabs
              value={view}
              onChange={(k) => setPicked(k as ScriptView)}
              items={[
                { key: "ready", label: "Ready", count: readyCount },
                { key: "draft", label: "Draft", count: scripts.length - readyCount },
                { key: "all", label: "All", count: scripts.length },
              ]}
            />
          </div>
          <DataTable columns={scriptColumns} rows={shown} keyFor={(s) => s.id} headClassName="bg-slate-50"
            emptyMessage={scripts.length === 0 ? "No ERP scripts yet — create one." : "No ERP script matches."} />
        </Card>
      )}

      {/* Stays loaded behind the other tabs: its status is shown on the tab, and a running
          "Check now" is not lost by looking at another tab. */}
      <div className={tab === "branches" ? "" : "hidden"}>
        {tenantId && <BranchLoginsCard key={tenantId} tenantId={tenantId} scripts={scripts} onRows={onBranchRows} />}
      </div>

      <div className={tab === "spare" ? "" : "hidden"}>
        <SpareLoginCard onChange={setSpare} />
      </div>

      {tab === "templates" && (
        <Card>
          <div className="border-b border-slate-200 px-5 py-4">
            <p className="text-sm text-slate-500">An operator can only be assigned a template that has a <b>ready</b> ERP script.</p>
          </div>
          <DataTable columns={templateColumns} rows={groups} keyFor={(g) => g.id} headClassName="bg-slate-50"
            emptyMessage="No templates for this tenant yet." />
        </Card>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="New ERP Script">
        <form className="flex flex-col gap-4" onSubmit={createScript}>
          <Input label="Script name" value={name} onChange={(e) => setName(e.target.value)} placeholder="ICEGATE entry" required />
          <Input label="ERP URL" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://erp.example.com" required />
          <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
            <input type="checkbox" checked={hasLogin} onChange={(e) => setHasLogin(e.target.checked)} />
            This ERP requires a login
          </label>
          {hasLogin && (
            <div className="grid grid-cols-2 gap-3">
              <Input label="Username" value={username} onChange={(e) => setUsername(e.target.value)} />
              <Input label="Password" type="text" value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
          )}
          <div>
            <p className="mb-1.5 text-sm font-medium text-slate-700 dark:text-slate-300">Templates (fields to enter)</p>
            {groups.length === 0 ? (
              <p className="text-xs text-slate-400">No templates for this tenant.</p>
            ) : (
              <div className="flex max-h-40 flex-col gap-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                {groups.map((g) => (
                  <label key={g.id} className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                    <input type="checkbox" checked={selected.includes(g.id)} onChange={(e) => setSelected((arr) => (e.target.checked ? [...arr, g.id] : arr.filter((x) => x !== g.id)))} />
                    {g.name}
                  </label>
                ))}
              </div>
            )}
            <p className="mt-1 text-xs text-slate-400">You can select multiple templates whose fields feed this ERP form.</p>
          </div>
          {error && <Alert>{error}</Alert>}
          <Button type="submit" isLoading={submitting} disabled={selected.length === 0}>Create &amp; open recorder</Button>
        </form>
      </Modal>

      <Modal open={editOpen} onClose={() => setEditOpen(false)} title="Edit ERP Script">
        <form className="flex flex-col gap-4" onSubmit={saveEdit}>
          <Input label="Script name" value={editName} onChange={(e) => setEditName(e.target.value)} required />
          <Input label="ERP URL" value={editUrl} onChange={(e) => setEditUrl(e.target.value)} required />
          <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
            <input type="checkbox" checked={editHasLogin} onChange={(e) => setEditHasLogin(e.target.checked)} />
            This ERP requires a login
          </label>
          {editHasLogin && (
            <div className="grid grid-cols-2 gap-3">
              <Input label="Username" value={editUsername} onChange={(e) => setEditUsername(e.target.value)} />
              <Input label="Password" type="text" value={editPassword} onChange={(e) => setEditPassword(e.target.value)} placeholder="Leave blank to keep the saved password" />
            </div>
          )}
          <div>
            <p className="mb-1.5 text-sm font-medium text-slate-700 dark:text-slate-300">Templates (fields to enter)</p>
            {groups.length === 0 ? (
              <p className="text-xs text-slate-400">No templates for this tenant.</p>
            ) : (
              <div className="flex max-h-40 flex-col gap-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                {groups.map((g) => (
                  <label key={g.id} className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                    <input type="checkbox" checked={editSelected.includes(g.id)} onChange={(e) => setEditSelected((arr) => (e.target.checked ? [...arr, g.id] : arr.filter((x) => x !== g.id)))} />
                    {g.name}
                  </label>
                ))}
              </div>
            )}
            <p className="mt-1 text-xs text-slate-400">Reassign which template(s) feed this ERP form.</p>
          </div>
          <div>
            <Input
              label="Branch field (optional)"
              value={editBranchField}
              onChange={(e) => setEditBranchField(e.target.value)}
              placeholder="e.g. Destination"
            />
            <p className="mt-1 text-xs text-slate-400">
              The job field that names the ERP branch. When set, each job runs on that branch's
              always-on login (see the Branch logins tab) from after the checkpoint — no login of its
              own — alongside the branch's other jobs. A job whose branch has no login fails with
              a clear reason. Leave empty to run this script the usual way.
            </p>
          </div>
          <div>
            <Input
              label="Job action button (optional)"
              value={editActionLabel}
              onChange={(e) => setEditActionLabel(e.target.value)}
              placeholder="e.g. Get checklist"
            />
            <p className="mt-1 text-xs text-slate-400">
              Set = this script is also a button with this name on FINISHED jobs of the templates
              ticked below. Pressing it runs the script on that job - its values plus what the
              entry read from the ERP (ERP_Job_No) - and keeps any file it downloads with the job.
              An action-only script needs no entry templates above.
            </p>
            {editActionLabel.trim() && groups.length > 0 && (
              <div className="mt-2 flex max-h-40 flex-col gap-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2">
                {groups.map((g) => (
                  <label key={g.id} className="flex items-center gap-2 text-sm text-slate-700">
                    <input type="checkbox" checked={editActionTemplates.includes(g.id)} onChange={(e) => setEditActionTemplates((arr) => (e.target.checked ? [...arr, g.id] : arr.filter((x) => x !== g.id)))} />
                    {g.name}
                  </label>
                ))}
              </div>
            )}
          </div>
          {error && <Alert>{error}</Alert>}
          <Button type="submit" isLoading={editSubmitting}
            disabled={editSelected.length === 0 && !(editActionLabel.trim() && editActionTemplates.length > 0)}>Save changes</Button>
        </form>
      </Modal>
    </AppShell>
  );
}
