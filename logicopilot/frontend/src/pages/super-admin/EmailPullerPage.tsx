import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
import { Toggle } from "../../components/ui/Toggle";
import { RowMenu } from "../../components/ui/RowMenu";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as emailPullerApi from "../../api/emailPullerMailboxes";
import * as jobsApi from "../../api/jobs";
import * as tenantsApi from "../../api/tenants";
import type { MailProvider } from "../../types/auth";
import type { Tenant } from "../../types/tenant";
import { HeldEmailsCard } from "./HeldEmailsCard";
import { ExbondDrawer } from "./ExbondDrawer";
import { ExceptionMails } from "./ExceptionMails";
import { MailTableRunsCard } from "./MailTableRunsCard";
import { Search } from "lucide-react";

const PROVIDER_LABEL: Record<string, string> = { gmail: "Google", zoho: "Zoho" };

/** Connect any mailbox (Gmail/Zoho), independent of any operator user - it lands
 *  Unassigned until a Tenant and Template are picked here, each one independently and
 *  whenever ready. This is now the ONLY place a mailbox gets connected - the Tenant Admin's
 *  own "New User" form no longer has a mailbox card. */
export function EmailPullerPage() {
  const [mailboxes, setMailboxes] = useState<emailPullerApi.ConnectedMailbox[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [groups, setGroups] = useState<jobsApi.AvailableGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyRowId, setBusyRowId] = useState<string | null>(null);
  // The mailbox whose drawer (Ex-Bond subjects) is open.
  const [search, setSearch] = useState("");
  const [openRowId, setOpenRowId] = useState<string | null>(null);

  const [connectOpen, setConnectOpen] = useState(false);
  const [connectEmail, setConnectEmail] = useState("");
  const [connectPassword, setConnectPassword] = useState("");
  const [connectProvider, setConnectProvider] = useState<MailProvider | "">("");
  const [connecting, setConnecting] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);

  const [disconnectTarget, setDisconnectTarget] = useState<emailPullerApi.ConnectedMailbox | null>(null);
  const [disconnecting, setDisconnecting] = useState(false);

  async function load() {
    try {
      const [m, t, g] = await Promise.all([
        emailPullerApi.listMailboxes(),
        tenantsApi.listTenants(),
        jobsApi.listAvailableGroups(),
      ]);
      setMailboxes(m);
      setTenants(t);
      setGroups(g);
    } catch {
      setError("Failed to load mailboxes. Is the backend running?");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  const groupsByTenant = useMemo(() => {
    const map = new Map<string, jobsApi.AvailableGroup[]>();
    for (const g of groups) {
      const arr = map.get(g.tenant_id) ?? [];
      arr.push(g);
      map.set(g.tenant_id, arr);
    }
    return map;
  }, [groups]);

  async function handleConnect(event: FormEvent) {
    event.preventDefault();
    setConnectError(null);
    setConnecting(true);
    try {
      const row = await emailPullerApi.connectMailbox({
        email: connectEmail.trim(),
        app_password: connectPassword,
        ...(connectProvider ? { provider: connectProvider } : {}),
      });
      setMailboxes((prev) => [...prev, row]);
      setConnectOpen(false);
      setConnectEmail("");
      setConnectPassword("");
      setConnectProvider("");
    } catch (err) {
      setConnectError(
        axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not connect this mailbox." : "Could not connect this mailbox.",
      );
    } finally {
      setConnecting(false);
    }
  }

  async function setTenant(row: emailPullerApi.ConnectedMailbox, tenantId: string) {
    setBusyRowId(row.id);
    setError(null);
    try {
      const updated = await emailPullerApi.updateMailbox(row.id, { tenant_id: tenantId || null });
      setMailboxes((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
    } catch {
      setError(`Could not update the tenant for ${row.email}.`);
    } finally {
      setBusyRowId(null);
    }
  }

  async function setGroup(row: emailPullerApi.ConnectedMailbox, groupId: string) {
    setBusyRowId(row.id);
    setError(null);
    try {
      const updated = await emailPullerApi.updateMailbox(row.id, { group_id: groupId || null });
      setMailboxes((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
    } catch {
      setError(`Could not update the template for ${row.email}.`);
    } finally {
      setBusyRowId(null);
    }
  }

  async function togglePaused(row: emailPullerApi.ConnectedMailbox) {
    setBusyRowId(row.id);
    setError(null);
    try {
      const updated = await emailPullerApi.updateMailbox(row.id, { paused: !row.paused });
      setMailboxes((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
    } catch {
      setError(`Could not update ${row.email}.`);
    } finally {
      setBusyRowId(null);
    }
  }

  async function confirmDisconnect() {
    if (!disconnectTarget) return;
    setDisconnecting(true);
    try {
      await emailPullerApi.disconnectMailbox(disconnectTarget.id);
      setMailboxes((prev) => prev.filter((m) => m.id !== disconnectTarget.id));
      setDisconnectTarget(null);
    } catch {
      setError(`Could not disconnect ${disconnectTarget.email}.`);
    } finally {
      setDisconnecting(false);
    }
  }

  const tenantName = (row: emailPullerApi.ConnectedMailbox) => tenants.find((t) => t.id === row.tenant_id)?.name ?? "";
  const groupName = (row: emailPullerApi.ConnectedMailbox) => groups.find((g) => g.id === row.group_id)?.name ?? "";
  const words = search.trim().toLowerCase();
  const shown = mailboxes.filter((m) => !words || [m.email, tenantName(m), groupName(m)].some((v) => v.toLowerCase().includes(words)));

  const columns: Column<emailPullerApi.ConnectedMailbox>[] = [
    {
      header: "Mailbox",
      render: (row) => (
        <div className="min-w-0">
          <p className="truncate text-slate-900 dark:text-slate-100">{row.email}</p>
          <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-slate-600 dark:bg-slate-700 dark:text-slate-300">
            {PROVIDER_LABEL[row.provider] ?? row.provider}
          </span>
        </div>
      ),
    },
    { header: "Tenant", render: (row) => tenantName(row) || <span className="text-slate-400">Not set</span> },
    { header: "Template", render: (row) => groupName(row) || <span className="text-slate-400">{row.tenant_id ? "Any (found from the content)" : "Not set"}</span> },
    {
      header: "Status",
      render: (row) =>
        row.tenant_id ? (
          <div className="flex items-center gap-2">
            <span className="text-xs text-slate-500 dark:text-slate-400">{row.paused ? "Off" : "On"}</span>
            <Toggle
              checked={!row.paused}
              disabled={busyRowId === row.id}
              onChange={() => togglePaused(row)}
              label={`Poll ${row.email}`}
            />
          </div>
        ) : (
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-500 dark:bg-slate-800 dark:text-slate-400">
            Unassigned
          </span>
        ),
    },
    {
      header: "",
      className: "text-right",
      render: (row) => (
        <div className="flex items-center justify-end gap-1">
          <Button size="sm" variant="secondary" onClick={() => setOpenRowId(openRowId === row.id ? null : row.id)}>
            {openRowId === row.id ? "Close" : "Edit"}
          </Button>
          <RowMenu label={`More actions for ${row.email}`} items={[{ label: "Disconnect", danger: true, onSelect: () => setDisconnectTarget(row) }]} />
        </div>
      ),
    },
  ];

  return (
    <AppShell
      title="Email Puller"
      subtitle="Connect a mailbox, then press Edit to set its Tenant and Template."
      actions={<div className="flex gap-2"><Link to="/super-admin/mail-intake"><Button variant="secondary" className="whitespace-nowrap">Mail Intake & Forwarding</Button></Link><Button className="whitespace-nowrap" onClick={() => setConnectOpen(true)}>+ Connect mailbox</Button></div>}
    >
      <Card>
        <div className="flex flex-wrap items-end justify-between gap-3 px-5 py-4">
          <h2 className="font-semibold text-ink">Mailboxes ({mailboxes.length})</h2>
          <div className="w-72">
            <Input label="Search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Mailbox, tenant or template"
              trailingAdornment={<Search className="h-4 w-4 text-slate-400" />} />
          </div>
        </div>
        {loading && <p className="px-5 py-6 text-sm text-slate-500 dark:text-slate-400">Loading…</p>}
        {!loading && (
          <DataTable
            columns={columns}
            rows={shown}
            keyFor={(row) => row.id}
            renderExpanded={(row) =>
              openRowId === row.id ? (
                <div className="flex flex-col gap-4">
                  <div className="flex flex-wrap items-end gap-3">
                    <div className="w-64">
                      <Select label="Tenant" value={row.tenant_id ?? ""} disabled={busyRowId === row.id} onChange={(e) => void setTenant(row, e.target.value)}>
                        <option value="">Unassigned</option>
                        {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                      </Select>
                    </div>
                    <div className="w-72">
                      <Select label="Template" value={row.group_id ?? ""} disabled={busyRowId === row.id || !row.tenant_id} onChange={(e) => void setGroup(row, e.target.value)}>
                        <option value="">{row.tenant_id ? "Any (needs content to identify)" : "Pick a tenant first"}</option>
                        {(groupsByTenant.get(row.tenant_id ?? "") ?? []).map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                      </Select>
                    </div>
                    <p className="pb-2 text-xs text-slate-500">A change here is saved at once.</p>
                  </div>
                <ExceptionMails
                  mailbox={row}
                  onSaved={(updated) =>
                    setMailboxes((prev) => prev.map((m) => (m.id === updated.id ? updated : m)))
                  }
                />
                <ExbondDrawer
                  mailbox={row}
                  onSaved={(updated) =>
                    setMailboxes((prev) => prev.map((m) => (m.id === updated.id ? updated : m)))
                  }
                />
                </div>
              ) : null
            }
            emptyMessage={words ? "No mailbox matches this search." : "No mailbox connected yet - press + Connect mailbox to add one."}
          />
        )}
        {error && (
          <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
            {error}
          </p>
        )}
      </Card>

      <MailTableRunsCard />

      <HeldEmailsCard />

      <Modal open={connectOpen} onClose={() => setConnectOpen(false)} title="Connect mailbox">
        <form className="flex flex-col gap-4" onSubmit={handleConnect}>
          <Input
            label="Mailbox email"
            type="email"
            value={connectEmail}
            onChange={(e) => setConnectEmail(e.target.value)}
            placeholder="accounts@company.com"
            required
          />
          <Input
            label="App password"
            type="text"
            value={connectPassword}
            onChange={(e) => setConnectPassword(e.target.value)}
            placeholder="16-character app password"
            required
          />
          <p className="-mt-2 text-xs text-slate-400">
            Not the account password — a Google or Zoho app password, generated in that mailbox's own security settings.
          </p>
          <div className="flex gap-3 text-sm">
            <label className="flex items-center gap-1.5 text-slate-700 dark:text-slate-300">
              <input type="radio" name="connect_provider" checked={connectProvider === ""} onChange={() => setConnectProvider("")} />
              Auto-detect
            </label>
            {(["gmail", "zoho"] as const).map((p) => (
              <label key={p} className="flex items-center gap-1.5 text-slate-700 dark:text-slate-300">
                <input type="radio" name="connect_provider" checked={connectProvider === p} onChange={() => setConnectProvider(p)} />
                {p === "gmail" ? "Google" : "Zoho"}
              </label>
            ))}
          </div>
          {connectError && <Alert>{connectError}</Alert>}
          <Button type="submit" isLoading={connecting} className="mt-1">
            Connect
          </Button>
        </form>
      </Modal>

      <Modal open={!!disconnectTarget} onClose={() => setDisconnectTarget(null)} title="Disconnect mailbox?">
        <div className="flex flex-col gap-4">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {disconnectTarget?.email} will stop being polled, and any Tenant/Template
            assignment on it is lost. This does not affect jobs already created.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setDisconnectTarget(null)} disabled={disconnecting}>
              Cancel
            </Button>
            <Button variant="danger" onClick={confirmDisconnect} isLoading={disconnecting}>
              Disconnect
            </Button>
          </div>
        </div>
      </Modal>
    </AppShell>
  );
}
