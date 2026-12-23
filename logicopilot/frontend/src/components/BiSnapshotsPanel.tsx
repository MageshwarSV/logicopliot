/** Cargora BI Snapshots (2026-12-23) - shared by the Tenant Admin (BI Snapshots page) and the SaaS
 *  Admin (Tenants > BI Snapshots, `canAllow`).
 *
 *  The SaaS Admin allows it per customer and sets the limits; the snapshots themselves are approved
 *  in the Snapshot Library. The Tenant Admin then adds people, schedules which snapshot goes to whom
 *  and when, and sees every message in the Sent log. Messages go from Cargora's official WhatsApp
 *  number; each person must have agreed to receive them. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { BarChart3, Building2, Clock, Eye, MessageCircle, Pencil, Send, Trash2, UserPlus, Users } from "lucide-react";
import * as api from "../api/biWhatsapp";
import type { Person, PersonInput, WaGroup, WaSend, WaSettings, WaTemplate } from "../api/biWhatsapp";
import { Button } from "./ui/Button";
import { Card, StatCard } from "./ui/Card";
import { EmptyState } from "./ui/EmptyState";
import { Modal } from "./ui/Modal";
import { SectionHeading } from "./ui/SectionHeading";
import { Pill, type Tone } from "./ui/StatusBadge";
import { Tabs } from "./ui/Tabs";
import { Toggle } from "./ui/Toggle";
import { WhatsAppSchedules } from "./WhatsAppSchedules";
import { formatDateTime } from "../utils/dateTime";

const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100";
const STATUS_TONE: Record<string, Tone> = { queued: "brand", accepted: "brand", sent: "accent", delivered: "emerald", read: "emerald", failed: "rose" };
const STATUS_WORD: Record<string, string> = { queued: "Sending", accepted: "Sent", sent: "Sent", delivered: "Delivered", read: "Read", failed: "Failed" };

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

const EMPTY_PERSON: PersonInput = { name: "", role: "", phone: "", agreed: false, active: true };

// Each snapshot's own icon and logo colour on the "Your snapshots" cards.
const LOOK: Record<string, { icon: typeof BarChart3; wash: string }> = {
  erp_coverage: { icon: BarChart3, wash: "bg-brand-50 text-brand-600" },
  job_status: { icon: Clock, wash: "bg-accent-50 text-accent-600" },
  branch_scorecard: { icon: Building2, wash: "bg-cyan-50 text-cyan-600" },
};
const lookOf = (key: string) => LOOK[key] ?? LOOK.erp_coverage;

type SendNow = { tpl: WaTemplate; ids: string[]; addNew: boolean; person: PersonInput };

export function BiSnapshotsPanel({ tenantId, canAllow }: { tenantId?: string; canAllow: boolean }) {
  const [s, setS] = useState<WaSettings | null>(null);
  const [tab, setTab] = useState("snapshots");
  const [people, setPeople] = useState<Person[]>([]);
  const [templates, setTemplates] = useState<WaTemplate[]>([]);
  const [sends, setSends] = useState<WaSend[]>([]);
  const [edit, setEdit] = useState<{ id: string | null; form: PersonInput } | null>(null);
  const [preview, setPreview] = useState<{ url: string | null; label: string; text?: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [sendNow, setSendNow] = useState<SendNow | null>(null);

  const load = useCallback(async () => {
    try {
      const st = await api.getSettings(tenantId);
      setS(st);
      if (st.allowed) {
        const [p, t, h] = await Promise.all([api.listPeople(tenantId), api.listTemplates(tenantId), api.history(tenantId)]);
        setPeople(p);
        setTemplates(t);
        setSends(h);
      }
    } catch (e) {
      setError(errText(e));
    }
  }, [tenantId]);
  useEffect(() => { void load(); }, [load]);

  async function act(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key); setError(null); setNote(null);
    try { await fn(); if (ok) setNote(ok); await load(); return true; } catch (e) { setError(errText(e)); return false; } finally { setBusy(null); }
  }

  async function savePerson() {
    if (!edit) return;
    const ok = await act("person", () => (edit.id ? api.editPerson(edit.id, edit.form) : api.addPerson(edit.form, tenantId)), "Saved.");
    if (ok) setEdit(null);
  }

  async function doPreview(tpl: WaTemplate) {
    setBusy(`pv-${tpl.key}`); setError(null); setNote(null);
    try {
      const r = await api.previewTemplate(tpl.key, tenantId);
      if (!r.render_id) { setNote(r.message ?? "Nothing to show."); return; }
      setPreview({ url: await api.renderUrl(r.render_id), label: `${tpl.name} · ${r.label}` });
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  async function doSendNow() {
    if (!sendNow) return;
    const { tpl, ids, addNew, person } = sendNow;
    setBusy("send-now"); setError(null); setNote(null);
    try {
      const r = await api.sendTemplateNow(tpl.key, ids, addNew ? person : null, tenantId);
      setSendNow(null);
      setNote(`${tpl.name} sent to ${r.sent.join(", ") || "nobody"}.`
        + (r.failed.length ? ` Not sent: ${r.failed.map((x) => `${x.name} (${x.error})`).join(", ")}.` : ""));
      await load();
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  if (!s) return <Card className="p-6 text-sm text-slate-500">{error ?? "Loading…"}</Card>;
  // People shown to the schedule picker as recipients (active ones only).
  const recipients: WaGroup[] = people.map((p) => ({
    id: p.id, name: p.role ? `${p.name} (${p.role})` : p.name, participants: 1, ticked: p.active, present: true, last_synced_at: null }));
  const f = edit?.form;
  const setF = (patch: Partial<PersonInput>) => edit && setEdit({ ...edit, form: { ...edit.form, ...patch } });

  return (
    <div className="space-y-5">
      {canAllow && (
        <Card className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="font-semibold text-slate-900">Allow BI Snapshots for {s.tenant_name}</h3>
              <p className="mt-0.5 text-xs text-slate-500">Off by default. Which snapshots they get is set in the Snapshot Library.</p>
            </div>
            <Toggle checked={s.allowed} disabled={busy === "allow"}
              onChange={() => { void act("allow", () => api.setAllowed(s.tenant_id, !s.allowed)); }} label="Allowed" />
          </div>
          {s.allowed && (
            <div className="mt-4 grid gap-3 sm:grid-cols-3">
              {([["daily_cap", "Messages per day", s.daily_cap], ["max_people", "People", s.max_people], ["max_schedules", "Schedules", s.max_schedules]] as const).map(([k, label, v]) => (
                <label key={k} className="text-xs font-medium text-slate-600">{label}
                  <input type="number" min={1} defaultValue={v} className={`${field} mt-1`}
                    onBlur={(e) => { const n = Number(e.target.value); if (n && n !== v) void act(k, () => api.setLimits(s.tenant_id, s.allowed, { [k]: n }), "Limit saved."); }} />
                </label>
              ))}
            </div>
          )}
        </Card>
      )}

      {error && <p className="rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</p>}
      {note && <p className="rounded-xl bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">{note}</p>}

      {!s.allowed ? (
        <Card><EmptyState icon={<BarChart3 className="h-6 w-6" />} title="BI Snapshots are not switched on"
          text="Ask Cargora to switch on BI Snapshots for your company." /></Card>
      ) : (
        <>
          {!s.cloud_ready && <p className="rounded-xl bg-amber-50 px-4 py-2.5 text-sm text-amber-800">Cargora's WhatsApp number is not set up on this server - nothing can be sent yet.</p>}
          {s.cloud_ready && !s.cloud_live && <p className="rounded-xl bg-violet-50 px-4 py-2.5 text-sm text-violet-800">Test mode on this server: messages go only to Cargora's test numbers.</p>}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Tabs value={tab} onChange={setTab} items={[
              { key: "snapshots", label: `Snapshots (${templates.length})` }, { key: "people", label: `People (${people.length})` },
              { key: "schedules", label: "Schedules" }, { key: "sent", label: "Sent log" }]} />
            <span className="text-xs text-slate-500">{s.sent_today} of {s.daily_cap} messages today</span>
          </div>

          {tab === "snapshots" && (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-3">
                <StatCard tinted tone="brand" label="Snapshots" value={templates.length} icon={<BarChart3 className="h-5 w-5" />} valueCaption="approved for you" />
                <StatCard tinted tone="cyan" label="People" value={people.filter((p) => p.active).length} icon={<Users className="h-5 w-5" />} valueCaption={`of ${s.max_people} allowed`} />
                <StatCard tinted tone="accent" label="Messages today" value={s.sent_today} icon={<MessageCircle className="h-5 w-5" />} valueCaption={`of ${s.daily_cap} a day`} />
              </div>
              {templates.length === 0 ? (
                <Card><EmptyState icon={<BarChart3 className="h-6 w-6" />} title="No snapshot yet"
                  text="Tell Cargora which report you need - we build it, test it with your numbers and switch it on here." /></Card>
              ) : (
                <div className="grid gap-4 lg:grid-cols-2">
                  {templates.map((t) => {
                    const { icon: Icon, wash } = lookOf(t.key);
                    return (
                      <Card key={t.key} className="flex flex-col p-5">
                        <div className="flex items-start gap-4">
                          <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl ${wash}`}><Icon className="h-6 w-6" /></span>
                          <div className="min-w-0">
                            <p className="text-base font-semibold text-ink">{t.name}</p>
                            {t.description && <p className="mt-1 text-sm text-slate-500">{t.description}</p>}
                          </div>
                        </div>
                        <div className="mt-5 flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
                          <Button variant="secondary" size="sm" isLoading={busy === `pv-${t.key}`} onClick={() => void doPreview(t)}>
                            <Eye className="h-4 w-4" /> Preview</Button>
                          <Button size="sm" onClick={() => { setError(null); setNote(null); setSendNow({ tpl: t, ids: [], addNew: people.length === 0, person: { ...EMPTY_PERSON } }); }}>
                            <Send className="h-4 w-4" /> Send now</Button>
                        </div>
                      </Card>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {tab === "people" && (
            <Card className="p-5">
              <SectionHeading icon={<Users className="h-5 w-5" />} title={`People · ${people.length} of ${s.max_people}`}
                actions={<Button size="sm" disabled={people.length >= s.max_people} onClick={() => setEdit({ id: null, form: { ...EMPTY_PERSON } })}>
                  <UserPlus className="h-4 w-4" /> Add person</Button>} />
              <p className="mb-3 text-xs text-slate-500">Snapshots come from Cargora's official WhatsApp number. Add only people who agreed to receive them.</p>
              {people.length === 0 ? (
                <p className="py-4 text-sm text-slate-500">No one added yet.</p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {people.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                      <div className="min-w-0 text-sm">
                        <p className="font-semibold text-slate-900">{p.name}{p.role && <span className="font-normal text-slate-500"> · {p.role}</span>}
                          {!p.active && <Pill tone="slate" className="ml-2">Off</Pill>}</p>
                        <p className="text-xs text-slate-500">{p.phone_masked}{p.agreed_by ? ` · agreed, confirmed by ${p.agreed_by}` : ""}</p>
                        {p.last && <p className="mt-1 text-xs text-slate-600">Last: <Pill tone={STATUS_TONE[p.last.status] ?? "slate"}>{STATUS_WORD[p.last.status] ?? p.last.status}</Pill>
                          {p.last.at ? ` ${formatDateTime(p.last.at)}` : ""}{p.last.error ? ` · ${p.last.error}` : ""}</p>}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Button variant="secondary" size="sm" isLoading={busy === `t-${p.id}`} disabled={!p.active || !templates.length}
                          onClick={() => { void act(`t-${p.id}`, () => api.sendTestToPerson(p.id), `Test snapshot sent to ${p.name}.`); }}>
                          <Send className="h-4 w-4" /> Send test</Button>
                        <Button variant="ghost" size="sm" onClick={() => setEdit({ id: p.id, form: { name: p.name, role: p.role, phone: p.phone, agreed: true, active: p.active } })}>
                          <Pencil className="h-4 w-4" /></Button>
                        <Button variant="ghost" size="sm" isLoading={busy === `d-${p.id}`}
                          onClick={() => { if (window.confirm(`Remove ${p.name}? They are taken out of every schedule.`)) void act(`d-${p.id}`, () => api.removePerson(p.id)); }}>
                          <Trash2 className="h-4 w-4" /></Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          {tab === "schedules" && (
            <WhatsAppSchedules tenantId={tenantId} groups={recipients} maxSchedules={s.max_schedules} onSent={() => { void load(); }} />
          )}

          {tab === "sent" && (
            <Card className="p-5">
              <SectionHeading icon={<MessageCircle className="h-5 w-5" />} title="Sent log" />
              {sends.length === 0 ? (
                <p className="py-4 text-sm text-slate-500">Nothing sent yet.</p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {sends.map((x) => (
                    <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                      <div className="min-w-0">
                        <p className="font-medium text-slate-900">{x.to || "—"}{x.to_detail && <span className="font-normal text-slate-500"> {x.to_detail}</span>}
                          <span className="font-normal text-slate-500"> · {x.snapshot || (x.kind === "test" ? "Test" : "Snapshot")}{x.kind === "test" ? " (test)" : ""}</span></p>
                        <p className="text-xs text-slate-500">
                          {formatDateTime(x.created_at)}{x.requested_by ? ` · by ${x.requested_by}` : ""}{x.error ? ` · ${x.error}` : ""}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {x.render_id && (
                          <Button variant="ghost" size="sm" onClick={() => { void api.renderUrl(x.render_id).then((url) => setPreview({ url, label: x.snapshot || "Picture" })); }}>
                            <Eye className="h-4 w-4" /></Button>
                        )}
                        <Pill tone={STATUS_TONE[x.status] ?? "slate"}>{STATUS_WORD[x.status] ?? x.status}</Pill>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
        </>
      )}

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? "Edit person" : "Add person"} maxWidth="max-w-md">
        {f && (
          <div className="space-y-4">
            <label className="block text-sm font-medium text-slate-700">Name
              <input className={`${field} mt-1`} value={f.name} maxLength={255} onChange={(e) => setF({ name: e.target.value })} />
            </label>
            <label className="block text-sm font-medium text-slate-700">Role
              <input className={`${field} mt-1`} value={f.role} maxLength={60} placeholder="CEO, MD, Branch Manager…" onChange={(e) => setF({ role: e.target.value })} />
            </label>
            <label className="block text-sm font-medium text-slate-700">WhatsApp number
              <input className={`${field} mt-1`} value={f.phone} maxLength={40} placeholder="+91 98765 43210" onChange={(e) => setF({ phone: e.target.value })} />
              <span className="mt-1 block text-xs font-normal text-slate-500">With country code. A 10-digit Indian mobile gets +91.</span>
            </label>
            <div className="flex items-start justify-between gap-3 rounded-xl bg-slate-50 p-3">
              <span className="text-sm text-slate-700">This person agreed to receive Cargora BI Snapshots on WhatsApp</span>
              <Toggle checked={f.agreed} label="Agreed" onChange={() => setF({ agreed: !f.agreed })} />
            </div>
            <div className="flex items-center justify-between">
              <span className="text-sm text-slate-700">Active</span>
              <Toggle checked={f.active} label="Active" onChange={() => setF({ active: !f.active })} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
              <Button isLoading={busy === "person"} disabled={!f.name.trim() || !f.phone.trim() || !f.agreed} onClick={() => void savePerson()}>Save</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!sendNow} onClose={() => setSendNow(null)} title={sendNow ? `Send ${sendNow.tpl.name} now` : ""} maxWidth="max-w-md">
        {sendNow && (() => {
          const sn = sendNow;
          const np = sn.person;
          const setNp = (patch: Partial<PersonInput>) => setSendNow({ ...sn, person: { ...np, ...patch } });
          const active = people.filter((p) => p.active);
          const count = sn.ids.length + (sn.addNew ? 1 : 0);
          const newOk = !sn.addNew || (np.name.trim() && np.phone.trim() && np.agreed);
          return (
            <div className="space-y-4">
              <p className="text-sm text-slate-600">Built now with today's numbers and sent from Cargora's official WhatsApp number.</p>
              {active.length > 0 && (
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <p className="text-sm font-medium text-slate-700">Your people</p>
                    <button type="button" className="text-xs font-medium text-brand-600 hover:text-brand-700"
                      onClick={() => setSendNow({ ...sn, ids: sn.ids.length === active.length ? [] : active.map((p) => p.id) })}>
                      {sn.ids.length === active.length ? "Clear" : "Choose all"}</button>
                  </div>
                  <ul className="max-h-56 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                    {active.map((p) => {
                      const on = sn.ids.includes(p.id);
                      return (
                        <li key={p.id}>
                          <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-brand-50/50">
                            <input type="checkbox" checked={on} className="h-4 w-4 accent-brand-600"
                              onChange={() => setSendNow({ ...sn, ids: on ? sn.ids.filter((x) => x !== p.id) : [...sn.ids, p.id] })} />
                            <span className="min-w-0 flex-1 truncate font-medium text-slate-900">{p.name}{p.role && <span className="font-normal text-slate-500"> · {p.role}</span>}</span>
                            <span className="text-xs text-slate-500">{p.phone_masked}</span>
                          </label>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
              <div className="rounded-xl border border-slate-200">
                <div className="flex items-center justify-between gap-3 px-3 py-2.5">
                  <span className="flex items-center gap-2 text-sm font-medium text-slate-700"><UserPlus className="h-4 w-4 text-brand-600" /> Send to a new number</span>
                  <Toggle checked={sn.addNew} label="New number" disabled={people.length >= s.max_people}
                    onChange={() => setSendNow({ ...sn, addNew: !sn.addNew })} />
                </div>
                {people.length >= s.max_people && <p className="px-3 pb-2.5 text-xs text-slate-500">People list is full ({s.max_people}). Remove someone first.</p>}
                {sn.addNew && (
                  <div className="space-y-3 border-t border-slate-100 p-3">
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className="block text-sm font-medium text-slate-700">Name
                        <input className={`${field} mt-1`} value={np.name} maxLength={255} onChange={(e) => setNp({ name: e.target.value })} />
                      </label>
                      <label className="block text-sm font-medium text-slate-700">Role
                        <input className={`${field} mt-1`} value={np.role} maxLength={60} placeholder="MD, Branch Manager…" onChange={(e) => setNp({ role: e.target.value })} />
                      </label>
                    </div>
                    <label className="block text-sm font-medium text-slate-700">WhatsApp number
                      <input className={`${field} mt-1`} value={np.phone} maxLength={40} placeholder="+91 98765 43210" onChange={(e) => setNp({ phone: e.target.value })} />
                    </label>
                    <div className="flex items-start justify-between gap-3 rounded-xl bg-slate-50 p-3">
                      <span className="text-sm text-slate-700">This person agreed to receive Cargora BI Snapshots on WhatsApp</span>
                      <Toggle checked={np.agreed} label="Agreed" onChange={() => setNp({ agreed: !np.agreed })} />
                    </div>
                    <p className="text-xs text-slate-500">They are added to People, so you can put them in a schedule later.</p>
                  </div>
                )}
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <Button variant="secondary" onClick={() => setSendNow(null)}>Cancel</Button>
                <Button isLoading={busy === "send-now"} disabled={!count || !newOk} onClick={() => void doSendNow()}>
                  <Send className="h-4 w-4" /> {count ? `Send to ${count}` : "Send"}</Button>
              </div>
            </div>
          );
        })()}
      </Modal>

      <Modal open={!!preview} onClose={() => setPreview(null)} title={preview?.label ?? ""} maxWidth="max-w-3xl">
        {preview?.url && <img src={preview.url} alt="Snapshot" className="w-full rounded-xl border border-slate-200" />}
      </Modal>
    </div>
  );
}
