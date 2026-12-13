// Super Admin > Platform Master Data > Duty Notifications (Product Master phase 2, 13 Dec 2026).
// The two global lists every customer's Product Master is checked against: the Duty Types (BCD, SWS,
// IGST levy ...: what parts each one has) and the government Notifications (number, issuer, which
// duty types, valid from / until, what replaced it). A notification is never deleted: it is ended on
// a date and points to its replacement, so a job that carries it still shows what it was.
// No job reads these yet (docs/knowledge/modules/product-master.md).
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  CalendarDays, CheckCircle2, CircleSlash, Clock, FileSpreadsheet, History, Layers, Pencil, Plus, ScrollText,
  Search, Sparkles, Timer, Upload,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Input, Textarea } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pagination } from "../../components/ui/Pagination";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import * as api from "../../api/productMaster";
import type { DutyNotification, DutyPart, DutyType, InUseNumber, NotificationInput, NotificationStatus, UploadResult } from "../../api/productMaster";
import { DUTY_PARTS } from "../../api/productMaster";
import { apiError } from "../../api/onboardingTemplate";
import { formatDate, formatDateTime } from "../../utils/dateTime";

const PAGE_SIZES = [10, 25, 50];
const ISSUERS = ["Customs", "Customs (Tariff)", "Integrated Tax (Rate)", "Compensation Cess (Rate)", "Customs (ADD)"];
const STATUS: Record<NotificationStatus, { label: string; cls: string; icon: ReactNode }> = {
  in_force: { label: "In force", cls: "bg-emerald-50 text-emerald-700", icon: <CheckCircle2 className="h-3.5 w-3.5" /> },
  not_yet: { label: "Starts later", cls: "bg-amber-50 text-amber-700", icon: <Clock className="h-3.5 w-3.5" /> },
  ended: { label: "Ended", cls: "bg-slate-100 text-slate-600", icon: <CircleSlash className="h-3.5 w-3.5" /> },
};
const day = (v: string | null) => (v ? formatDate(v, { year: true }) : "");
const today = () => new Date().toISOString().slice(0, 10);

