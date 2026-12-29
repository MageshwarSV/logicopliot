/** One DSR's settings: which jobs, the night read, the columns with their headings, the sheets, and its mail. */
import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Columns3, Layers, Mail, Plus, RefreshCw, Settings, Trash2 } from "lucide-react";
import { Button } from "../../../components/ui/Button";
import { Card } from "../../../components/ui/Card";
import { InfoNote } from "../../../components/ui/Alert";
import { Input, Select, Textarea } from "../../../components/ui/Input";
import { SectionHeading } from "../../../components/ui/SectionHeading";
import { Tabs } from "../../../components/ui/Tabs";
import { Toggle } from "../../../components/ui/Toggle";
import * as api from "../../../api/dsr";
import { apiError } from "../../../api/onboardingTemplate";

const SHIPMENT_TYPES = ["Sea Import", "Air Import", "Sea Export", "Air Export"];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const TYPED = "";
const list = (xs?: string[]) => (xs ?? []).join(", ");
const unlist = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

/** A comma separated list; kept as typed until the box is left, so a comma can be typed. */
function ListInput({ label, id, value, placeholder, onChange }: {
  label: string; id: string; value: string[] | undefined; placeholder?: string; onChange: (v: string[]) => void;
}) {
  const [text, setText] = useState(list(value));
  const saved = list(value);
  useEffect(() => setText(saved), [saved]);
  return <Input label={label} id={id} value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)} onBlur={() => onChange(unlist(text))} />;
}

