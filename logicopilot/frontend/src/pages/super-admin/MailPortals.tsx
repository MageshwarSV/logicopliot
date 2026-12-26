import { useCallback, useEffect, useState, type FormEvent } from "react";
import axios from "axios";
import { Globe, KeyRound, LogIn, Pencil, Plus, RefreshCw, Send, Trash2 } from "lucide-react";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/portalIntake";
import type { IntakeDestination } from "../../api/mailIntake";
import type { Tenant } from "../../types/tenant";

/** Super Admin > Mail intake > Portals (26 Dec 2026): customers that put their pre-alerts on their own web portal.
 *  Cargora fills the saved user and password; a person types the picture code and the mailed code here. New requests
 *  then become pre-alert mails in the chosen Cargora mailbox. Backend: app/core/portal_intake.py. */

const EVERY = [1, 3, 5, 10, 15, 30, 60];
const TRANSPORT = { S: "Sea Import", A: "Air Import" } as const;
const MODE: Record<api.PortalMode, string> = { watch: "Watch only", on: "On", paused: "Off" };
const DECISION: Record<api.ShipmentDecision, { label: string; tone: Tone }> = {
  sent: { label: "Sent", tone: "emerald" }, watch: { label: "Would send", tone: "amber" }, queued: { label: "Sending", tone: "brand" },
  no_files: { label: "No files yet", tone: "amber" }, by_hand: { label: "Done by hand", tone: "slate" },
  old: { label: "Too old", tone: "slate" }, error: { label: "Failed", tone: "rose" },
};

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "—");
const toLocal = (iso: string) => { const d = new Date(iso); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, "");
  }
  return "The request failed.";
}

function statusPill(p: api.Portal) {
  if (p.mode === "paused") return <Pill tone="slate">Off</Pill>;
  if (p.status === "live") return <Pill tone="emerald">Logged in</Pill>;
  return p.status === "logging_in" ? <Pill tone="brand">Logging in</Pill> : <Pill tone="rose">Login needed</Pill>;
}

const EMPTY = { name: "", url: "", username: "", password: "", custom_house: "", transport: "S" as "S" | "A",
  destination_mailbox_id: "", check_every_minutes: "5", start_from: "" };

