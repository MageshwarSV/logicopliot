/** Cargora BI Snapshots - the customer's schedules (inside BiSnapshotsPanel): which approved
 *  snapshot, to which people, daily / weekly / monthly at a time (India time), with Preview (builds
 *  the picture, sends nothing) and Send now. `groups` are the recipients that may be chosen. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { CalendarClock, Eye, Pencil, Plus, Send, Trash2 } from "lucide-react";
import * as api from "../api/biWhatsapp";
import type { Frequency, ScheduleInput, WaGroup, WaSchedule, WaTemplate } from "../api/biWhatsapp";
import { Button } from "./ui/Button";
import { Card } from "./ui/Card";
import { Modal } from "./ui/Modal";
import { SectionHeading } from "./ui/SectionHeading";
import { Pill } from "./ui/StatusBadge";
import { Toggle } from "./ui/Toggle";
import { formatDateTime } from "../utils/dateTime";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const FREQ: Record<Frequency, string> = { daily: "Every day (yesterday's numbers)", weekly: "Every week (last 7 days)", monthly: "Every month (last month)" };
const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100";

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

function when(s: WaSchedule) {
  const at = `${s.send_time} (India time)`;
  if (s.frequency === "weekly") return `Every ${DAYS[s.weekday ?? 0]} at ${at}`;
  if (s.frequency === "monthly") return `Day ${s.monthday ?? 1} of every month at ${at}`;
  return `Every day at ${at}`;
}

export function WhatsAppSchedules({ tenantId, groups, maxSchedules, onSent }: {
  tenantId?: string; groups: WaGroup[]; maxSchedules: number; onSent: () => void;
}) {
  const [rows, setRows] = useState<WaSchedule[]>([]);
  const [templates, setTemplates] = useState<WaTemplate[]>([]);
  const [edit, setEdit] = useState<{ id: string | null; form: ScheduleInput } | null>(null);
  const [preview, setPreview] = useState<{ url: string | null; label: string; text?: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const ticked = groups.filter((g) => g.ticked && g.present);

  const load = useCallback(async () => {
    try {
      const [s, t] = await Promise.all([api.listSchedules(tenantId), api.listTemplates(tenantId)]);
      setRows(s);
      setTemplates(t.filter((x) => x.allowed));
    } catch (e) {
      setError(errText(e));
    }
  }, [tenantId]);
  useEffect(() => { void load(); }, [load]);

  async function act(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key); setError(null); setNote(null);
    try { await fn(); if (ok) setNote(ok); await load(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  function openNew() {
    setEdit({ id: null, form: { template: templates[0]?.key ?? "erp_coverage", title: templates[0]?.name ?? "BI Snapshot", frequency: "daily",
      send_time: "09:00", weekday: 0, monthday: 1, destination_ids: ticked.map((g) => g.id), active: true } });
  }

  async function save() {
    if (!edit) return;
    await act("save", () => (edit.id ? api.updateSchedule(edit.id, edit.form) : api.createSchedule(edit.form, tenantId)), "Schedule saved.");
    setEdit(null);
  }

  async function doPreview(s: WaSchedule) {
    setBusy(`p-${s.id}`); setError(null);
    try {
      const r = await api.previewSchedule(s.id);
      setPreview({ url: r.render_id ? await api.renderUrl(r.render_id) : null, label: r.label, text: r.message ?? r.headline });
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(null);
    }
  }

  const f = edit?.form;
  const setF = (patch: Partial<ScheduleInput>) => edit && setEdit({ ...edit, form: { ...edit.form, ...patch } });

  return (
    <Card className="p-5">
      <SectionHeading icon={<CalendarClock className="h-5 w-5" />} title="Snapshot schedules"
        actions={<Button size="sm" onClick={openNew} disabled={!ticked.length || rows.length >= maxSchedules || !templates.length}>
          <Plus className="h-4 w-4" /> New schedule</Button>} />
      <p className="mb-3 text-xs text-slate-500">
        {!templates.length ? "No snapshot is approved for your company yet - ask Cargora." : ticked.length ? `Up to ${maxSchedules} schedules. Pictures are built from your ERP and Cargora numbers.` : "Add a person first (People tab)."}
      </p>
      {error && <p className="mb-3 rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</p>}
      {note && <p className="mb-3 rounded-xl bg-emerald-50 px-4 py-2.5 text-sm text-emerald-700">{note}</p>}
      {rows.length === 0 ? (
        <p className="py-4 text-sm text-slate-500">No schedules yet.</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {rows.map((s) => (
            <li key={s.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
              <div className="min-w-0 text-sm">
                <p className="font-semibold text-slate-900">{s.title || s.template_name}
                  {!s.active && <Pill tone="slate" className="ml-2">Paused</Pill>}</p>
                <p className="text-xs text-slate-500">{s.template_name} · {when(s)} · to {s.groups.join(", ") || "nobody"}</p>
                {s.last_result && <p className="mt-1 text-xs text-slate-600">Last: {s.last_result}{s.last_run_at ? ` (${formatDateTime(s.last_run_at)})` : ""}</p>}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" size="sm" isLoading={busy === `p-${s.id}`} onClick={() => void doPreview(s)}><Eye className="h-4 w-4" /> Preview</Button>
                <Button variant="secondary" size="sm" isLoading={busy === `n-${s.id}`}
                  onClick={() => { if (window.confirm(`Send "${s.title}" now to ${s.groups.join(", ")}?`)) void act(`n-${s.id}`, async () => { await api.sendScheduleNow(s.id); onSent(); }, "Building the snapshot - it is sent in a moment."); }}>
                  <Send className="h-4 w-4" /> Send now</Button>
                <Button variant="ghost" size="sm" onClick={() => setEdit({ id: s.id, form: { template: s.template, title: s.title, frequency: s.frequency,
                  send_time: s.send_time, weekday: s.weekday ?? 0, monthday: s.monthday ?? 1, destination_ids: s.destination_ids, active: s.active } })}>
                  <Pencil className="h-4 w-4" /></Button>
                <Button variant="ghost" size="sm" isLoading={busy === `d-${s.id}`}
                  onClick={() => { if (window.confirm("Delete this schedule?")) void act(`d-${s.id}`, () => api.deleteSchedule(s.id)); }}>
                  <Trash2 className="h-4 w-4" /></Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? "Edit schedule" : "New schedule"} maxWidth="max-w-lg">
        {f && (
          <div className="space-y-4">
            <label className="block text-sm font-medium text-slate-700">Snapshot
              <select className={`${field} mt-1`} value={f.template} onChange={(e) => setF({ template: e.target.value })}>
                {templates.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
              </select>
              <span className="mt-1 block text-xs font-normal text-slate-500">{templates.find((t) => t.key === f.template)?.description}</span>
            </label>
            <label className="block text-sm font-medium text-slate-700">Title on the picture
              <input className={`${field} mt-1`} value={f.title} maxLength={120} onChange={(e) => setF({ title: e.target.value })} />
            </label>
            <label className="block text-sm font-medium text-slate-700">How often
              <select className={`${field} mt-1`} value={f.frequency} onChange={(e) => setF({ frequency: e.target.value as Frequency })}>
                {(Object.keys(FREQ) as Frequency[]).map((k) => <option key={k} value={k}>{FREQ[k]}</option>)}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-sm font-medium text-slate-700">Time (India)
                <input type="time" className={`${field} mt-1`} value={f.send_time} onChange={(e) => setF({ send_time: e.target.value })} />
              </label>
              {f.frequency === "weekly" && (
                <label className="block text-sm font-medium text-slate-700">Day
                  <select className={`${field} mt-1`} value={f.weekday ?? 0} onChange={(e) => setF({ weekday: Number(e.target.value) })}>
                    {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
                  </select>
                </label>
              )}
              {f.frequency === "monthly" && (
                <label className="block text-sm font-medium text-slate-700">Day of month
                  <select className={`${field} mt-1`} value={f.monthday ?? 1} onChange={(e) => setF({ monthday: Number(e.target.value) })}>
                    {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => <option key={d} value={d}>{d}</option>)}
                  </select>
                </label>
              )}
            </div>
            <div>
              <p className="text-sm font-medium text-slate-700">Send to</p>
              <ul className="mt-1 max-h-48 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                {ticked.map((g) => {
                  const on = f.destination_ids.includes(g.id);
                  return (
                    <li key={g.id} className="flex items-center justify-between px-3 py-2 text-sm">
                      <span className="truncate">{g.name}</span>
                      <Toggle checked={on} label={g.name}
                        onChange={() => setF({ destination_ids: on ? f.destination_ids.filter((x) => x !== g.id) : [...f.destination_ids, g.id] })} />
                    </li>
                  );
                })}
              </ul>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-sm text-slate-700">Active</span>
              <Toggle checked={f.active} label="Active" onChange={() => setF({ active: !f.active })} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
              <Button isLoading={busy === "save"} disabled={!f.destination_ids.length} onClick={() => void save()}>Save</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!preview} onClose={() => setPreview(null)} title={`Preview · ${preview?.label ?? ""}`} maxWidth="max-w-3xl">
        {preview && (preview.url
          ? <img src={preview.url} alt="Snapshot preview" className="w-full rounded-xl border border-slate-200" />
          : <p className="text-sm text-slate-600">{preview.text}</p>)}
        <p className="mt-3 text-xs text-slate-500">Preview only - nothing was sent.</p>
      </Modal>
    </Card>
  );
}