function ColumnEditor({ columns, sources, onChange }: { columns: api.DsrColumn[]; sources: Record<string, string>; onChange: (c: api.DsrColumn[]) => void }) {
  const used = new Set(columns.map((c) => c.key));
  const free = () => { let n = columns.length + 1; while (used.has(`typed_${n}`)) n += 1; return `typed_${n}`; };
  const put = (i: number, patch: Partial<api.DsrColumn>) => onChange(columns.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const move = (i: number, by: number) => {
    const next = [...columns];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    onChange(next);
  };
  return (
    <div className="grid gap-2">
      {columns.map((c, i) => (
        <div key={c.key} className="grid items-end gap-2 rounded-lg border border-slate-200 p-3 md:grid-cols-[1fr_1fr_1fr_auto]">
          <Input label={`Heading ${i + 1}`} id={`col-${c.key}-label`} value={c.label} onChange={(e) => put(i, { label: e.target.value })} />
          <Select label="Filled with" id={`col-${c.key}-source`} value={c.key in sources ? c.key : TYPED} onChange={(e) => put(i, { key: e.target.value || free() })}>
            <option value={TYPED}>Typed by your team</option>
            {Object.entries(sources).filter(([k]) => k === c.key || !used.has(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
          <Input label="Same text on every row" id={`col-${c.key}-value`} value={c.value ?? ""} placeholder="None" onChange={(e) => put(i, { value: e.target.value })} />
          <div className="flex gap-1">
            <Button size="sm" variant="ghost" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${c.label} up`}><ArrowUp className="h-4 w-4" /></Button>
            <Button size="sm" variant="ghost" disabled={i === columns.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${c.label} down`}><ArrowDown className="h-4 w-4" /></Button>
            <Button size="sm" variant="ghost" onClick={() => onChange(columns.filter((_, j) => j !== i))} aria-label={`Remove ${c.label}`}><Trash2 className="h-4 w-4" /></Button>
          </div>
        </div>
      ))}
      <div><Button size="sm" variant="secondary" onClick={() => onChange([...columns, { key: free(), label: "New column" }])}><Plus className="h-4 w-4" /> Add column</Button></div>
    </div>
  );
}

function SheetEditor({ sheet, index, last, hasExtra, onChange, onRemove }: {
  sheet: api.DsrSheet; index: number; last: boolean; hasExtra: boolean; onChange: (s: api.DsrSheet) => void; onRemove: () => void;
}) {
  const id = `sheet-${index}`;
  return (
    <Card className="grid gap-3 p-4">
      <div className="flex items-end gap-3">
        <div className="flex-1"><Input label="Sheet name" id={`${id}-name`} value={sheet.name} onChange={(e) => onChange({ ...sheet, name: e.target.value })} /></div>
        <Button variant="secondary" size="sm" onClick={onRemove} aria-label={`Remove ${sheet.name}`}><Trash2 className="h-4 w-4" /></Button>
      </div>
      {sheet.every_job ? <p className="text-xs text-slate-500">This sheet lists every job of the DSR again, with its own columns.</p> : (
        <>
          {last && <p className="text-xs text-slate-500">The last sheet takes every job no sheet above it took.</p>}
          <div className="grid gap-3 md:grid-cols-3">
            <ListInput label="Importer contains (any of, comma separated)" id={`${id}-imp`} value={sheet.importer_contains} onChange={(v) => onChange({ ...sheet, importer_contains: v })} />
            <ListInput label="B/E Heading or importer branch contains" id={`${id}-also`} value={sheet.also_contains} onChange={(v) => onChange({ ...sheet, also_contains: v })} />
            <ListInput label="… and does not contain" id={`${id}-not`} value={sheet.not_contains} onChange={(v) => onChange({ ...sheet, not_contains: v })} />
            <Input label="Consignee name shown" id={`${id}-cons`} value={sheet.consignee ?? ""} placeholder="The importer's name" onChange={(e) => onChange({ ...sheet, consignee: e.target.value })} />
            <Input label="Department" id={`${id}-dept`} value={sheet.department ?? ""} placeholder="From the B/E Heading" onChange={(e) => onChange({ ...sheet, department: e.target.value })} />
            <Input label="Delivery place" id={`${id}-place`} value={sheet.delivery_place ?? ""} placeholder="The importer's branch" onChange={(e) => onChange({ ...sheet, delivery_place: e.target.value })} />
          </div>
          {hasExtra && (
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={(sheet.extra ?? []).includes("cntr_in_out")}
                onChange={(e) => onChange({ ...sheet, extra: e.target.checked ? ["cntr_in_out"] : [] })} />
              Add the "CNTR - IN/OUT" column on this sheet
            </label>
          )}
        </>
      )}
    </Card>
  );
}

export function SettingsTab({ start, common, onSaved, onError }: {
  start: api.DsrProfile; common: api.DsrList; onSaved: (p: api.DsrProfile) => void; onError: (s: string) => void;
}) {
  const [p, setP] = useState<api.DsrProfile>(start);
  const [busy, setBusy] = useState(false);
  const [which, setWhich] = useState("columns");
  useEffect(() => setP(start), [start]);
  const set = (patch: Partial<api.DsrProfile>) => setP((was) => ({ ...was, ...patch }));
  const save = async () => {
    setBusy(true);
    try { onSaved(await api.saveDsr(p)); } catch (e) { onError(apiError(e, "Could not save the DSR.")); } finally { setBusy(false); }
  };
  // a list of columns is edited one at a time: the DSR's, the cleared sheet's, or a sheet's own
  const lists: { key: string; label: string; cols: api.DsrColumn[]; put: (c: api.DsrColumn[]) => void }[] = [
    { key: "columns", label: "Open jobs", cols: p.columns, put: (c) => set({ columns: c }) },
    ...(p.cleared_sheet ? [{ key: "cleared", label: p.cleared_sheet, cols: p.cleared_columns, put: (c: api.DsrColumn[]) => set({ cleared_columns: c }) }] : []),
    ...p.sheets.flatMap((s, i) => (s.columns?.length ? [{ key: `sheet-${i}`, label: s.name, cols: s.columns, put: (c: api.DsrColumn[]) => set({ sheets: p.sheets.map((x, j) => (j === i ? { ...x, columns: c } : x)) }) }] : [])),
  ];
  const shown = lists.find((l) => l.key === which) ?? lists[0];
  return (
    <div className="grid gap-6">
      <Card className="p-5">
        <SectionHeading icon={<Settings />} title="Which jobs" />
        <div className="grid gap-4 md:grid-cols-3">
          <Input label="DSR name (used in the file name)" id="dsr-name" value={p.name} onChange={(e) => set({ name: e.target.value })} />
          <Select label="Jobs are found by the ERP's" id="dsr-match" value={p.match_by} onChange={(e) => set({ match_by: e.target.value as api.DsrProfile["match_by"] })}>
            <option value="customer">Customer</option><option value="importer">Importer</option><option value="quotation">Quotation name</option>
          </Select>
          <Input label="… that starts with" id="dsr-customer" value={p.customer} onChange={(e) => set({ customer: e.target.value })} />
          <Select label="Shipment Type" id="dsr-type" value={p.stream} onChange={(e) => set({ stream: e.target.value })}>
            {SHIPMENT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </Select>
          <ListInput label="Branch codes (comma separated)" id="dsr-branches" value={p.branches} placeholder="MAA" onChange={(v) => set({ branches: v.map((b) => b.toUpperCase()) })} />
          <Input label="Jobs from (job date)" id="dsr-from" type="date" value={p.jobs_from ?? ""} onChange={(e) => set({ jobs_from: e.target.value || null })} />
          <Input label="Keep jobs cleared from" id="dsr-cleared-from" type="date" value={p.cleared_from ?? ""} onChange={(e) => set({ cleared_from: e.target.value || null })} />
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<RefreshCw />} title="Night read from the ERP" />
        <p className="mb-4 text-sm text-slate-600">Every night the milestones and ICEGATE messages of the open jobs are looked at again - read only, nothing in the ERP is changed, and an ERP entry always goes first. The earliest run time among your DSRs is used for all of them.</p>
        <div className="flex flex-wrap items-end gap-6">
          <div className="w-40"><Input label="Run time (India)" id="dsr-time" type="time" value={p.run_time} onChange={(e) => set({ run_time: e.target.value })} /></div>
          <div className="flex items-center gap-3 pb-2">
            <Toggle checked={p.enabled} onChange={() => set({ enabled: !p.enabled })} label="Read every night" />
            <span className="text-sm text-slate-700">{p.enabled ? "Reads every night" : "Off - reads only when you press Read now"}</span>
          </div>
        </div>
        <div className="mt-4 max-w-xl">
          <Select label="Find a missing MBL / container in the mailboxes" id="dsr-mail-search" value={p.mail_search} onChange={(e) => set({ mail_search: e.target.value as api.DsrProfile["mail_search"] })}>
            <option value="off">Off</option>
            <option value="free">Without AI - mails, PDFs and scans, no charge</option>
            <option value="ai">AI last - only when that finds nothing, its pages are added to the job</option>
          </Select>
          <p className="mt-2 text-sm text-slate-600">Looks in the Mail Intake mailboxes for open jobs that have neither number. Read only. A number shows in the DSR after ICEGATE or the container site confirms it, or when the mail itself names it as the MBL.</p>
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<Mail />} title="Mail to the customer" />
        <div className="grid gap-4 md:grid-cols-3">
          <Select label="Sending" id="dsr-mail-mode" value={p.mail_mode} onChange={(e) => set({ mail_mode: e.target.value as api.MailMode })}>
            <option value="off">Off - only when you press Send now</option>
            <option value="review">Review - made ready, a person presses Send</option>
            <option value="auto">Automatic at the send time</option>
          </Select>
          <Select label="From" id="dsr-mail-from" value={p.mailbox_id} onChange={(e) => set({ mailbox_id: e.target.value })}>
            <option value="">Choose your mailbox</option>
            {common.mailboxes.map((m) => <option key={m.id} value={m.id}>{m.email}</option>)}
          </Select>
          <Input label="Send time (India)" id="dsr-mail-time" type="time" value={p.send_time} onChange={(e) => set({ send_time: e.target.value })} />
          <Input label="To (comma separated)" id="dsr-mail-to" value={p.mail_to} onChange={(e) => set({ mail_to: e.target.value })} />
          <Input label="CC (comma separated)" id="dsr-mail-cc" value={p.mail_cc} onChange={(e) => set({ mail_cc: e.target.value })} />
          <Input label="Hold when the ERP values are older than (hours)" id="dsr-mail-hold" type="number" min={1} max={168} value={p.hold_after_hours}
            onChange={(e) => set({ hold_after_hours: Number(e.target.value) || 24 })} />
        </div>
        <fieldset className="mt-4 flex flex-wrap items-center gap-4">
          <legend className="mb-1.5 text-sm font-medium text-slate-700">Send on</legend>
          {DAYS.map((d, i) => (
            <label key={d} className="flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={p.send_days.includes(i)}
                onChange={(e) => set({ send_days: e.target.checked ? [...p.send_days, i].sort() : p.send_days.filter((x) => x !== i) })} />
              {d}
            </label>
          ))}
        </fieldset>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <Input label="Subject" id="dsr-mail-subject" value={p.mail_subject} placeholder={common.mail_defaults.subject} onChange={(e) => set({ mail_subject: e.target.value })} />
          <Textarea label="Text" id="dsr-mail-body" rows={5} value={p.mail_body} placeholder={common.mail_defaults.body} onChange={(e) => set({ mail_body: e.target.value })}
            hint="{name}, {date} and {company} are filled in. Empty: the standard text." />
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<Layers />} title="Sheets"
          actions={<Button size="sm" variant="secondary" onClick={() => set({ sheets: [...p.sheets, { name: `SHEET ${p.sheets.length + 1}` }] })}><Plus className="h-4 w-4" /> Add sheet</Button>} />
        <p className="mb-4 text-sm text-slate-600">A job goes on the first sheet it fits, top to bottom. Cleared jobs (out of charge, or delivered) go on the cleared sheet.</p>
        <div className="grid gap-3">
          {p.sheets.map((s, i) => (
            <SheetEditor key={i} index={i} sheet={s} last={i === p.sheets.length - 1} hasExtra={p.columns.some((c) => c.key === "cntr_in_out")}
              onChange={(ns) => set({ sheets: p.sheets.map((x, j) => (j === i ? ns : x)) })}
              onRemove={() => set({ sheets: p.sheets.filter((_, j) => j !== i) })} />
          ))}
          <div className="w-72"><Input label="Cleared sheet name (empty: they stay where they are)" id="dsr-cleared" value={p.cleared_sheet} onChange={(e) => set({ cleared_sheet: e.target.value })} /></div>
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<Columns3 />} title="Columns" />
        {lists.length > 1 && <Tabs className="mb-4" value={shown.key} onChange={setWhich} items={lists.map((l) => ({ key: l.key, label: l.label, count: l.cols.length || undefined }))} />}
        {shown.cols.length ? <ColumnEditor key={shown.key} columns={shown.cols} sources={common.sources} onChange={shown.put} /> : (
          <div className="grid gap-3">
            <InfoNote>This sheet has the same columns as the open jobs.</InfoNote>
            <div><Button size="sm" variant="secondary" onClick={() => shown.put(p.columns.map((c) => ({ ...c })))}>Give it its own columns</Button></div>
          </div>
        )}
      </Card>

      <div className="flex justify-end"><Button onClick={() => void save()} isLoading={busy}>{p.id ? "Save settings" : "Make the DSR"}</Button></div>
    </div>
  );
}
