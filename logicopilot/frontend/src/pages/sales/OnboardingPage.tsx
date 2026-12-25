/** Onboarding: what a new customer needs before its first job, and how much is already in Cargora.
 * The check only reads Cargora - it changes nothing and does not open the customer's ERP. */
import { type FormEvent, useState } from "react";
import { CheckCircle2, Circle, CircleDashed, HelpCircle, KeyRound, ListChecks, Plus, RefreshCw, Rocket } from "lucide-react";
import * as O from "../../api/salesOnboarding";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { EmptyState } from "../../components/ui/EmptyState";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { ErpPicker, ErrorText, Section, StreamPicker, apiError, istDateTime, useLoad } from "./crm";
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
                <NdaDate key={`nda-${row.nda_signed_on}`} saved={row.nda_signed_on ?? ""} onSave={(v) => void act(() => O.edit(row.id, { nda_signed_on: v || null }))} />
                <ErpChoice row={row} onSave={(erp) => void act(() => O.edit(row.id, { erp }))} />
                <StreamPicker value={row.streams} onChange={(streams) => void act(() => O.edit(row.id, { streams }))} />
                <Select label="Cargora account" value={row.tenant_id ?? ""} disabled={busy} onChange={(e) => void act(() => O.edit(row.id, { tenant_id: e.target.value || null }))}>
                  <option value="">Not linked yet</option>
                  {data.tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </Select>
                <div className="space-y-2 border-t border-slate-100 pt-4">
                  <p className="text-sm font-medium text-slate-700">ERP login</p>
                  <p className="break-all text-sm text-slate-500">{row.has_password ? <>{row.erp_username}<br />{row.erp_url}</> : row.nda_signed_on ? "Not saved yet." : "Enter the NDA date first."}</p>
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" disabled={!row.nda_signed_on || busy} onClick={() => setLogin(true)}><KeyRound className="h-4 w-4" />{row.has_password ? "Change login" : "Add login"}</Button>
                    {row.has_password && <Button size="sm" variant="ghost" disabled={busy} onClick={() => { if (window.confirm(`Remove the saved ERP login of ${row.company}?`)) void act(() => O.removeLogin(row.id)); }}>Remove</Button>}
                  </div>
                </div>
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
                        {s.can_confirm && s.status !== "missing" && (
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => void act(() => O.confirmStep(row.id, s.key, !s.confirmed))}>{s.confirmed ? "Undo" : "Confirm"}</Button>)}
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
      {login && row && <LoginModal row={row} onClose={() => setLogin(false)} onDone={(r) => { put(r); setLogin(false); }} />}
    </div>
  );
}

/** Saves with its own button: a date typed by hand passes through half-typed years. */
function NdaDate({ saved, onSave }: { saved: string; onSave: (v: string) => void }) {
  const [v, setV] = useState(saved);
  return (
    <div className="space-y-2">
      <Input label="NDA signed on" type="date" min="2024-01-01" value={v} onChange={(e) => setV(e.target.value)} />
      {v !== saved && <Button size="sm" variant="secondary" onClick={() => onSave(v)}>Save date</Button>}
    </div>
  );
}

/** The ERP saves with its own button, not on every letter typed. */
function ErpChoice({ row, onSave }: { row: O.Onboarding; onSave: (erp: string) => void }) {
  const [erp, setErp] = useState(row.erp);
  return (
    <div className="space-y-2">
      <ErpPicker label="ERP" value={erp} onChange={setErp} />
      {erp.trim() !== row.erp && <Button size="sm" variant="secondary" onClick={() => onSave(erp.trim())}>Save ERP</Button>}
    </div>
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