export function MailPortals({ tenants, destinations, initialTenantId }: {
  tenants: Tenant[]; destinations: IntakeDestination[]; initialTenantId: string;
}) {
  const [portals, setPortals] = useState<api.Portal[] | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [shipments, setShipments] = useState<api.PortalShipment[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<"new" | "edit" | null>(null);
  const [tenantId, setTenantId] = useState(initialTenantId);
  const [form, setForm] = useState(EMPTY);
  const [answer, setAnswer] = useState("");
  const [removing, setRemoving] = useState(false);

  const selected = portals?.find((p) => p.id === selectedId) ?? portals?.[0] ?? null;
  const id = selected?.id ?? null;
  // A login under way, or a check about to run (just logged in, or Send pressed).
  const soon = !!selected && (!!selected.login_step || (selected.status === "live" && selected.mode !== "paused" && !selected.last_check_at));

  const load = useCallback(async () => {
    try { setPortals(await api.listPortals()); } catch (e) { setError(errText(e)); setPortals((p) => p ?? []); }
  }, []);

  useEffect(() => { void load(); }, [load]);
  // Look often while something is about to change, otherwise every 15 seconds.
  useEffect(() => {
    const t = window.setInterval(() => void load(), soon ? 2000 : 15000);
    return () => window.clearInterval(t);
  }, [load, soon]);
  useEffect(() => {
    let gone = false;
    if (!id) { setShipments([]); return; }
    api.listShipments(id).then((r) => { if (!gone) setShipments(r); }).catch(() => undefined);
    return () => { gone = true; };
  }, [id, selected?.last_check_at]);
  useEffect(() => { setAnswer(""); }, [id, selected?.login_step, selected?.captcha_png]);

  async function run(key: string, fn: () => Promise<unknown>, onError: (m: string) => void = setError): Promise<boolean> {
    setBusy(key); setError(null); setFormError(null);
    try { await fn(); await load(); return true; } catch (e) { onError(errText(e)); return false; } finally { setBusy(null); }
  }

  function openForm(p: api.Portal | null) {
    setFormError(null);
    setTenantId(p?.tenant_id ?? initialTenantId);
    setForm(p ? { name: p.name, url: p.url, username: p.username, password: "", custom_house: p.custom_house, transport: p.transport,
      destination_mailbox_id: p.destination_mailbox_id, check_every_minutes: String(p.check_every_minutes), start_from: toLocal(p.start_from) }
      : { ...EMPTY, start_from: toLocal(new Date().toISOString()) });
    setEditing(p ? "edit" : "new");
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    const { password, ...rest } = form;
    const body = { ...rest, check_every_minutes: Number(form.check_every_minutes), start_from: new Date(form.start_from).toISOString(),
      ...(password ? { password } : {}) };
    const ok = await run("save", async () => {
      if (editing === "edit" && selected) await api.changePortal(selected.id, body);
      else setSelectedId((await api.addPortal({ ...body, tenant_id: tenantId })).id);
    }, setFormError);
    if (ok) setEditing(null);
  }

  const boxes = destinations.filter((d) => d.tenant_id === tenantId && d.shipment_type === TRANSPORT[form.transport]);
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const columns: Column<api.PortalShipment>[] = [
    { header: "Request", render: (s) => <div><p className="font-medium text-slate-800">{s.request_no}</p><p className="text-xs text-slate-500">{when(s.applied_at)}</p></div> },
    { header: "HBL", render: (s) => s.house_bill || "—" },
    { header: "Supplier", render: (s) => s.supplier || "—" },
    { header: "Files", render: (s) => (s.files.length ? <span title={s.files.join("\n")}>{s.files.length}</span> : "—") },
    { header: "Result", render: (s) => (
      <div><Pill tone={DECISION[s.decision].tone}>{DECISION[s.decision].label}</Pill>
        {(s.note || s.sent_at) && <p className="mt-1 text-xs text-slate-500">{s.decision === "sent" ? when(s.sent_at) : s.note}</p>}</div>) },
    { header: "", render: (s) => (selected && ["watch", "by_hand", "error", "no_files"].includes(s.decision) ? (
      <Button size="sm" variant="secondary" isLoading={busy === s.id} disabled={selected.status !== "live"}
        onClick={() => void run(s.id, async () => { await api.sendShipment(selected.id, s.id); setShipments(await api.listShipments(selected.id)); })}>
        <Send className="h-3.5 w-3.5" /> Send
      </Button>) : null) },
  ];

  return (
    <div className="space-y-5">
      {error && <Alert>{error}</Alert>}
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <SectionHeading icon={<Globe />} title="Customer portals" />
            <p className="text-sm text-slate-600">For a customer that puts pre-alerts on its own portal. New ones are sent to a Cargora mailbox, which makes the job.</p>
          </div>
          <Button onClick={() => openForm(null)} disabled={!tenants.length}><Plus className="h-4 w-4" /> Add portal</Button>
        </div>
        {portals === null ? <p className="text-sm text-slate-500">Loading…</p> : portals.length === 0 ? (
          <EmptyState icon={<Globe />} title="No portal yet" text="Add the portal's address, user and password." />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {portals.map((p) => (
              <button key={p.id} type="button" onClick={() => setSelectedId(p.id)} aria-pressed={p.id === id}
                className={`rounded-xl border p-4 text-left ${p.id === id ? "border-brand-500 bg-brand-50" : "border-slate-200 hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-2"><span className="font-semibold text-slate-800">{p.name}</span>{statusPill(p)}</div>
                <p className="mt-1 text-sm text-slate-600">{p.tenant_name} · {TRANSPORT[p.transport]} · {p.custom_house}</p>
                <p className="mt-1 text-xs text-slate-500">{MODE[p.mode]} · last check {when(p.last_check_at)}</p>
              </button>))}
          </div>)}
      </Card>

      {selected && (
        <Card className="p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2"><h3 className="text-lg font-semibold text-slate-800">{selected.name}</h3>{statusPill(selected)}</div>
              <p className="mt-1 text-sm text-slate-600">
                Sends to {selected.destination_email ?? "—"} · every {selected.check_every_minutes} min · from {when(selected.start_from)}
              </p>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <div className="w-40">
                <Select label="Mode" value={selected.mode} disabled={busy === "mode"}
                  onChange={(e) => { const mode = e.target.value as api.PortalMode; void run("mode", () => api.changePortal(selected.id, { mode })); }}>
                  {(Object.keys(MODE) as api.PortalMode[]).map((m) => <option key={m} value={m}>{MODE[m]}</option>)}
                </Select>
              </div>
              <Button variant="secondary" onClick={() => openForm(selected)}><Pencil className="h-4 w-4" /> Edit</Button>
              <Button variant="secondary" onClick={() => setRemoving(true)}><Trash2 className="h-4 w-4" /> Remove</Button>
              {!selected.login_step && selected.mode !== "paused" && (
                <Button variant={selected.status === "live" ? "secondary" : "primary"} isLoading={busy === "login"}
                  onClick={() => void run("login", () => api.startLogin(selected.id))}>
                  <LogIn className="h-4 w-4" /> {selected.status === "live" ? "Log in again" : "Log in"}
                </Button>)}
            </div>
          </div>

          {selected.last_error && <div className="mt-4"><Alert>Last check failed: {selected.last_error}</Alert></div>}
          {!selected.login_step && selected.status === "login_needed" && selected.mode !== "paused" && selected.status_note && (
            <InfoNote className="mt-4">{selected.status_note}</InfoNote>)}
          {selected.mode === "watch" && selected.status === "live" && (
            <InfoNote className="mt-4">Watch only: new ones are listed below and nothing is sent. Send sends that one.</InfoNote>)}

          {selected.login_step && (
            <form className="mt-4 rounded-xl border border-brand-200 bg-brand-50 p-4"
              onSubmit={(e) => { e.preventDefault(); void run("answer", () => api.answerLogin(selected.id, answer.trim())); }}>
              <SectionHeading icon={<KeyRound />} title={selected.login_step === "code" ? "Code from the mail" : "Code from the picture"} />
              <p className="mb-3 text-sm text-slate-600">{selected.answer_waiting ? "Checking the code…" : selected.status_note}</p>
              <div className="flex flex-wrap items-end gap-3">
                {selected.login_step === "captcha" && selected.captcha_png && (
                  <img src={`data:image/png;base64,${selected.captcha_png}`} alt="The portal's code" className="h-14 rounded-lg border border-slate-200 bg-white" />)}
                {selected.login_step !== "start" && (<>
                  <div className="w-44">
                    <Input label="Code" value={answer} onChange={(e) => setAnswer(e.target.value)} autoFocus autoComplete="off" maxLength={20}
                      disabled={selected.answer_waiting} />
                  </div>
                  <Button type="submit" isLoading={busy === "answer" || selected.answer_waiting} disabled={!answer.trim()}>Continue</Button>
                  {selected.login_step === "captcha" && (
                    <Button type="button" variant="secondary" disabled={selected.answer_waiting}
                      onClick={() => void run("login", () => api.startLogin(selected.id))}><RefreshCw className="h-4 w-4" /> New picture</Button>)}
                </>)}
                <Button type="button" variant="secondary" onClick={() => void run("cancel", () => api.cancelLogin(selected.id))}>Stop</Button>
              </div>
            </form>)}

          <div className="mt-5">
            <DataTable columns={columns} rows={shipments} keyFor={(s) => s.id}
              emptyMessage={selected.status !== "live" ? "Log in to start checking." : selected.last_check_at ? "Nothing new since the start time." : "Checking…"} />
          </div>
        </Card>)}

      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing === "edit" ? "Edit portal" : "Add portal"} maxWidth="max-w-2xl">
        <form onSubmit={(e) => void save(e)} className="space-y-4">
          {formError && <Alert>{formError}</Alert>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Select label="Customer" value={tenantId} disabled={editing === "edit"} required
              onChange={(e) => { setTenantId(e.target.value); setForm((f) => ({ ...f, destination_mailbox_id: "" })); }}>
              <option value="">Choose</option>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
            <Input label="Name" value={form.name} onChange={set("name")} required maxLength={255} placeholder="Foxconn" />
            <div className="sm:col-span-2">
              <Input label="Login page address" type="url" value={form.url} onChange={set("url")} required placeholder="https://…" />
            </div>
            <Input label="User ID" value={form.username} onChange={set("username")} required autoComplete="off" />
            <Input label="Password" type="password" value={form.password} onChange={set("password")} required={editing === "new"}
              autoComplete="new-password" placeholder={editing === "edit" ? "Unchanged" : ""} />
            <Select label="Shipment type" value={form.transport}
              onChange={(e) => setForm((f) => ({ ...f, transport: e.target.value as "S" | "A", destination_mailbox_id: "" }))}>
              <option value="S">Sea Import</option>
              <option value="A">Air Import</option>
            </Select>
            <Input label="Custom house" value={form.custom_house} onChange={set("custom_house")} required placeholder="INMAA1" />
            <Select label="Send to Cargora mailbox" value={form.destination_mailbox_id} onChange={set("destination_mailbox_id")} required>
              <option value="">{boxes.length ? "Choose" : `No ${TRANSPORT[form.transport]} mailbox`}</option>
              {boxes.map((b) => <option key={b.id} value={b.id}>{b.email}{b.group_name ? ` (${b.group_name})` : ""}</option>)}
            </Select>
            <Select label="Check every" value={form.check_every_minutes} onChange={set("check_every_minutes")}>
              {EVERY.map((m) => <option key={m} value={m}>{m} {m === 1 ? "minute" : "minutes"}</option>)}
            </Select>
            <Input label="Start from (date and time)" type="datetime-local" value={form.start_from} onChange={set("start_from")} required />
          </div>
          <p className="text-xs text-slate-500">A new portal starts in Watch only. Nothing from before the start time is ever taken.</p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
            <Button type="submit" isLoading={busy === "save"}>Save</Button>
          </div>
        </form>
      </Modal>

      <Modal open={removing && !!selected} onClose={() => setRemoving(false)} title="Remove portal">
        <p className="text-sm text-slate-600">Remove {selected?.name}, its login and its list? Jobs already made stay.</p>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setRemoving(false)}>Cancel</Button>
          <Button variant="danger" isLoading={busy === "remove"}
            onClick={() => void run("remove", async () => { if (selected) await api.removePortal(selected.id); setSelectedId(null); setRemoving(false); })}>Remove</Button>
        </div>
      </Modal>
    </div>
  );
}
