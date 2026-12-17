/** Tenant Admin > Daily Status Report (17 Dec 2026): one customer's DSR - the customer's open shipments in
 *  their own Excel layout. Live IMPEX is read every night with the spare login (read only); the page shows the
 *  jobs, the last reads, the settings (which jobs, run time, sheets) and downloads the Excel.
 *  Backend: app/api/v1/dsr.py, app/core/dsr.py. First customer: JUSDA (Sea Import, Chennai). */
import { useEffect, useState } from "react";
import { CheckCircle2, ClipboardList, Download, History, Layers, Plus, RefreshCw, Settings, Trash2, TriangleAlert } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { Input, Select } from "../../components/ui/Input";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, StatusBadge } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import * as api from "../../api/dsr";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";

const SHIPMENT_TYPES = ["Sea Import", "Air Import", "Sea Export", "Air Export"];
const list = (xs?: string[]) => (xs ?? []).join(", ");
const unlist = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

function SheetEditor({ sheet, last, onChange, onRemove }: {
  sheet: api.DsrSheet; last: boolean; onChange: (s: api.DsrSheet) => void; onRemove: () => void;
}) {
  const id = sheet.name.toLowerCase().replace(/\W+/g, "-");
  return (
    <Card className="grid gap-3 p-4">
      <div className="flex items-end gap-3">
        <div className="flex-1"><Input label="Sheet name" id={`${id}-name`} value={sheet.name} onChange={(e) => onChange({ ...sheet, name: e.target.value })} /></div>
        <Button variant="secondary" size="sm" onClick={onRemove} aria-label={`Remove ${sheet.name}`}><Trash2 className="h-4 w-4" /></Button>
      </div>
      {last && <p className="text-xs text-slate-500">The last sheet takes every job no sheet above it took.</p>}
      <div className="grid gap-3 md:grid-cols-3">
        <Input label="Importer contains (any of, comma separated)" id={`${id}-imp`} value={list(sheet.importer_contains)}
          onChange={(e) => onChange({ ...sheet, importer_contains: unlist(e.target.value) })} />
        <Input label="B/E Heading or importer branch contains" id={`${id}-also`} value={list(sheet.also_contains)}
          onChange={(e) => onChange({ ...sheet, also_contains: unlist(e.target.value) })} />
        <Input label="… and does not contain" id={`${id}-not`} value={list(sheet.not_contains)}
          onChange={(e) => onChange({ ...sheet, not_contains: unlist(e.target.value) })} />
        <Input label="Consignee name shown" id={`${id}-cons`} value={sheet.consignee ?? ""} placeholder="The importer's name"
          onChange={(e) => onChange({ ...sheet, consignee: e.target.value })} />
        <Input label="Department" id={`${id}-dept`} value={sheet.department ?? ""} placeholder="From the B/E Heading"
          onChange={(e) => onChange({ ...sheet, department: e.target.value })} />
        <Input label="Delivery place" id={`${id}-place`} value={sheet.delivery_place ?? ""} placeholder="The importer's branch"
          onChange={(e) => onChange({ ...sheet, delivery_place: e.target.value })} />
      </div>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600"
          checked={(sheet.extra ?? []).includes("cntr_in_out")}
          onChange={(e) => onChange({ ...sheet, extra: e.target.checked ? ["cntr_in_out"] : [] })} />
        Add the "CNTR - IN/OUT" column on this sheet
      </label>
    </Card>
  );
}

