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
import { formatDayMonYy, formatTime } from "../../utils/dateTime";

/** Super Admin > Mail intake > Portals (26 Dec 2026): customers that put their pre-alerts on their own web portal.
 *  Cargora fills the saved user and password; a person types the picture code and the mailed code here. New requests
 *  then become pre-alert mails in the chosen Cargora mailbox. Backend: app/core/portal_intake.py. */

const EVERY = [1, 3, 5, 10, 15, 30, 60];
const MODE: Record<api.PortalMode, string> = { watch: "Watch only", on: "On", paused: "Off" };
const DECISION: Record<api.ShipmentDecision, { label: string; tone: Tone }> = {
  sent: { label: "Sent", tone: "emerald" }, watch: { label: "Would send", tone: "amber" }, queued: { label: "Sending", tone: "brand" },
  no_files: { label: "No files yet", tone: "amber" }, by_hand: { label: "Done by hand", tone: "slate" },
  old: { label: "Too old", tone: "slate" }, error: { label: "Failed", tone: "rose" },
};

/** "28 Dec 26, 02:46 PM" */
const when = (iso: string | null) => (iso ? `${formatDayMonYy(iso)}, ${formatTime(iso)}` : "—");
type Show = "all" | "sent" | "not_sent";
const SHOW: Record<Show, string> = { all: "All", sent: "Sent", not_sent: "Not sent" };
const shownIn = (s: api.PortalShipment, show: Show) => show === "all" || (s.decision === "sent") === (show === "sent");
const toLocal = (iso: string) => { const d = new Date(iso); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, "");
  }
  return "The request failed.";
}

const allOff = (p: api.Portal) => p.routes.every((r) => r.mode === "paused");

function statusPill(p: api.Portal) {
  if (allOff(p)) return <Pill tone="slate">Off</Pill>;
  if (p.status === "live") return <Pill tone="emerald">Logged in</Pill>;
  return p.status === "logging_in" ? <Pill tone="brand">Logging in</Pill> : <Pill tone="rose">Login needed</Pill>;
}

type FormRoute = { key: string; id?: string; shipment_type: api.PortalShipmentType; custom_house: string; destination_mailbox_id: string; start_from: string };
const EMPTY = { name: "", url: "", username: "", password: "", check_every_minutes: "5", code_email: "", code_app_password: "" };
let nextKey = 0;
const newRoute = (type: api.PortalShipmentType): FormRoute =>
  ({ key: `new-${nextKey++}`, shipment_type: type, custom_house: "", destination_mailbox_id: "", start_from: toLocal(new Date().toISOString()) });