function StatusPill({ s }: { s: NotificationStatus }) {
  const st = STATUS[s];
  return <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium ${st.cls}`}>{st.icon}{st.label}</span>;
}

function DutyChips({ codes, names }: { codes: string[]; names: Record<string, string> }) {
  return (
    <span className="flex w-36 flex-wrap gap-1">
      {codes.map((c) => <span key={c} title={names[c] || c} className="max-w-full truncate rounded-md bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700">{names[c] || c}</span>)}
    </span>
  );
}

export function DutyNotificationsPage() {
  const [tab, setTab] = useState<"notifications" | "duty-types">("notifications");
  const [notes, setNotes] = useState<DutyNotification[] | null>(null);
  const [duties, setDuties] = useState<DutyType[]>([]);
  const [inUse, setInUse] = useState<InUseNumber[]>([]);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [status, setStatus] = useState<"" | NotificationStatus>("");
  const [duty, setDuty] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [per, setPer] = useState(25);
  const [showInUse, setShowInUse] = useState(false);
  const [editing, setEditing] = useState<{ n?: DutyNotification; preset?: Partial<NotificationInput> } | null>(null);
  const [ending, setEnding] = useState<DutyNotification | null>(null);
  const [history, setHistory] = useState<DutyNotification | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dutyEdit, setDutyEdit] = useState<{ d?: DutyType } | null>(null);

  const load = async () => {
    try {
      const [n, d, u] = await Promise.all([api.listNotifications(), api.listDutyTypes(), api.notificationsInUse()]);
      setNotes(n); setDuties(d); setInUse(u);
    } catch (e) { setError(apiError(e, "Could not load the lists.")); }
  };
  useEffect(() => { void load(); }, []);
  useEffect(() => { setPage(1); }, [status, duty, q, per]);

  const names = useMemo(() => Object.fromEntries(duties.map((d) => [d.code, d.name])), [duties]);
  const all = notes ?? [];
  const count = (s: NotificationStatus) => all.filter((n) => n.status === s).length;
  const missing = inUse.filter((i) => !i.listed);
  const rows = all.filter((n) => (!status || n.status === status) && (!duty || n.duty_types.includes(duty))
    && (!q.trim() || `${n.number} ${n.issued_by} ${n.title} ${n.note}`.toLowerCase().includes(q.trim().toLowerCase())));
  const shown = rows.slice((page - 1) * per, page * per);
  const saved = (text: string) => { setDone(text); setError(""); void load(); };

  return (
    <AppShell title="Duty Notifications" icon={<ScrollText className="h-5 w-5" />}
      subtitle="The duty types and government notifications every customer's Product Master is checked against. Kept by Cargora, the same for all customers."
      actions={tab === "notifications" ? <>
        <Button variant="secondary" className="whitespace-nowrap" onClick={() => setUploading(true)}><Upload className="h-4 w-4" />Upload Excel</Button>
        <Button className="whitespace-nowrap" onClick={() => setEditing({})}><Plus className="h-4 w-4" />Add Notification</Button>
      </> : <Button className="whitespace-nowrap" onClick={() => setDutyEdit({})}><Plus className="h-4 w-4" />Add Duty Type</Button>}>
      <div className="grid gap-4">
        {error && <Alert>{error}</Alert>}
        {done && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{done}</p>}

        <Tabs value={tab} onChange={(k) => setTab(k as typeof tab)} items={[
          { key: "notifications", label: "Notifications", icon: <ScrollText className="h-4 w-4" />, count: all.length },
          { key: "duty-types", label: "Duty Types", icon: <Layers className="h-4 w-4" />, count: duties.length },
        ]} />

        {tab === "notifications" ? <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard tinted tone="brand" label="All Notifications" value={all.length.toLocaleString()} icon={<ScrollText className="h-5 w-5" />}
              onClick={() => setStatus("")} active={!status} />
            <StatCard tinted tone="emerald" label="In force" value={count("in_force").toLocaleString()} icon={<CheckCircle2 className="h-5 w-5" />}
              onClick={() => setStatus(status === "in_force" ? "" : "in_force")} active={status === "in_force"} />
            <StatCard tinted tone="cyan" label="Ended / starts later" value={(count("ended") + count("not_yet")).toLocaleString()} icon={<Timer className="h-5 w-5" />}
              valueCaption={`${count("ended")} ended · ${count("not_yet")} later`}
              onClick={() => setStatus(status === "ended" ? "" : "ended")} active={status === "ended"} />
            <StatCard tinted tone="amber" label="Used by Fixed value skills, not listed" value={missing.length.toLocaleString()} icon={<Sparkles className="h-5 w-5" />}
              onClick={() => setShowInUse(!showInUse)} active={showInUse} />
          </div>

          {showInUse && <InUseCard items={inUse} onAdd={(i) => setEditing({ preset: { number: i.number } })} />}

          <FilterBar onReset={status || duty || q ? () => { setStatus(""); setDuty(""); setQ(""); } : undefined}>
            <FilterField label="Duty type" width="w-60">
              <FilterSelect value={duty} onChange={(e) => setDuty(e.target.value)}>
                <option value="">All duty types</option>
                {duties.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
              </FilterSelect>
            </FilterField>
            <FilterField label="Status">
              <FilterSelect value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
                <option value="">All</option>
                <option value="in_force">In force</option>
                <option value="not_yet">Starts later</option>
                <option value="ended">Ended</option>
              </FilterSelect>
            </FilterField>
            <FilterField label="Search" width="w-72">
              <span className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Number, issuer or title…"
                  className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
              </span>
            </FilterField>
          </FilterBar>

          {notes === null ? <p className="text-sm text-slate-400">Loading…</p> : (
            <Card>
              <DataTable<DutyNotification>
                rows={shown}
                keyFor={(n) => n.id}
                headClassName="bg-slate-50"
                emptyMessage={all.length ? "No notification matches the filters." : "No notifications yet. Add one, or upload the list from Excel."}
                onRowClick={(n) => setEditing({ n })}
                columns={[
                  { header: "Notification", render: (n) => (
                    <span className="flex w-40 items-start gap-3 whitespace-normal">
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><ScrollText className="h-5 w-5" /></span>
                      <span><span className="block font-semibold text-ink">{n.number}</span>
                        <span className="block text-xs text-slate-500">{n.issued_by || "Issuer not given"}</span></span>
                    </span>) },
                  { header: "Title", render: (n) => <span className="block w-44 whitespace-normal text-slate-700">{n.title || <span className="italic text-slate-400">No title</span>}</span> },
                  { header: "Duty types", render: (n) => <DutyChips codes={n.duty_types} names={names} /> },
                  { header: "Valid", render: (n) => (
                    <span className="flex items-start gap-2 text-sm">
                      <CalendarDays className="mt-0.5 h-4 w-4 text-slate-400" />
                      <span><span className="block text-slate-800">{n.valid_from ? `From ${day(n.valid_from)}` : "From the start"}</span>
                        <span className="block text-xs text-slate-500">{n.valid_until ? `Until ${day(n.valid_until)}` : "No end date"}</span></span>
                    </span>) },
                  { header: "Status", render: (n) => (
                    <span className="grid w-32 justify-items-start gap-1 whitespace-normal">
                      <StatusPill s={n.status} />
                      {n.replaced_by && <span className="text-xs text-slate-500">Replaced by {n.replaced_by}</span>}
                    </span>) },
                  { header: "Actions", className: "text-right", render: (n) => (
                    <span className="flex justify-end gap-0.5" onClick={(e) => e.stopPropagation()}>
                      <Button size="sm" variant="ghost" title="Edit" aria-label="Edit" onClick={() => setEditing({ n })}><Pencil className="h-4 w-4" /></Button>
                      {n.status !== "ended" && <Button size="sm" variant="ghost" title="End it (replaced or withdrawn)" aria-label="End" onClick={() => setEnding(n)}><CircleSlash className="h-4 w-4" /></Button>}
                      <Button size="sm" variant="ghost" title="History" aria-label="History" onClick={() => setHistory(n)}><History className="h-4 w-4" /></Button>
                    </span>) },
                ]}
              />
              {rows.length > 0 && (
                <div className="border-t border-slate-100 px-5 py-3">
                  <Pagination page={page} pageSize={per} total={rows.length} onPageChange={setPage} noun="notifications"
                    extra={<label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
                      <FilterSelect value={per} onChange={(e) => setPer(Number(e.target.value))} className="py-1">
                        {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}</FilterSelect></label>} />
                </div>
              )}
            </Card>
          )}
          <p className="text-xs text-slate-500">
            A notification is never deleted: end it on its last day and name the one that replaced it. Jobs do not read this list yet - it is the
            reference the Product Master will be checked against.
          </p>
        </> : (
          <Card>
            <DataTable<DutyType>
              rows={duties}
              keyFor={(d) => d.code}
              headClassName="bg-slate-50"
              onRowClick={(d) => setDutyEdit({ d })}
              columns={[
                { header: "Duty type", render: (d) => (
                  <span className="flex w-72 items-start gap-3 whitespace-normal">
                    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-cyan-50 text-cyan-700"><Layers className="h-5 w-5" /></span>
                    <span><span className="block font-semibold text-ink">{d.name}</span>
                      <span className="block font-mono text-xs text-slate-500">{d.code}</span></span>
                  </span>) },
                { header: "Parts on a Bill of Entry item", render: (d) => (
                  <span className="flex flex-wrap gap-1">{DUTY_PARTS.filter((p) => d.parts.includes(p.key)).map((p) =>
                    <span key={p.key} className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">{p.label}</span>)}</span>) },
                { header: "Notifications", render: (d) => <span className="text-slate-700">{d.notifications}</span> },
                { header: "Order", render: (d) => <span className="text-slate-500">{d.sort_order}</span> },
                { header: "Status", render: (d) => (d.is_active
                  ? <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">In use</span>
                  : <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">Switched off</span>) },
                { header: "Actions", className: "text-right", render: (d) => (
                  <span onClick={(e) => e.stopPropagation()}>
                    <Button size="sm" variant="ghost" title="Edit" aria-label="Edit" onClick={() => setDutyEdit({ d })}><Pencil className="h-4 w-4" /></Button>
                  </span>) },
              ]}
            />
            <p className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
              A new duty (like AIDC in 2021) is a new row here, not a code change. The code never changes once made: product values point to it.
            </p>
          </Card>
        )}
      </div>

      {editing && <NotificationModal n={editing.n} preset={editing.preset} duties={duties} onClose={() => setEditing(null)}
        onSaved={(n, added) => { setEditing(null); saved(`${added ? "Added" : "Saved"} ${n.number}.`); }} />}
      {ending && <EndModal n={ending} all={all} onClose={() => setEnding(null)}
        onSaved={(n) => { setEnding(null); saved(`${n.number} ends on ${day(n.valid_until)}.`); }} />}
      {history && <HistoryModal n={history} all={all} onClose={() => setHistory(null)} />}
      {uploading && <UploadModal onClose={() => setUploading(false)}
        onApplied={(r) => { setUploading(false); saved(`Upload done: ${r.add} added, ${r.change} changed${r.skipped_count ? `, ${r.skipped_count} rows skipped` : ""}.`); }} />}
      {dutyEdit && <DutyTypeModal d={dutyEdit.d} onClose={() => setDutyEdit(null)}
        onSaved={(d) => { setDutyEdit(null); saved(`Saved duty type ${d.name}.`); }} />}
    </AppShell>
  );
}

function InUseCard({ items, onAdd }: { items: InUseNumber[]; onAdd: (i: InUseNumber) => void }) {
  return (
    <Card>
      <div className="border-b border-slate-100 px-5 py-3">
        <p className="font-semibold text-ink">Notification numbers Fixed value skills put on jobs today</p>
        <p className="text-xs text-slate-500">Read from the live Fixed value skills of every customer. Add the ones not listed yet - pick their duty types and dates.</p>
      </div>
      <DataTable<InUseNumber>
        rows={items}
        keyFor={(i) => i.number}
        emptyMessage="No live Fixed value skill sets a notification number."
        columns={[
          { header: "Number", render: (i) => <span className="font-semibold text-ink">{i.number}</span> },
          { header: "Written as", render: (i) => <span className="text-slate-600">{i.examples.join(", ")}</span> },
          { header: "Columns", render: (i) => <span className="block w-64 whitespace-normal text-xs text-slate-600">{i.columns.join(", ")}</span> },
          { header: "Skills", render: (i) => <span className="text-slate-700">{i.skills} <span className="text-xs text-slate-500">({i.companies} {i.companies === 1 ? "company" : "companies"})</span></span> },
          { header: "In the list", className: "text-right", render: (i) => (i.listed
            ? <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">Listed</span>
            : <Button size="sm" variant="secondary" onClick={() => onAdd(i)}><Plus className="h-4 w-4" />Add</Button>) },
        ]}
      />
    </Card>
  );
}

function NotificationModal({ n, preset, duties, onClose, onSaved }: {
  n?: DutyNotification; preset?: Partial<NotificationInput>; duties: DutyType[];
  onClose: () => void; onSaved: (n: DutyNotification, added: boolean) => void;
}) {
  const [f, setF] = useState<NotificationInput>({
    number: n?.number ?? preset?.number ?? "", issued_by: n?.issued_by ?? "", title: n?.title ?? "",
    duty_types: n?.duty_types ?? [], valid_from: n?.valid_from ?? null, valid_until: n?.valid_until ?? null,
    note: n?.note ?? "", is_active: n?.is_active ?? true,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (p: Partial<NotificationInput>) => setF((x) => ({ ...x, ...p }));
  const toggle = (code: string) => set({ duty_types: f.duty_types.includes(code) ? f.duty_types.filter((c) => c !== code) : [...f.duty_types, code] });
  const save = async () => {
    setBusy(true); setError("");
    try { onSaved(n ? await api.editNotification(n.id, f) : await api.addNotification(f), !n); }
    catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={n ? `Edit ${n.number}` : "Add a notification"} maxWidth="max-w-2xl">
      <div className="grid gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Notification number" value={f.number} onChange={(e) => set({ number: e.target.value })} placeholder="50/2017" autoFocus={!n} />
          <div>
            <Input label="Issued by" value={f.issued_by} onChange={(e) => set({ issued_by: e.target.value })} placeholder="Customs" list="notn-issuers" />
            <datalist id="notn-issuers">{ISSUERS.map((i) => <option key={i} value={i} />)}</datalist>
          </div>
        </div>
        <Input label="Title" value={f.title} onChange={(e) => set({ title: e.target.value })} placeholder="What it is about, e.g. Effective rates of BCD and IGST" />
        <div>
          <p className="mb-1.5 text-sm font-medium text-slate-700">Used for these duty types</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {duties.filter((d) => d.is_active || f.duty_types.includes(d.code)).map((d) => (
              <label key={d.code} className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm ${f.duty_types.includes(d.code) ? "border-brand-300 bg-brand-50 text-brand-800" : "border-slate-200 text-slate-700"}`}>
                <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={f.duty_types.includes(d.code)} onChange={() => toggle(d.code)} />
                {d.name}
              </label>
            ))}
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Valid from" type="date" value={f.valid_from ?? ""} onChange={(e) => set({ valid_from: e.target.value || null })} />
          <Input label="Valid until (empty = no end date)" type="date" value={f.valid_until ?? ""} onChange={(e) => set({ valid_until: e.target.value || null })} />
        </div>
        <Textarea label="Note" rows={2} value={f.note} onChange={(e) => set({ note: e.target.value })} hint="Anything the team should know, e.g. the circular it came with." />
        {n && (
          <div className="flex items-center justify-between rounded-lg border border-slate-200 px-3.5 py-2.5">
            <span className="text-sm text-slate-700">In the list <span className="block text-xs text-slate-500">Switched off = treated as ended (a wrong entry). To end a real one, use End.</span></span>
            <Toggle checked={f.is_active} onChange={() => set({ is_active: !f.is_active })} label="In the list" />
          </div>
        )}
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={save} isLoading={busy}><CheckCircle2 className="h-4 w-4" />{n ? "Save" : "Add"}</Button>
        </div>
      </div>
    </Modal>
  );
}