function SettingsForm({ start, isNew, onSaved, onError }: {
  start: api.DsrProfile; isNew: boolean; onSaved: (p: api.DsrProfile) => void; onError: (s: string) => void;
}) {
  const [p, setP] = useState<api.DsrProfile>(start);
  const [busy, setBusy] = useState(false);
  useEffect(() => setP(start), [start]);
  const set = (patch: Partial<api.DsrProfile>) => setP({ ...p, ...patch });
  const save = async () => {
    setBusy(true);
    try { onSaved(await api.saveDsr(p)); } catch (e) { onError(apiError(e, "Could not save the DSR settings.")); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-6">
      <Card className="p-5">
        <SectionHeading icon={<Settings />} title="Which jobs" />
        <div className="grid gap-4 md:grid-cols-3">
          <Input label="DSR name (used in the file name)" id="dsr-name" value={p.name} onChange={(e) => set({ name: e.target.value })} />
          <Input label="ERP customer starts with" id="dsr-customer" value={p.customer} onChange={(e) => set({ customer: e.target.value })} />
          <Select label="Shipment Type" id="dsr-type" value={p.stream} onChange={(e) => set({ stream: e.target.value })}>
            {SHIPMENT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </Select>
          <Input label="Branch codes (comma separated)" id="dsr-branches" value={list(p.branches)} placeholder="MAA"
            onChange={(e) => set({ branches: unlist(e.target.value).map((b) => b.toUpperCase()) })} />
          <Input label="Jobs from (job date)" id="dsr-from" type="date" value={p.jobs_from ?? ""} onChange={(e) => set({ jobs_from: e.target.value || null })} />
          <Input label="Cleared sheet keeps jobs cleared from" id="dsr-cleared-from" type="date" value={p.cleared_from ?? ""}
            onChange={(e) => set({ cleared_from: e.target.value || null })} />
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<RefreshCw />} title="Night read from Live IMPEX" />
        <p className="mb-4 text-sm text-slate-600">Every night the robot opens each open job of this DSR in Live IMPEX with the spare login and reads it - it only reads, never saves. Live IMPEX is down for maintenance from 00:30 to 01:30.</p>
        <div className="flex flex-wrap items-end gap-6">
          <div className="w-40"><Input label="Run time (India)" id="dsr-time" type="time" value={p.run_time} onChange={(e) => set({ run_time: e.target.value })} /></div>
          <div className="flex items-center gap-3 pb-2">
            <Toggle checked={p.enabled} onChange={() => set({ enabled: !p.enabled })} label="Read every night" />
            <span className="text-sm text-slate-700">{p.enabled ? "Reads every night" : "Off - reads only when you press Read now"}</span>
          </div>
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<Layers />} title="Sheets"
          actions={<Button size="sm" variant="secondary" onClick={() => set({ sheets: [...p.sheets, { name: `SHEET ${p.sheets.length + 1}` }] })}><Plus className="h-4 w-4" /> Add sheet</Button>} />
        <p className="mb-4 text-sm text-slate-600">A job goes on the first sheet it fits, top to bottom. Cleared jobs (OOC done, or delivered) go on the cleared sheet.</p>
        <div className="grid gap-3">
          {p.sheets.map((s, i) => (
            <SheetEditor key={i} sheet={s} last={i === p.sheets.length - 1}
              onChange={(ns) => set({ sheets: p.sheets.map((x, j) => (j === i ? ns : x)) })}
              onRemove={() => set({ sheets: p.sheets.filter((_, j) => j !== i) })} />
          ))}
          <div className="w-72"><Input label="Cleared sheet name" id="dsr-cleared" value={p.cleared_sheet} onChange={(e) => set({ cleared_sheet: e.target.value })} /></div>
        </div>
      </Card>

      <div className="flex justify-end"><Button onClick={save} isLoading={busy}>{isNew ? "Set up the DSR" : "Save settings"}</Button></div>
    </div>
  );
}