export function MailPortals({ tenants, destinations, initialTenantId }: {
  tenants: Tenant[]; destinations: IntakeDestination[]; initialTenantId: string;
}) {
  const [portals, setPortals] = useState<api.Portal[] | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [shipments, setShipments] = useState<api.PortalShipment[]>([]);
  const [show, setShow] = useState<Show>("all");
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<"new" | "edit" | null>(null);
  const [tenantId, setTenantId] = useState(initialTenantId);
  const [form, setForm] = useState(EMPTY);
  const [routes, setRoutes] = useState<FormRoute[]>([]);
  const [answer, setAnswer] = useState("");
  const [removing, setRemoving] = useState(false);

  const selected = portals?.find((p) => p.id === selectedId) ?? portals?.[0] ?? null;
  const id = selected?.id ?? null;
  // A login under way, or a check about to run (just logged in, or Send pressed).
  const soon = !!selected && (!!selected.login_step || (selected.status === "live" && !allOff(selected) && !selected.last_check_at));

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
    setForm(p ? { name: p.name, url: p.url, username: p.username, password: "", check_every_minutes: String(p.check_every_minutes),
      code_email: p.code_email, code_app_password: "" } : EMPTY);
    setRoutes(p ? p.routes.map((r) => ({ key: r.id, id: r.id, shipment_type: r.shipment_type, custom_house: r.custom_house,
      destination_mailbox_id: r.destination_mailbox_id, start_from: toLocal(r.start_from) })) : [newRoute("Sea Import")]);
    setEditing(p ? "edit" : "new");
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    const { password, code_app_password, ...rest } = form;
    const body = { ...rest, check_every_minutes: Number(form.check_every_minutes),
      routes: routes.map(({ key: _key, ...r }) => ({ ...r, start_from: new Date(r.start_from).toISOString() })),
      ...(password ? { password } : {}), ...(code_app_password ? { code_app_password } : {}) };
    const ok = await run("save", async () => {
      if (editing === "edit" && selected) await api.changePortal(selected.id, body);
      else setSelectedId((await api.addPortal({ ...body, tenant_id: tenantId })).id);
    }, setFormError);
    if (ok) setEditing(null);
  }

  const boxesFor = (type: string) => destinations.filter((d) => d.tenant_id === tenantId && d.shipment_type === type);
  const setRoute = (key: string, change: Partial<FormRoute>) => setRoutes((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)));
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const columns: Column<api.PortalShipment>[] = [
    { header: "Request / HBL", render: (s) => (
      <div><p className="font-medium text-slate-800">{s.house_bill || "No HBL"}</p>
        <p className="text-xs text-slate-500">{s.request_no}{selected && selected.routes.length > 1 && ` · ${s.shipment_type} ${s.custom_house}`}</p></div>) },
    { header: "Supplier / buyer", className: "min-w-[14rem] !whitespace-normal", render: (s) => s.supplier || "—" },
    { header: "On the portal", render: (s) => (s.applied_at ? <div><p>{formatDayMonYy(s.applied_at)}</p><p className="text-xs text-slate-500">{formatTime(s.applied_at)}</p></div> : "—") },
    { header: "Files", render: (s) => (s.files.length ? <span title={s.files.join("\n")}>{s.files.length}</span> : "—") },
    { header: "Result", className: "!whitespace-normal", render: (s) => (
      <div className="min-w-[10rem]"><Pill tone={DECISION[s.decision].tone}>{DECISION[s.decision].label}</Pill>
        {(s.note || s.sent_at) && <p className="mt-1 text-xs text-slate-500">{s.decision === "sent" ? when(s.sent_at) : s.note}</p>}
        {selected && ["watch", "by_hand", "error", "no_files"].includes(s.decision) && (
          <Button className="mt-2" size="sm" variant="secondary" isLoading={busy === s.id} disabled={selected.status !== "live"}
            onClick={() => void run(s.id, async () => { await api.sendShipment(selected.id, s.id); setShipments(await api.listShipments(selected.id)); })}>
            <Send className="h-3.5 w-3.5" /> Send
          </Button>)}</div>) },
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
                <p className="mt-1 text-sm text-slate-600">{p.tenant_name} · {[...new Set(p.routes.map((r) => r.shipment_type))].join(", ")}</p>
                <p className="mt-1 text-xs text-slate-500">Last check {when(p.last_check_at)}</p>
              </button>))}
          </div>)}
      </Card>

      {selected && (
        <Card className="p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2"><h3 className="text-lg font-semibold text-slate-800">{selected.name}</h3>{statusPill(selected)}</div>
              <p className="mt-1 text-sm text-slate-600">
                Checked every {selected.check_every_minutes} min · last check {when(selected.last_check_at)}{selected.code_email && ` · login code from ${selected.code_email}`}
              </p>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <Button variant="secondary" onClick={() => openForm(selected)}><Pencil className="h-4 w-4" /> Edit</Button>
              <Button variant="secondary" onClick={() => setRemoving(true)}><Trash2 className="h-4 w-4" /> Remove</Button>
              {!selected.login_step && !allOff(selected) && (
                <Button variant={selected.status === "live" ? "secondary" : "primary"} isLoading={busy === "login"}
                  onClick={() => void run("login", () => api.startLogin(selected.id))}>
                  <LogIn className="h-4 w-4" /> {selected.status === "live" ? "Log in again" : "Log in"}
                </Button>)}
            </div>
          </div>

          {selected.last_error && <div className="mt-4"><Alert>Last check failed: {selected.last_error}</Alert></div>}
          {!selected.login_step && selected.status === "login_needed" && !allOff(selected) && selected.status_note && (
            <InfoNote className="mt-4">{selected.status_note}</InfoNote>)}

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
                  <Button type="button" variant="secondary" disabled={selected.answer_waiting}
                    onClick={() => void run("login", () => api.startLogin(selected.id))}><RefreshCw className="h-4 w-4" /> {selected.login_step === "code" ? "Start again" : "New picture"}</Button>
                </>)}
                <Button type="button" variant="secondary" onClick={() => void run("cancel", () => api.cancelLogin(selected.id))}>Stop</Button>
              </div>
            </form>)}

          <div className="mt-5 space-y-3">
            {selected.routes.length === 0 && <p className="text-sm text-slate-500">No shipment type yet. Press Edit to add one.</p>}
            {selected.routes.map((r) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4">
                <div>
                  <p className="font-semibold text-slate-800">{r.shipment_type} <span className="text-sm font-normal text-slate-500">{r.custom_house}</span></p>
                  <p className="mt-1 text-sm text-slate-600">Sends to {r.destination_email ?? "—"}</p>
                  <p className="text-sm text-slate-600">Takes requests from {when(r.start_from)}</p>
                  {r.mode === "watch" && <p className="mt-1 text-xs text-slate-500">New ones are listed below and nothing is sent. Send sends that one.</p>}
                </div>
                <div className="w-40">
                  <Select label="Mode" id={`mode-${r.id}`} value={r.mode} disabled={busy === r.id}
                    onChange={(e) => { const mode = e.target.value as api.PortalMode; void run(r.id, () => api.setRouteMode(selected.id, r.id, mode)); }}>
                    {(Object.keys(MODE) as api.PortalMode[]).map((m) => <option key={m} value={m}>{MODE[m]}</option>)}
                  </Select>
                </div>
              </div>))}
            {selected.routes.some((r) => r.shipment_type.endsWith("Export") && r.mode !== "paused") && (
              <InfoNote>Export: this portal may not show which ones your team has already done. Check before you press Send or switch it On.</InfoNote>)}
          </div>

          <div className="mt-5">
            {shipments.length > 0 && (
              <div className="mb-3 flex flex-wrap gap-2">
                {(Object.keys(SHOW) as Show[]).map((k) => (
                  <button key={k} type="button" aria-pressed={show === k} onClick={() => setShow(k)}
                    className={`rounded-lg border px-3 py-1.5 text-sm ${show === k ? "border-brand-500 bg-brand-50 font-medium text-brand-700" : "border-slate-200 text-slate-600 hover:bg-slate-50"}`}>
                    {SHOW[k]} {shipments.filter((s) => shownIn(s, k)).length}
                  </button>))}
              </div>)}
            <DataTable columns={columns} rows={shipments.filter((s) => shownIn(s, show))} keyFor={(s) => s.id}
              emptyMessage={shipments.length ? `${SHOW[show]}: none.` : selected.status !== "live" ? "Log in to start checking." : selected.last_check_at ? "Nothing new since the start time." : "Checking…"} />
          </div>
        </Card>)}

      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing === "edit" ? "Edit portal" : "Add portal"} maxWidth="max-w-2xl">
        <form onSubmit={(e) => void save(e)} className="space-y-4">
          {formError && <Alert>{formError}</Alert>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Select label="Customer" value={tenantId} disabled={editing === "edit"} required
              onChange={(e) => { setTenantId(e.target.value); setRoutes((all) => all.map((r) => ({ ...r, destination_mailbox_id: "" }))); }}>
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
            <Select label="Check every" value={form.check_every_minutes} onChange={set("check_every_minutes")}>
              {EVERY.map((m) => <option key={m} value={m}>{m} {m === 1 ? "minute" : "minutes"}</option>)}
            </Select>
          </div>
          <div className="space-y-3">
            <h4 className="text-sm font-semibold text-slate-800">Login code from mail (optional)</h4>
            <p className="text-xs text-slate-500">The Google or Zoho mailbox that gets the portal's login code. Cargora reads the code there and fills it in. Someone still types the code from the picture.</p>
            <div className="grid gap-4 sm:grid-cols-2">
              <Input label="Mailbox that gets the code" type="email" value={form.code_email} onChange={set("code_email")} autoComplete="off" placeholder="name@company.com" />
              <Input label="App password" type="password" value={form.code_app_password} onChange={set("code_app_password")} autoComplete="new-password"
                required={!!form.code_email && form.code_email !== (editing === "edit" ? selected?.code_email : "")}
                placeholder={editing === "edit" && selected?.code_email ? "Unchanged" : ""} />
            </div>
          </div>
          <div className="space-y-3">
            <h4 className="text-sm font-semibold text-slate-800">Shipment types to take</h4>
            {routes.map((r) => {
              const boxes = boxesFor(r.shipment_type);
              return (
                <div key={r.key} className="rounded-xl border border-slate-200 p-4">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Select label="Shipment type" id={`type-${r.key}`} value={r.shipment_type}
                      onChange={(e) => setRoute(r.key, { shipment_type: e.target.value as api.PortalShipmentType, destination_mailbox_id: "" })}>
                      {api.SHIPMENT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                    </Select>
                    <Input label="Custom house" id={`house-${r.key}`} value={r.custom_house} required maxLength={20} placeholder={r.shipment_type.startsWith("Air") ? "INMAA4" : "INMAA1"}
                      onChange={(e) => setRoute(r.key, { custom_house: e.target.value })} />
                    <Select label="Send to Cargora mailbox" id={`box-${r.key}`} value={r.destination_mailbox_id} required
                      onChange={(e) => setRoute(r.key, { destination_mailbox_id: e.target.value })}>
                      <option value="">{boxes.length ? "Choose" : `No ${r.shipment_type} mailbox`}</option>
                      {boxes.map((b) => <option key={b.id} value={b.id}>{b.email}{b.group_name ? ` (${b.group_name})` : ""}</option>)}
                    </Select>
                    <Input label="Start from (date and time)" id={`from-${r.key}`} type="datetime-local" value={r.start_from} required
                      onChange={(e) => setRoute(r.key, { start_from: e.target.value })} />
                  </div>
                  {routes.length > 1 && (
                    <div className="mt-3 flex justify-end">
                      <Button type="button" size="sm" variant="secondary" onClick={() => setRoutes((all) => all.filter((x) => x.key !== r.key))}>
                        <Trash2 className="h-3.5 w-3.5" /> Remove
                      </Button>
                    </div>)}
                </div>);
            })}
            <Button type="button" variant="secondary" onClick={() => setRoutes((all) => [...all,
              newRoute(api.SHIPMENT_TYPES.find((t) => !all.some((r) => r.shipment_type === t)) ?? "Sea Import")])}>
              <Plus className="h-4 w-4" /> Add shipment type
            </Button>
          </div>
          <p className="text-xs text-slate-500">A new shipment type starts in Watch only. Nothing from before the start time is ever taken.</p>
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
