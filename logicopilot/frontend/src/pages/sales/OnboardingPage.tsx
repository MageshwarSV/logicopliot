/** Onboarding: what a new customer needs before its first job, and how much is already in Cargora.
 * The check only reads Cargora - it changes nothing and does not open the customer's ERP. */
import { type FormEvent, useEffect, useState } from "react";
import { CheckCircle2, Circle, CircleDashed, HelpCircle, KeyRound, ListChecks, Plus, RefreshCw, Rocket } from "lucide-react";
import * as O from "../../api/salesOnboarding";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { EmptyState } from "../../components/ui/EmptyState";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { ErpPicker, ErrorText, Section, StreamPicker, apiError, istDateTime, useLoad, useSales } from "./crm";
import { LeadPickerModal } from "./modals";

const STATUS: Record<O.StepStatus, { label: string; tone: Tone; Icon: typeof Circle; color: string }> = {
  ready: { label: "Ready", tone: "emerald", Icon: CheckCircle2, color: "text-emerald-600" },
  missing: { label: "Missing", tone: "rose", Icon: Circle, color: "text-rose-500" },
  confirm: { label: "To confirm", tone: "amber", Icon: HelpCircle, color: "text-amber-600" },
  not_needed: { label: "Not needed", tone: "slate", Icon: CircleDashed, color: "text-slate-400" },
};