export function DsrPage() {
  const [state, setState] = useState<api.DsrState | null>(null);
  const [tab, setTab] = useState("jobs");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState("");
  const load = () => api.getDsr().then(setState).catch((e) => setError(apiError(e, "Could not load the DSR.")));
  useEffect(() => { void load(); }, []);

  const p = state?.profile;
  const cleared = p ? state?.counts?.[p.cleared_sheet] ?? 0 : 0;
  const last = state?.runs?.[0];

  const download = async () => {
    setBusy("excel");
    try { await api.downloadDsr(); } catch (e) { setError(apiError(e, "Could not make the Excel.")); } finally { setBusy(""); }
  };
  const readNow = async () => {
    setBusy("read");
    try { await api.readNow(); setInfo("Asked the ERP server to read the open jobs now - it starts within a minute when the robot is free."); void load(); }
    catch (e) { setError(apiError(e, "Could not start a read.")); } finally { setBusy(""); }
  };

  return (
    <AppShell title="Daily Status Report" icon={<ClipboardList className="h-6 w-6" />}
      subtitle="A customer's open shipments in their own Excel layout - read from Live IMPEX every night.">
      <div className="grid gap-6">
        {error && <Alert>{error}</Alert>}
        {info && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{info}</p>}

        {state && !p && (
          <>
            <Card className="p-5 text-sm text-slate-600">No DSR yet. These starting settings copy JUSDA's DSR (Sea Import, Chennai) - change what you need and set it up. Nothing is read until you switch the night read on or press Read now.</Card>
            <SettingsForm start={state.defaults} isNew onError={setError} onSaved={() => { setInfo("DSR set up."); setError(""); void load(); }} />
          </>
        )}

        {p && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm text-slate-600">
                <span className="font-semibold text-ink">{p.name}</span>
                <span>· {p.customer} · {p.stream} · {list(p.branches) || "all branches"}</span>
                {p.enabled ? <Pill tone="emerald">Night read {p.run_time}</Pill> : <Pill>Night read off</Pill>}
              </div>
              <div className="flex gap-2">
                <Button variant="secondary" onClick={readNow} isLoading={busy === "read"}><RefreshCw className="h-4 w-4" /> Read now</Button>
                <Button onClick={download} isLoading={busy === "excel"}><Download className="h-4 w-4" /> Download Excel</Button>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <StatCard tinted tone="brand" label="Open jobs" value={(state?.live ?? 0).toLocaleString("en-IN")} icon={<ClipboardList className="h-5 w-5" />} />
              <StatCard tinted tone="emerald" label="Read from Live IMPEX" value={(state?.read ?? 0).toLocaleString("en-IN")} icon={<CheckCircle2 className="h-5 w-5" />} />
              <StatCard tinted tone="amber" label="Could not be read" value={(state?.failed ?? 0).toLocaleString("en-IN")} icon={<TriangleAlert className="h-5 w-5" />} />
              <StatCard tinted tone="cyan" label="Cleared" value={cleared.toLocaleString("en-IN")} icon={<CheckCircle2 className="h-5 w-5" />}
                valueCaption={last?.finished_at ? `Last read ${formatDateTime(last.finished_at)}` : "Not read yet"} />
            </div>

            <Tabs value={tab} onChange={(k) => { setTab(k); setInfo(""); }} items={[
              { key: "jobs", label: "Jobs", icon: <ClipboardList className="h-4 w-4" /> },
              { key: "reads", label: "Night reads", icon: <History className="h-4 w-4" /> },
              { key: "settings", label: "Settings", icon: <Settings className="h-4 w-4" /> },
            ]} />

            {tab === "jobs" && (
              <Card className="p-5">
                <DataTable rows={state?.jobs ?? []} keyFor={(j) => j.ref} emptyMessage="No jobs for this DSR in the ERP job register yet."
                  columns={[
                    { header: "Job", render: (j) => <span className="font-mono text-xs">{j.ref}</span> },
                    { header: "Job date", render: (j) => <span className="text-slate-600">{j.job_date ?? ""}</span> },
                    { header: "Sheet", render: (j) => <span className="text-slate-700">{j.sheet}</span> },
                    { header: "Consignee", render: (j) => j.consignee },
                    { header: "BOE", render: (j) => <span className="text-slate-600">{j.be_no}</span> },
                    { header: "Status", render: (j) => <span className="text-slate-700">{j.status}</span> },
                    { header: "Live IMPEX", render: (j) => j.read_at ? <span className="text-xs text-slate-500">{formatDateTime(j.read_at)}</span>
                      : j.read_error ? <span title={j.read_error}><StatusBadge status="Read failed" /></span> : <Pill>Not read</Pill> },
                  ]} />
              </Card>
            )}

            {tab === "reads" && (
              <Card className="p-5">
                <DataTable rows={state?.runs ?? []} keyFor={(r) => r.id} emptyMessage="No read yet."
                  columns={[
                    { header: "Started", render: (r) => r.created_at ? formatDateTime(r.created_at) : "" },
                    { header: "How", render: (r) => (r.trigger === "manual" ? "Read now" : "Night read") },
                    { header: "Result", render: (r) => <StatusBadge status={r.status === "done" ? "Done" : r.status === "failed" ? "Failed" : r.status === "running" ? "Running" : "Waiting"} /> },
                    { header: "Jobs", render: (r) => <span className="text-slate-600">{r.counts.jobs !== undefined ? `${r.counts.read ?? 0} of ${r.counts.jobs} read` : ""}</span> },
                    { header: "Note", render: (r) => <span className="text-xs text-slate-500">{r.error}</span> },
                  ]} />
              </Card>
            )}

            {tab === "settings" && (
              <SettingsForm start={p} isNew={false} onError={setError}
                onSaved={() => { setInfo("Settings saved."); setError(""); void load(); }} />
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}
