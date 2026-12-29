import { useCallback, useEffect, useState, type FormEvent } from "react";
import axios from "axios";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { Toggle } from "../../components/ui/Toggle";
import { RowMenu } from "../../components/ui/RowMenu";
import * as api from "../../api/erpBranchSessions";
import type { BranchLogin } from "../../api/erpBranchSessions";
import type { ErpScript } from "../../types/erpScript";
import { formatTime } from "../../utils/dateTime";

const STATUS_STYLE: Record<string, { label: string; tone: Tone }> = {
  live: { label: "Live", tone: "emerald" },
  logging_in: { label: "Logging in…", tone: "brand" },
  starting: { label: "Starting…", tone: "brand" },
  error: { label: "Can't log in", tone: "rose" },
  off: { label: "Off", tone: "rose" },
};

function ago(iso: string | null): string {
  if (!iso) return "—";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return `${Math.round(s / 3600)} h ago`;
}

/** Always-on ERP logins, one per branch. Jobs of a branch-routed script run on these. */
export function BranchLoginsCard({ tenantId, scripts, onRows }: {
  tenantId: string;
  scripts: ErpScript[];
  /** Told each time the list is read, so the page can show the state on its tab. */
  onRows?: (rows: BranchLogin[]) => void;
}) {
  const [rows, setRows] = useState<BranchLogin[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [branch, setBranch] = useState("");
  const [scriptId, setScriptId] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [maxTabs, setMaxTabs] = useState("3");
  const [enabled, setEnabled] = useState(true);
  const [also, setAlso] = useState("");
  const [usedBy, setUsedBy] = useState<string[]>([]);
  const [usedByOpen, setUsedByOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  // "Check now": which rows are being checked (with the last-check time before the press), and
  // what each check found - otherwise a live login stays "Live" and the press looks like nothing.
  const [checking, setChecking] = useState<Record<string, string | null>>({});
  const [checked, setChecked] = useState<Record<string, string>>({});

  const loginScripts = scripts.filter((s) => s.checkpoint_index !== null && s.checkpoint_index !== undefined);
  const alsoList = also.split(",").map((b) => b.trim()).filter(Boolean);
  const scriptName = new Map(scripts.map((s) => [s.id, s.name]));

  const load = useCallback(async () => {
    try {
      setRows(await api.listBranchLogins(tenantId));
      setError(null);
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not load branch logins." : "Could not load branch logins.");
    }
  }, [tenantId]);

  useEffect(() => {
    load();
    const t = window.setInterval(load, 10000); // status changes as the keepers log in / check
    return () => window.clearInterval(t);
  }, [load]);

  useEffect(() => { onRows?.(rows); }, [rows, onRows]);

  function openNew() {
    setEditId(null);
    setBranch("");
    setAlso("");
    setScriptId(loginScripts[0]?.id ?? "");
    setUsername("");
    setPassword("");
    setMaxTabs("3");
    setEnabled(true);
    setUsedBy([]);
    setUsedByOpen(false);
    setFormError(null);
    setOpen(true);
  }

  function openEdit(r: BranchLogin) {
    setEditId(r.id);
    setBranch(r.branch);
    setAlso((r.extra_branches ?? []).join(", "));
    setScriptId(r.login_script_id);
    setUsername(r.username ?? "");
    setPassword("");
    setMaxTabs(String(r.max_tabs));
    setEnabled(r.enabled);
    setUsedBy(r.script_ids ?? []);
    setUsedByOpen(false);
    setFormError(null);
    setOpen(true);
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    const tabs = Number(maxTabs);
    if (!Number.isInteger(tabs) || tabs < 1) {
      setFormError("Jobs at once must be a whole number of at least 1.");
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const body = {
        branch: branch.trim(),
        login_script_id: scriptId,
        username: username.trim() || null,
        max_tabs: tabs,
        enabled,
        script_ids: usedBy,
        extra_branches: alsoList,
        ...(password ? { password } : {}),
      };
      if (editId) await api.updateBranchLogin(editId, body);
      else await api.createBranchLogin(tenantId, body);
      setOpen(false);
      load();
    } catch (err) {
      setFormError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not save." : "Could not save.");
    } finally {
      setSaving(false);
    }
  }

  async function checkNow(r: BranchLogin) {
    setChecking((c) => ({ ...c, [r.id]: r.last_check_at }));
    setChecked((c) => {
      const n = { ...c };
      delete n[r.id];
      return n;
    });
    try {
      await api.checkBranchLogin(r.id);
    } catch (err) {
      setChecking((c) => {
        const n = { ...c };
        delete n[r.id];
        return n;
      });
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not check." : "Could not check.");
      return;
    }
    // The keeper picks the request up within a few seconds; poll until it has answered.
    const before = r.last_check_at;
    const started = Date.now();
    const poll = async () => {
      let rowsNow: BranchLogin[] = [];
      try {
        rowsNow = await api.listBranchLogins(tenantId);
        setRows(rowsNow);
      } catch {
        /* keep polling */
      }
      const now = rowsNow.find((x) => x.id === r.id);
      const answered = now && (now.last_check_at !== before || now.status !== "live");
      if (answered || Date.now() - started > 90000) {
        const t = formatTime(new Date());
        setChecked((c) => ({
          ...c,
          [r.id]: !now
            ? "Check sent - refresh to see the result."
            : now.status === "live" && now.last_check_at !== before
              ? `Checked ${t} — login is live and reaches the entry screen.`
              : now.status === "live"
                ? "No answer from the keeper yet - it may be busy; the status above is current."
                : `Checked ${t} — the login had dropped, logging in again…`,
        }));
        setChecking((c) => {
          const n = { ...c };
          delete n[r.id];
          return n;
        });
        return;
      }
      window.setTimeout(poll, 2000);
    };
    window.setTimeout(poll, 2000);
  }

  async function act(fn: () => Promise<unknown>) {
    try {
      await fn();
      load();
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "That did not work." : "That did not work.");
    }
  }

  return (
    <Card>
      <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4">
        <div>
          <h2 className="font-semibold text-ink">Branch logins</h2>
          <p className="mt-0.5 max-w-3xl text-xs text-slate-500">
            One ERP user per branch, kept logged in all the time and checked every 5 minutes. A script
            with a <b>branch field</b> runs each job on its branch's login, from after the checkpoint,
            several at once. The ERP keeps one branch per login, so each branch needs its <b>own ERP
            user</b> — and nobody else may log in as it, or the live session drops.
          </p>
        </div>
        <Button size="sm" className="shrink-0" onClick={openNew} disabled={loginScripts.length === 0}>+ Add branch login</Button>
      </div>
      {error && <div className="px-5 pt-4"><Alert>{error}</Alert></div>}
      {loginScripts.length === 0 && (
        <p className="px-5 pt-4 text-xs text-amber-700">
          Mark the checkpoint (the step where login ends) on a script first — that script's steps up to
          the checkpoint are how a branch logs in.
        </p>
      )}
      <div className="divide-y divide-slate-100">
        {rows.length === 0 && <p className="px-5 py-4 text-sm text-slate-500">No branch logins yet.</p>}
        {rows.map((r) => {
          // Turned off wins over whatever the keeper last wrote - it may not have stopped yet.
          const st = r.enabled ? (STATUS_STYLE[r.status] ?? STATUS_STYLE.off) : STATUS_STYLE.off;
          return (
            <div key={r.id} className="flex items-center justify-between gap-4 px-5 py-3.5 transition-colors hover:bg-slate-50">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-ink">{[r.branch, ...(r.extra_branches ?? [])].join(", ")}</span>
                  <Pill tone={st.tone}>{st.label}</Pill>
                  <span className="text-xs text-slate-500">
                    {r.extra_branches?.length ? "one job after another" : `up to ${r.max_tabs} job${r.max_tabs === 1 ? "" : "s"} at once`}
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-slate-500">
                  User: {r.username || "the login script's own"} · Logs in with: {scriptName.get(r.login_script_id) ?? "—"} ·
                  Used by: {r.script_ids?.length ? r.script_ids.map((id) => scriptName.get(id) ?? "?").join(", ") : "all scripts"} ·
                  Last check: {ago(r.last_check_at)}
                  {r.enabled && r.live_since && r.status === "live" ? ` · live since ${ago(r.live_since)}` : ""}
                </p>
                {r.status_note && r.enabled && <p className="text-xs text-rose-600">{r.status_note}</p>}
                {checked[r.id] && r.enabled && <p className="text-xs text-emerald-700">{checked[r.id]}</p>}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <Button size="sm" variant="secondary" onClick={() => checkNow(r)} disabled={!r.enabled || r.id in checking}>
                  {r.id in checking ? "Checking…" : "Check now"}
                </Button>
                <Toggle showState checked={r.enabled} label={`${r.branch} ERP login`}
                  onChange={() => act(() => api.updateBranchLogin(r.id, { enabled: !r.enabled }))} />
                <RowMenu label={`More actions for ${r.branch}`} items={[
                  { label: "Edit", onSelect: () => openEdit(r) },
                  {
                    label: "Delete",
                    danger: true,
                    onSelect: () => {
                      if (window.confirm(`Delete the ${r.branch} branch login? Its jobs will fail until a login for ${r.branch} is added again.`)) {
                        act(() => api.deleteBranchLogin(r.id));
                      }
                    },
                  },
                ]} />
              </div>
            </div>
          );
        })}
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title={editId ? "Edit branch login" : "Add branch login"} maxWidth="max-w-lg">
        <form className="flex flex-col gap-4" onSubmit={save}>
          <Input label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="e.g. Chennai" required />
          <p className="-mt-3 text-xs text-slate-400">Exactly as the job's branch field carries it. It is also what the login picks as the branch.</p>
          <Input label="Also used for these branches" value={also} onChange={(e) => setAlso(e.target.value)} placeholder="e.g. Tuticorin, Cochin" />
          <p className="-mt-3 text-xs text-slate-400">
            Only for an ERP user that can choose these branches at login. Separate them with a comma. The login
            changes branch between jobs, so its jobs then run one after another.
          </p>
          <Select label="Logs in with (steps up to the checkpoint)" value={scriptId} onChange={(e) => setScriptId(e.target.value)}>
            {loginScripts.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select>
          <div className="grid grid-cols-2 gap-3">
            <Input label="ERP user ID" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="the script's own if empty" />
            <Input
              label="ERP password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={editId ? "leave blank to keep" : "the script's own if empty"}
              autoComplete="new-password"
            />
          </div>
          <div className="relative">
            <p className="mb-1.5 text-sm font-medium text-slate-700 dark:text-slate-300">Used by scripts</p>
            <button
              type="button"
              onClick={() => setUsedByOpen((o) => !o)}
              className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-left text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <span className="truncate">
                {usedBy.length === 0
                  ? "All scripts"
                  : usedBy.map((id) => scriptName.get(id) ?? "?").join(", ")}
              </span>
              <span className="ml-2 text-slate-400">{usedByOpen ? "▲" : "▼"}</span>
            </button>
            {usedByOpen && (
              <div className="absolute z-10 mt-1 max-h-56 w-full overflow-y-auto rounded-lg border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-700 dark:bg-slate-900">
                <label className="flex items-center gap-2 rounded px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800">
                  <input type="checkbox" checked={usedBy.length === 0} onChange={() => setUsedBy([])} />
                  All scripts
                </label>
                {scripts.map((s) => (
                  <label key={s.id} className="flex items-center gap-2 rounded px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800">
                    <input
                      type="checkbox"
                      checked={usedBy.includes(s.id)}
                      onChange={(e) => setUsedBy((arr) => (e.target.checked ? [...arr, s.id] : arr.filter((x) => x !== s.id)))}
                    />
                    <span className="truncate">{s.name}</span>
                    {s.branch_field ? (
                      <span className="ml-auto shrink-0 rounded-full bg-brand-50 px-2 py-0.5 text-[11px] text-brand-700 dark:bg-brand-500/10 dark:text-brand-300">by branch</span>
                    ) : (
                      <span className="ml-auto shrink-0 text-[11px] text-slate-400">no branch field</span>
                    )}
                  </label>
                ))}
              </div>
            )}
            <p className="mt-1 text-xs text-slate-400">
              Which shipment type scripts (Air Import, Sea Import…) may run their jobs on this login. Leave on
              All scripts to share it. Two logins of the same branch must tick different scripts.
            </p>
          </div>
          <div className="grid grid-cols-2 items-end gap-3">
            <Input label="Jobs at once" type="number" min={1} max={20} value={alsoList.length ? "1" : maxTabs}
              disabled={alsoList.length > 0} onChange={(e) => setMaxTabs(e.target.value)} />
            <label className="flex items-center gap-2 pb-2.5 text-sm text-slate-700 dark:text-slate-300">
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
              Keep this branch logged in
            </label>
          </div>
          <p className="text-xs text-slate-400">
            Jobs at once is per branch; the overall limit is still the ERP script workers setting (or Auto) under Settings.
          </p>
          {formError && <Alert>{formError}</Alert>}
          <Button type="submit" isLoading={saving} disabled={!branch.trim() || !scriptId}>{editId ? "Save" : "Add branch login"}</Button>
        </form>
      </Modal>
    </Card>
  );
}