export function OnboardingPage() {
  const { data, error, setData } = useLoad(O.list);
  const [openId, setOpenId] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [login, setLogin] = useState(false);
  const [setup, setSetup] = useState(false);
  const [signing, setSigning] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const row = data?.rows.find((r) => r.id === openId) ?? data?.rows[0] ?? null;

  const put = (r: O.Onboarding) => setData((was) => was && { ...was, rows: was.rows.some((x) => x.id === r.id) ? was.rows.map((x) => (x.id === r.id ? r : x)) : [r, ...was.rows] });
  const act = async (f: () => Promise<O.Onboarding>) => {
    setBusy(true); setMsg(null);
    try { const r = await f(); put(r); setOpenId(r.id); } catch (e) { setMsg(apiError(e, "Could not save.")); } finally { setBusy(false); }
  };
  const add = <Button onClick={() => setPicking(true)}><Plus className="h-4 w-4" />Add customer</Button>;

  return (
    <div className="space-y-5">
      <ErrorText msg={error ?? msg} />
      {!data ? !error && <p className="text-sm text-slate-500">Loading…</p> : !row ? (
        <Card><EmptyState icon={<Rocket className="h-6 w-6" />} title="No customer is being set up" text="Add the lead that said yes. The page then shows what is ready and what is missing." action={add} /></Card>
      ) : (
        <>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="w-full max-w-sm">
              <Select label="Customer" value={row.id} onChange={(e) => setOpenId(e.target.value)}>
                {data.rows.map((r) => <option key={r.id} value={r.id}>{r.company} - {r.ready} of {r.total} ready</option>)}
              </Select>
            </div>
            {add}
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-3">
            <Section title="Customer details" icon={<Rocket />}>
              <div key={row.id} className="space-y-4">
                <fieldset disabled={row.read_only} className="min-w-0 space-y-4 disabled:opacity-60">
                <NdaDate key={`nda-${row.nda_signed_on}`} saved={row.nda_signed_on ?? ""} onSave={(v) => void act(() => O.edit(row.id, { nda_signed_on: v || null }))} />
                <ErpChoice row={row} onSave={(erp) => void act(() => O.edit(row.id, { erp }))} />
                <StreamPicker value={row.streams} onChange={(streams) => void act(() => O.edit(row.id, { streams }))} />
                </fieldset>
                <Select label="Cargora account" value={row.tenant_id ?? ""} disabled={busy} onChange={(e) => void act(() => O.edit(row.id, { tenant_id: e.target.value || null }))}>
                  <option value="">Not linked yet</option>
                  {data.tenants.map((t) => <option key={t.id} value={t.id}>{t.name}{t.live ? " (already live)" : ""}</option>)}
                </Select>
                {!row.tenant_id && !row.live_customer && <p className="text-sm text-slate-500">New customer: leave this and press Create account in the list.</p>}
                {row.read_only && <p className="text-sm font-medium text-amber-700">Live customer: for viewing only. Nothing can be changed from here. For a new customer pick "Not linked yet".</p>}
                {row.live_customer && <p className="text-sm font-medium text-amber-700">{row.live_customer} is already a live customer. A live customer cannot be created here.</p>}
                {!row.read_only && <div className="space-y-2 border-t border-slate-100 pt-4">
                  <p className="text-sm font-medium text-slate-700">ERP login</p>
                  <p className="break-all text-sm text-slate-500">{row.has_password ? <>{row.erp_username}<br />{row.erp_url}</> : row.nda_signed_on ? "Not saved yet." : "Enter the NDA date first."}</p>
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" disabled={!row.nda_signed_on || busy} onClick={() => setLogin(true)}><KeyRound className="h-4 w-4" />{row.has_password ? "Change login" : "Add login"}</Button>
                    {row.has_password && <Button size="sm" variant="ghost" disabled={busy} onClick={() => { if (window.confirm(`Remove the saved ERP login of ${row.company}?`)) void act(() => O.removeLogin(row.id)); }}>Remove</Button>}
                  </div>
                </div>}
              </div>
            </Section>
            <Section className="lg:col-span-2" icon={<ListChecks />} title={`${row.ready} of ${row.total} ready`}
              actions={<Button size="sm" isLoading={busy} onClick={() => void act(() => O.check(row.id))}>{!busy && <RefreshCw className="h-4 w-4" />}Check again</Button>}>
              <p className="mb-3 text-sm text-slate-500">
                The check reads Cargora only. It loads nothing and does not open the customer's ERP.
                {row.checked_at && <> Last checked {istDateTime(row.checked_at)}.</>}
              </p>
              <ul className="divide-y divide-slate-100">
                {row.steps.map((s) => {
                  const st = STATUS[s.status];
                  return (
                    <li key={s.key} className="flex items-start gap-3 py-3">
                      <st.Icon className={`mt-0.5 h-5 w-5 shrink-0 ${st.color}`} />
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-ink">{s.title}</p>
                        <p className="text-sm text-slate-600">{s.detail}{s.confirmed && ` - confirmed by ${s.confirmed.by}, ${istDateTime(s.confirmed.at)}`}</p>
                        {(s.status === "missing" || s.status === "confirm") && <p className="text-sm text-slate-500">{s.todo}</p>}
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-2">
                        <Pill tone={st.tone}>{st.label}</Pill>
                        {!row.read_only && (s.key === "nda" ? (
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => { if (s.status === "ready") void act(() => O.confirmStep(row.id, "nda", false)); else setSigning(true); }}>{s.status === "ready" ? "Undo" : "Signed"}</Button>
                        ) : s.can_confirm && s.status !== "missing" && (
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => void act(() => O.confirmStep(row.id, s.key, !s.confirmed))}>{s.confirmed ? "Undo" : "Confirm"}</Button>))}
                        {((s.key === "account" && !row.tenant_id && !row.live_customer) || (s.key === "templates" && row.tenant_id && !row.account_in_use && s.detail.startsWith("No template"))) && (
                          <Button size="sm" disabled={busy} onClick={() => setSetup(true)}>{s.key === "account" ? "Create account" : "Copy template"}</Button>)}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </Section>
          </div>
        </>
      )}
      {picking && <LeadPickerModal title="Which customer are we setting up?" onClose={() => setPicking(false)} onPick={(l) => { setPicking(false); void act(() => O.start(l.id)); }} />}
      {signing && row && <SignedModal row={row} onClose={() => setSigning(false)} onDone={(r) => { put(r); setSigning(false); }} />}
      {setup && row && <SetupModal row={row} onClose={() => setSetup(false)} onDone={(r, name) => {
        put(r); setSetup(false);
        if (r.tenant_id && name) setData((was) => was && { ...was, tenants: was.tenants.some((t) => t.id === r.tenant_id) ? was.tenants : [...was.tenants, { id: r.tenant_id!, name, live: false }] });
      }} />}
      {login && row && <LoginModal row={row} onClose={() => setLogin(false)} onDone={(r) => { put(r); setLogin(false); }} />}
    </div>
  );
}

/** Saves with its own button: a date typed by hand passes through half-typed years. */
const todayIst = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

/** Asks the day the NDA was signed: the button is often pressed days later, so nothing is filled in. */
function SignedModal({ row, onClose, onDone }: { row: O.Onboarding; onClose: () => void; onDone: (r: O.Onboarding) => void }) {
  const [on, setOn] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try { onDone(await O.confirmStep(row.id, "nda", true, on)); } catch (x) { setError(apiError(x, "Could not save.")); setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} dismissible={!busy} title={`NDA signed - ${row.company}`} maxWidth="max-w-md">
      <form onSubmit={(e) => void save(e)} className="space-y-4">
        <Input label="Which date was it signed?" type="date" required min="2024-01-01" max={todayIst()} value={on} onChange={(e) => setOn(e.target.value)} />
        <ErrorText msg={error} />
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
          <Button type="submit" isLoading={busy} disabled={!on}>Save as signed</Button>
        </div>
      </form>
    </Modal>
  );
}

function NdaDate({ saved, onSave }: { saved: string; onSave: (v: string) => void }) {
  const [v, setV] = useState(saved);
  return (
    <div className="space-y-2">
      <Input label="NDA signed on" type="date" min="2024-01-01" max={todayIst()} value={v} onChange={(e) => setV(e.target.value)} />
      {v !== saved && <Button size="sm" variant="secondary" onClick={() => onSave(v)}>Save date</Button>}
    </div>
  );
}

/** An ERP from the list saves when picked; a typed one with its own button, not on every letter. */
function ErpChoice({ row, onSave }: { row: O.Onboarding; onSave: (erp: string) => void }) {
  const { erps } = useSales();
  const [erp, setErp] = useState(row.erp);
  return (
    <div className="space-y-2">
      <ErpPicker label="ERP" value={erp} onChange={(v) => { setErp(v); if (erps.some((e) => e.name === v)) onSave(v); }} />
      {erp.trim() !== row.erp && !erps.some((e) => e.name === erp) && <Button size="sm" variant="secondary" onClick={() => onSave(erp.trim())}>Save ERP</Button>}
    </div>
  );
}

/** Creates the account (when none is linked) and copies a template for each shipment type that has none. */
function SetupModal({ row, onClose, onDone }: { row: O.Onboarding; onClose: () => void; onDone: (r: O.Onboarding, newName: string) => void }) {
  const [name, setName] = useState(row.company);
  const [sources, setSources] = useState<Record<string, O.Source[]> | null>(null);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    O.setupChoices(row.id).then((s) => { setSources(s); setPicked(Object.fromEntries(Object.entries(s).map(([k, v]) => [k, v[0]?.id ?? ""]))); })
      .catch((e) => setError(apiError(e, "Could not load the templates.")));
  }, [row.id]);
  const isNew = !row.tenant_id;
  const save = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try { onDone(await O.setUp(row.id, { name, templates: picked }), isNew ? name.trim() : ""); } catch (x) { setError(apiError(x, "Could not finish.")); setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} dismissible={!busy} title={isNew ? "Create Cargora account" : `Copy template - ${row.company}`} maxWidth="max-w-xl">
      <form onSubmit={(e) => void save(e)} className="space-y-4">
        {isNew && <Input label="Account name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />}
        {row.streams.length === 0 && <p className="text-sm text-amber-700">Tick the shipment types in Customer details first.</p>}
        {Object.entries(sources ?? {}).map(([stream, list]) => (
          <Select key={stream} label={`${stream} - copy from`} required value={picked[stream] ?? ""} onChange={(e) => setPicked({ ...picked, [stream]: e.target.value })}>
            {list.length === 0 && <option value="">No live template to copy</option>}
            {list.map((s) => <option key={s.id} value={s.id}>{s.customer}: {s.name} ({s.jobs} jobs in 90 days)</option>)}
          </Select>
        ))}
        <p className="text-sm text-slate-600">Only the setup is copied: fields, prompts, screen and ERP Excel headings. The other customer's fixed values, parties, products, sample documents and logins are left out. The copy is not live until you make it live.</p>
        <ErrorText msg={error} />
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <Button type="button" variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
          <Button type="submit" isLoading={busy} disabled={!sources || row.streams.length === 0}>{isNew ? "Create account" : "Copy template"}</Button>
        </div>
      </form>
    </Modal>
  );
}

function LoginModal({ row, onClose, onDone }: { row: O.Onboarding; onClose: () => void; onDone: (r: O.Onboarding) => void }) {
  const [url, setUrl] = useState(row.erp_url);
  const [username, setUsername] = useState(row.erp_username);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try { onDone(await O.saveLogin(row.id, { url: url.trim(), username: username.trim(), password })); } catch (x) { setError(apiError(x, "Could not save.")); setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title={`ERP login - ${row.company}`}>
      <form onSubmit={(e) => void save(e)} className="space-y-4" autoComplete="off">
        <p className="text-sm text-slate-600">Use a user made only for Cargora. The password is stored encrypted and is never shown again.</p>
        <Input label="ERP address" type="url" required placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />
        <Input label="User ID" required autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />
        <Input label={row.has_password ? "New password (blank keeps the saved one)" : "Password"} type="password" required={!row.has_password} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <ErrorText msg={error} />
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" isLoading={busy}>Save login</Button>
        </div>
      </form>
    </Modal>
  );
}