function EndModal({ n, all, onClose, onSaved }: {
  n: DutyNotification; all: DutyNotification[]; onClose: () => void; onSaved: (n: DutyNotification) => void;
}) {
  const [until, setUntil] = useState(today());
  const [by, setBy] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choices = all.filter((x) => x.id !== n.id && x.status !== "ended" && x.duty_types.some((c) => n.duty_types.includes(c)));
  const save = async () => {
    setBusy(true); setError("");
    try { onSaved(await api.endNotification(n.id, { valid_until: until, replaced_by_id: by || null, note })); }
    catch (e) { setError(apiError(e, "Could not end it.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={`End ${n.number}`} maxWidth="max-w-lg">
      <div className="grid gap-4">
        <p className="text-sm text-slate-600">It stays in the list as ended, so jobs that carry it still show what it was.</p>
        <Input label="Last day it applies" type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-slate-700">Replaced by</span>
          <FilterSelect value={by} onChange={(e) => setBy(e.target.value)}>
            <option value="">Nothing (withdrawn)</option>
            {choices.map((c) => <option key={c.id} value={c.id}>{c.number}{c.issued_by ? ` - ${c.issued_by}` : ""}</option>)}
          </FilterSelect>
          <span className="text-xs text-slate-500">Add the new notification first if it is not in the list yet.</span>
        </label>
        <Textarea label="Note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. GST rate change from 22 Sep 2025" />
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={save} isLoading={busy}><CircleSlash className="h-4 w-4" />End it</Button>
        </div>
      </div>
    </Modal>
  );
}

const FIELD_NAMES: Record<string, string> = {
  number: "Number", issued_by: "Issued by", title: "Title", duty_types: "Duty types", valid_from: "Valid from",
  valid_until: "Valid until", replaced_by_id: "Replaced by", note: "Note", is_active: "In the list",
};
const show = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : Array.isArray(v) ? v.join(", ") : String(v));
/** A history value as people read it: dates as dates, the replacement by its number. */
function shown(k: string, v: unknown, all: DutyNotification[]) {
  if (k === "replaced_by_id" && typeof v === "string") return all.find((x) => x.id === v)?.number ?? "another notification";
  if ((k === "valid_from" || k === "valid_until") && typeof v === "string") return day(v);
  if (k === "is_active") return v ? "Yes" : "No";
  return show(v);
}

function HistoryModal({ n, all, onClose }: { n: DutyNotification; all: DutyNotification[]; onClose: () => void }) {
  const [rows, setRows] = useState<api.NotificationChange[] | null>(null);
  useEffect(() => { void api.notificationHistory(n.id).then(setRows).catch(() => setRows([])); }, [n.id]);
  return (
    <Modal open onClose={onClose} title={`History of ${n.number}`} maxWidth="max-w-2xl">
      {rows === null ? <p className="text-sm text-slate-400">Loading…</p> : rows.length === 0 ? <p className="text-sm text-slate-500">No changes recorded.</p> : (
        <ol className="grid gap-3">
          {rows.map((c, i) => {
            const keys = Object.keys(c.after ?? {}).filter((k) => k !== "replaced_by_id" || c.after?.[k] !== c.before?.[k])
              .filter((k) => !c.before || show(c.before[k]) !== show(c.after?.[k]));
            return (
              <li key={i} className="rounded-xl border border-slate-200 px-4 py-3 text-sm">
                <p className="font-medium text-ink">{c.action === "created" ? "Added" : "Changed"} <span className="font-normal text-slate-500">by {c.by_name || "—"} · {formatDateTime(c.at)}</span></p>
                {c.note && <p className="mt-1 text-slate-600">{c.note}</p>}
                <ul className="mt-1.5 grid gap-0.5 text-xs text-slate-600">
                  {keys.map((k) => <li key={k}><span className="font-medium text-slate-700">{FIELD_NAMES[k] || k}:</span>{" "}
                    {c.before ? <>{shown(k, c.before[k], all)} → </> : null}{shown(k, c.after?.[k], all)}</li>)}
                </ul>
              </li>
            );
          })}
        </ol>
      )}
    </Modal>
  );
}

function UploadModal({ onClose, onApplied }: { onClose: () => void; onApplied: (r: UploadResult) => void }) {
  const ref = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [plan, setPlan] = useState<UploadResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pick = async (f?: File) => {
    if (ref.current) ref.current.value = "";
    if (!f) return;
    setFile(f); setPlan(null); setError(""); setBusy(true);
    try { setPlan(await api.uploadNotifications(f, false)); } catch (e) { setError(apiError(e, "Could not read that file.")); setFile(null); }
    setBusy(false);
  };
  const apply = async () => {
    if (!file) return;
    setBusy(true); setError("");
    try { onApplied(await api.uploadNotifications(file, true)); } catch (e) { setError(apiError(e, "Could not apply the upload.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title="Upload notifications from Excel" maxWidth="max-w-xl">
      <div className="grid gap-4">
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
          First sheet, one row per notification. Columns: <b>Notification</b>, <b>Duty type</b> (codes, comma separated, e.g. IGST_LEVY, COMP_CESS),
          and optionally Issued by, Title, Valid from, Valid until, Note. New ones are added, listed ones get the columns that differ; nothing is removed.
        </div>
        <input ref={ref} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" onChange={(e) => void pick(e.target.files?.[0])} />
        <Button variant="secondary" onClick={() => ref.current?.click()} isLoading={busy && !plan}><FileSpreadsheet className="h-4 w-4" />{file ? file.name : "Choose file"}</Button>
        {plan && (
          <div className="grid gap-2 text-sm">
            <div className="grid grid-cols-3 gap-2">
              <span className="rounded-lg bg-emerald-50 px-3 py-2 text-emerald-800"><b>{plan.add}</b> to add</span>
              <span className="rounded-lg bg-cyan-50 px-3 py-2 text-cyan-800"><b>{plan.change}</b> to change</span>
              <span className="rounded-lg bg-slate-100 px-3 py-2 text-slate-700"><b>{plan.same}</b> already the same</span>
            </div>
            {plan.examples_add.length > 0 && <p className="text-xs text-slate-500">Adds: {plan.examples_add.join(", ")}{plan.add > plan.examples_add.length ? " …" : ""}</p>}
            {plan.examples_change.length > 0 && <p className="text-xs text-slate-500">Changes: {plan.examples_change.join(", ")}{plan.change > plan.examples_change.length ? " …" : ""}</p>}
            {plan.skipped_count > 0 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                <p className="font-medium">{plan.skipped_count} rows skipped</p>
                <ul className="mt-1 grid gap-0.5">{plan.skipped.slice(0, 8).map((s) => <li key={s.row}>Row {s.row}: {s.reason}</li>)}</ul>
              </div>
            )}
          </div>
        )}
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={apply} isLoading={busy && !!plan} disabled={!plan || plan.add + plan.change === 0}><CheckCircle2 className="h-4 w-4" />Apply</Button>
        </div>
      </div>
    </Modal>
  );
}

function DutyTypeModal({ d, onClose, onSaved }: { d?: DutyType; onClose: () => void; onSaved: (d: DutyType) => void }) {
  const [f, setF] = useState({
    code: d?.code ?? "", name: d?.name ?? "", description: d?.description ?? "",
    parts: d?.parts ?? (["notification", "serial"] as DutyPart[]), sort_order: d?.sort_order ?? 100, is_active: d?.is_active ?? true,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (p: Partial<typeof f>) => setF((x) => ({ ...x, ...p }));
  const togglePart = (p: DutyPart) => set({ parts: f.parts.includes(p) ? f.parts.filter((x) => x !== p) : [...f.parts, p] });
  const save = async () => {
    setBusy(true); setError("");
    try {
      const { code, ...rest } = f;
      onSaved(d ? await api.editDutyType(d.code, rest) : await api.addDutyType({ code, ...rest }));
    } catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={d ? `Edit ${d.name}` : "Add a duty type"} maxWidth="max-w-lg">
      <div className="grid gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Code" value={f.code} onChange={(e) => set({ code: e.target.value.toUpperCase() })} disabled={!!d} placeholder="SAFEGUARD" />
          <Input label="Order in lists" type="number" value={String(f.sort_order)} onChange={(e) => set({ sort_order: Number(e.target.value) || 0 })} />
        </div>
        <Input label="Name" value={f.name} onChange={(e) => set({ name: e.target.value })} placeholder="Safeguard duty" />
        <Textarea label="Description" rows={2} value={f.description} onChange={(e) => set({ description: e.target.value })} />
        <div>
          <p className="mb-1.5 text-sm font-medium text-slate-700">Parts a Bill of Entry item carries for it</p>
          <div className="flex flex-wrap gap-2">
            {DUTY_PARTS.map((p) => (
              <label key={p.key} className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm ${f.parts.includes(p.key) ? "border-brand-300 bg-brand-50 text-brand-800" : "border-slate-200 text-slate-700"} ${p.key === "notification" ? "opacity-80" : "cursor-pointer"}`}>
                <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={f.parts.includes(p.key)}
                  disabled={p.key === "notification"} onChange={() => togglePart(p.key)} />
                {p.label}
              </label>
            ))}
          </div>
        </div>
        {d && (
          <div className="flex items-center justify-between rounded-lg border border-slate-200 px-3.5 py-2.5">
            <span className="text-sm text-slate-700">In use</span>
            <Toggle checked={f.is_active} onChange={() => set({ is_active: !f.is_active })} label="In use" />
          </div>
        )}
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={save} isLoading={busy}><CheckCircle2 className="h-4 w-4" />{d ? "Save" : "Add"}</Button>
        </div>
      </div>
    </Modal>
  );
}
