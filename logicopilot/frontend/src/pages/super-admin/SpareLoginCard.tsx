import { useCallback, useEffect, useState, type FormEvent } from "react";
import axios from "axios";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { Input } from "../../components/ui/Input";
import { Toggle } from "../../components/ui/Toggle";
import { Alert } from "../../components/ui/Alert";
import { Pill } from "../../components/ui/StatusBadge";
import * as api from "../../api/erpSpareLogin";
import type { SpareLogin } from "../../api/erpSpareLogin";
import { formatDateTime } from "../../utils/dateTime";

const message = (err: unknown, fallback: string) =>
  axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : fallback;

export function SpareLoginPill({ login }: { login: SpareLogin | null }) {
  if (!login) return null;
  if (login.reads_with === "branch") return <Pill tone="slate">Not used</Pill>;
  if (login.source === "none") return <Pill tone="amber">Not set</Pill>;
  const s = login.check.status;
  if (s === "requested" || s === "running") return <Pill tone="brand">Checking…</Pill>;
  if (s === "ok") return <Pill tone="emerald">Works</Pill>;
  if (s === "failed") return <Pill tone="rose">Can't log in</Pill>;
  return <Pill tone="slate">Not checked</Pill>;
}

/** Cargora's own ERP user that only reads: the ERP job list and job data downloads. One for the platform. */
export function SpareLoginCard({ onChange }: { onChange?: (l: SpareLogin) => void }) {
  const [login, setLogin] = useState<SpareLogin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [branch, setBranch] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const show = useCallback((l: SpareLogin) => { setLogin(l); onChange?.(l); }, [onChange]);
  const load = useCallback(async () => {
    try {
      show(await api.getSpareLogin());
      setError(null);
    } catch (err) {
      setError(message(err, "Could not load the spare login."));
    }
  }, [show]);

  const busy = login?.check.status === "requested" || login?.check.status === "running";
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(load, 4000);
    return () => window.clearInterval(t);
  }, [busy, load]);

  function edit() {
    setUrl(login?.url ?? "");
    setUsername(login?.username ?? "");
    setBranch(login?.branch ?? "");
    setPassword("");
    setFormError(null);
    setOpen(true);
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError(null);
    try {
      show(await api.saveSpareLogin({ url: url.trim(), username: username.trim(), branch: branch.trim(), password }));
      setPassword("");
      setOpen(false);
    } catch (err) {
      setFormError(message(err, "Could not save."));
    } finally {
      setSaving(false);
    }
  }

  async function check() {
    try {
      show(await api.checkSpareLogin());
      setError(null);
    } catch (err) {
      setError(message(err, "Could not check."));
    }
  }

  async function switchReads() {
    try {
      show(await api.setReadsWith(login?.reads_with === "branch" ? "spare" : "branch"));
      setError(null);
    } catch (err) {
      setError(message(err, "Could not change it."));
    }
  }

  // The saved password is kept only for the same address and user ID.
  const keeps = login?.source === "saved" && login.has_password && url.trim() === login.url && username.trim() === login.username;

  return (
    <Card>
      <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4">
        <div>
          <h2 className="font-semibold text-ink">Spare login</h2>
          <p className="mt-0.5 max-w-3xl text-xs text-slate-500">
            Cargora's own ERP user that only reads: the daily ERP job list and job data downloads. It never enters or
            saves a job. Nobody else may log in as it. One login for all customers' reads.
          </p>
        </div>
        <Button size="sm" className="shrink-0" onClick={edit} disabled={!login}>{login?.source === "none" ? "Add login" : "Change login"}</Button>
      </div>
      {error && <div className="px-5 pt-4"><Alert>{error}</Alert></div>}
      {login && (
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-5 py-3.5">
          <div>
            <p className="text-sm font-medium text-ink">Read with the branch logins instead</p>
            <p className="mt-0.5 max-w-3xl text-xs text-slate-500">
              The ERP job list and the quotation reads run on the branch logins that are already on, only while no ERP
              entry is running there. The spare login is then not used for them.
            </p>
          </div>
          <Toggle checked={login.reads_with === "branch"} onChange={switchReads} label="Read with the branch logins instead" />
        </div>
      )}
      {login?.source === "none" && <p className="px-5 py-4 text-sm text-slate-500">Nothing saved here yet. Until then the ERP server uses its own settings, if it has any.</p>}
      {login && login.source !== "none" && (
        <div className="flex items-center justify-between gap-4 px-5 py-3.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium text-ink">{login.username}</span>
              <SpareLoginPill login={login} />
            </div>
            <p className="mt-0.5 break-all text-xs text-slate-500">
              {login.url} · Branch: {login.branch || "the one the ERP shows first"}
            </p>
            <p className="text-xs text-slate-500">
              {login.source === "saved"
                ? `Changed by ${login.changed_by || "—"}${login.changed_at ? `, ${formatDateTime(login.changed_at)}` : ""}`
                : "From the server's settings. Change login saves it here instead."}
              {login.check.at && !busy ? ` · Last check: ${formatDateTime(login.check.at)}` : ""}
            </p>
            {login.check.status === "failed" && login.check.note && <p className="text-xs text-rose-600">{login.check.note}</p>}
          </div>
          <Button size="sm" variant="secondary" className="shrink-0" onClick={check} disabled={busy}>{busy ? "Checking…" : "Check now"}</Button>
        </div>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title="Spare login" maxWidth="max-w-lg">
        <form className="flex flex-col gap-4" onSubmit={save}>
          <Input label="ERP login page address" type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" required />
          <div className="grid grid-cols-2 gap-3">
            <Input label="ERP user ID" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" required />
            <Input label="ERP password" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
              placeholder={keeps ? "leave blank to keep" : ""} autoComplete="new-password" required={!keeps} />
          </div>
          <Input label="Branch (optional)" value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="the one the ERP shows first if empty" />
          <p className="text-xs text-slate-500">Saving logs in once to check it, then logs out. The password is kept encrypted and never shown again.</p>
          {formError && <Alert>{formError}</Alert>}
          <Button type="submit" isLoading={saving}>Save and check</Button>
        </form>
      </Modal>
    </Card>
  );
}
