import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { CheckCircle2, Download, History, PencilLine, Plus, ShieldCheck, Square, Upload } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { SearchSelect, type SearchOption } from "../../components/ui/SearchSelect";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { useAuth } from "../../auth/useAuth";
import { formatDateTime } from "../../utils/dateTime";
import * as api from "../../api/fixedValueSkills";
import type { Choices, FixedValueSkill, HistoryEntry, ImportResult, SkillInput } from "../../api/fixedValueSkills";
import * as tenantsApi from "../../api/tenants";
import type { Tenant } from "../../types/tenant";

/** Master Data > Fixed value skills: "for these jobs, this field is always this value" - by Shipment Type,
 *  branch and client. A Tenant Admin or Manager approves (live at once); the SaaS Admin gives the final
 *  approval afterwards. Applied after extraction and when the ERP Excel is built (backend
 *  app/core/fixed_value_skills.py). */

const MODE_WORDS = { always: "Always", if_empty: "Only if empty" } as const;

function errorText(e: unknown, fallback: string) {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    if (typeof d === "string") return d;
  }
  return fallback;
}

function StatusPills({ s }: { s: FixedValueSkill }) {
  return (
    <span className="flex flex-wrap gap-1">
      {s.status === "live" && <Pill tone="emerald">Live</Pill>}
      {s.status === "draft" && <Pill tone="slate">Draft</Pill>}
      {s.status === "stopped" && <Pill tone="rose">Stopped</Pill>}
      {s.review === "pending" && <Pill tone="amber">Waiting for Cargora</Pill>}
      {s.review === "confirmed" && <Pill tone="brand">Confirmed by Cargora</Pill>}
      {s.review === "stopped" && <Pill tone="rose">Stopped by Cargora</Pill>}
    </span>
  );
}

function scopeText(s: FixedValueSkill) {
  return [s.template || (s.direction ? `Every ${s.direction}` : "Every Shipment Type"),
    s.branch || "All branches", s.client || "All clients"];
}

const EMPTY: SkillInput = {
  direction: "", group_id: null, branch: "", client: "", target: "field", field: "", field_display: "",
  excel_sheet: "", excel_column: "", value: "", mode: "always", note: "",
};

/** Add / edit one skill. */
function Editor({ skill, tenantId, onClose, onSaved }: {
  skill: FixedValueSkill | null; tenantId?: string; onClose: () => void; onSaved: (msg: string) => void;
}) {
  const [f, setF] = useState<SkillInput>(skill ? {
    direction: skill.direction, group_id: skill.group_id, branch: skill.branch, client: skill.client,
    target: skill.target, field: skill.field, field_display: skill.field_display, excel_sheet: skill.excel_sheet,
    excel_column: skill.excel_column, value: skill.value, mode: skill.mode, note: skill.note,
  } : EMPTY);
  const [choices, setChoices] = useState<Choices | null>(null);
  const [clients, setClients] = useState<{ name: string; jobs: number }[]>([]);
  const [clientQ, setClientQ] = useState("");
  const [screen, setScreen] = useState("");
  const [sheet, setSheet] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof SkillInput, v: string | null) => setF((x) => ({ ...x, [k]: v }));

  useEffect(() => {
    api.getChoices({ tenant_id: tenantId, group_id: f.group_id ?? undefined }).then(setChoices).catch(() => setChoices(null));
  }, [tenantId, f.group_id]);
  useEffect(() => {
    const t = setTimeout(() => {
      api.getClients({ tenant_id: tenantId, group_id: f.group_id ?? undefined, q: clientQ })
        .then(setClients).catch(() => setClients([]));
    }, 250);
    return () => clearTimeout(t);
  }, [tenantId, f.group_id, clientQ]);

  const tabs = useMemo(() => {
    const by: Record<string, { field: string; display: string }[]> = {};
    for (const x of choices?.fields ?? []) (by[x.tab || "Other"] ||= []).push(x);
    return by;
  }, [choices]);
  const sheets = useMemo(() => [...new Set((choices?.excel_columns ?? []).map((c) => c.sheet))], [choices]);
  // Field picker: every job-level field of the template, by the screen tab it is on.
  const fieldOptions = useMemo<SearchOption[]>(() => (choices?.fields ?? [])
    .filter((x) => !screen || (x.tab || "Other") === screen)
    .map((x) => ({ value: x.field, label: x.display, hint: x.display !== x.field ? `${x.tab || "Other"} · ${x.field}` : x.tab || "Other", group: x.tab || "Other" })),
  [choices, screen]);
  // Excel picker: every column, with the screen and field it reads - or "Only in the Excel".
  const columnOptions = useMemo<SearchOption[]>(() => {
    const byField = new Map((choices?.fields ?? []).map((x) => [x.field, x]));
    return (choices?.excel_columns ?? []).filter((c) => !sheet || c.sheet === sheet).map((c) => {
      const fd = byField.get(c.field);
      const from = fd ? `Screen: ${fd.tab || "Other"} › ${fd.display}` : c.field ? `Reads ${c.field}` : "Only in the Excel - not on the job screen";
      return { value: `${c.sheet}|||${c.column}`, label: c.column, hint: `${from}${c.now ? ` · now ${c.now}` : ""}`, group: c.sheet };
    });
  }, [choices, sheet]);
  const clientOptions = useMemo<SearchOption[]>(() => clients.map((c) => ({ value: c.name, label: c.name, hint: `${c.jobs} jobs` })), [clients]);
  const branchOptions = useMemo<SearchOption[]>(() => (choices?.branches ?? []).map((b) => ({ value: b, label: b })), [choices]);
  const live = skill?.status === "live";

  async function save(approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      const body = { ...f, tenant_id: tenantId ?? null, approve };
      const r = skill ? await api.editSkill(skill.id, body) : await api.createSkill(body);
      const goesLive = approve || live;
      onSaved(goesLive
        ? `Saved and live. ${r.jobs_updated} open job${r.jobs_updated === 1 ? "" : "s"} updated now; Cargora gives the final approval.`
        : "Saved as a draft. It applies once it is approved.");
    } catch (e) {
      setError(errorText(e, "The skill could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={skill ? "Change fixed value skill" : "New fixed value skill"} maxWidth="max-w-2xl">
      <div className="grid gap-4">
        <div className="grid gap-3 rounded-xl bg-slate-50 p-4 sm:grid-cols-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 sm:col-span-2">For which jobs</p>
          <Select label="Shipment Type (template)" value={f.group_id ?? ""}
            onChange={(e) => setF((x) => ({ ...x, group_id: e.target.value || null, field: "", field_display: "", excel_sheet: "", excel_column: "" }))}>
            <option value="">Every Shipment Type</option>
            {(choices?.templates ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}{t.shipment_type ? ` · ${t.shipment_type}` : ""}</option>)}
          </Select>
          {!f.group_id ? (
            <Select label="Import / Export" value={f.direction} onChange={(e) => set("direction", e.target.value)}>
              <option value="">Both</option>
              <option value="Import">Import</option>
              <option value="Export">Export</option>
            </Select>
          ) : <div />}
          <SearchSelect label="Branch" placeholder="All branches - type to search" value={f.branch} allowFree
            options={branchOptions} onChange={(v) => set("branch", v)} />
          <SearchSelect label="Client" placeholder="All clients - type to search" value={f.client} allowFree
            options={clientOptions} onQuery={setClientQ} onChange={(v) => set("client", v)} />
        </div>

        <div className="grid gap-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Where the value goes</p>
          <Tabs value={f.target} onChange={(k) => set("target", k)}
            items={[{ key: "field", label: "A field on the job screen" }, { key: "excel", label: "An ERP Excel column" }]} />
          {f.target === "field" ? (
            f.group_id ? (
              <div className="grid gap-3 sm:grid-cols-[14rem_1fr]">
                <Select label="Screen" value={screen} onChange={(e) => setScreen(e.target.value)}>
                  <option value="">All screens</option>
                  {Object.keys(tabs).map((t) => <option key={t} value={t}>{t}</option>)}
                </Select>
                <SearchSelect label="Field" placeholder="Type to search a field…" value={f.field} options={fieldOptions}
                  emptyText="No field matches - try All screens"
                  onChange={(v) => {
                    const hit = (choices?.fields ?? []).find((x) => x.field === v);
                    setF((x) => ({ ...x, field: v, field_display: hit?.display ?? v }));
                  }} />
              </div>
            ) : (
              <Input label="Field name (as in the template)" value={f.field}
                onChange={(e) => setF((x) => ({ ...x, field: e.target.value, field_display: e.target.value }))} />
            )
          ) : f.group_id ? (
            <div className="grid gap-3 sm:grid-cols-[14rem_1fr]">
              <Select label="Sheet" value={sheet} onChange={(e) => setSheet(e.target.value)}>
                <option value="">All sheets</option>
                {sheets.map((t) => <option key={t} value={t}>{t}</option>)}
              </Select>
              <SearchSelect label="Excel column" placeholder="Type to search a column or screen…"
                value={f.excel_sheet && f.excel_column ? `${f.excel_sheet}|||${f.excel_column}` : ""}
                options={columnOptions} emptyText="No column matches - try All sheets"
                onChange={(v) => {
                  const [sh, column] = v.split("|||");
                  setF((x) => ({ ...x, excel_sheet: v ? sh ?? "" : "", excel_column: v ? column ?? "" : "" }));
                }} />
            </div>
          ) : (
            <p className="text-sm text-slate-500">An Excel column belongs to one Shipment Type: pick it above.</p>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Input label="Value" value={f.value} onChange={(e) => set("value", e.target.value)} />
          <Select label="How" value={f.mode} onChange={(e) => set("mode", e.target.value)}>
            <option value="always">Always - replaces what the documents give</option>
            <option value="if_empty">Only if empty - when the documents give nothing</option>
          </Select>
        </div>
        <Textarea label="Why (optional)" rows={2} value={f.note} onChange={(e) => set("note", e.target.value)}
          placeholder="e.g. Nokia's insurance rate from the 2026 contract" />
        <p className="text-xs text-slate-500">
          A value an operator types on a job always wins. Jobs not sent to the ERP yet follow a change at once.
        </p>
        {error && <p className="text-sm text-rose-700">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          {!live && <Button variant="secondary" onClick={() => save(false)} disabled={busy}>Save as draft</Button>}
          <Button onClick={() => save(true)} isLoading={busy} disabled={busy}>
            <CheckCircle2 className="h-4 w-4" /> {live ? "Save (stays live)" : "Save and approve"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function HistoryModal({ skill, onClose }: { skill: FixedValueSkill; onClose: () => void }) {
  const [rows, setRows] = useState<HistoryEntry[] | null>(null);
  useEffect(() => { api.getHistory(skill.id).then(setRows).catch(() => setRows([])); }, [skill.id]);
  const words: Record<string, string> = { created: "Created", edited: "Changed", approved: "Approved - live",
    stopped: "Stopped", confirmed: "Final approval by Cargora", restarted: "Switched on again" };
  return (
    <Modal open onClose={onClose} title={`History · ${skill.field_display || skill.excel_column || skill.field}`} maxWidth="max-w-xl">
      {rows === null ? <p className="text-sm text-slate-500">Loading…</p> : (
        <ol className="grid gap-2">
          {rows.map((h, i) => {
            const was = h.before?.value;
            const now = h.after?.value;
            return (
              <li key={i} className="grid gap-1 rounded-lg border border-slate-200 p-3 text-sm">
                <span className="font-medium text-slate-900">{words[h.action] ?? h.action}</span>
                <span className="text-xs text-slate-500">{formatDateTime(h.at)} · {h.by || "—"}</span>
                {h.action === "edited" && was !== now && (
                  <span className="font-mono text-xs"><s className="text-rose-600">{was || "(empty)"}</s> → <span className="text-emerald-700">{now || "(empty)"}</span></span>
                )}
                {h.note && <span className="text-xs text-slate-600">{h.note}</span>}
              </li>
            );
          })}
        </ol>
      )}
    </Modal>
  );
}

function UploadModal({ tenantId, onClose, onDone }: { tenantId?: string; onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [approve, setApprove] = useState(true);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api.uploadSheet(file, approve, tenantId));
      onDone();
    } catch (e) {
      setError(errorText(e, "The sheet could not be read."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="Upload fixed value skills" maxWidth="max-w-lg">
      <div className="grid gap-3 text-sm">
        <p className="text-slate-600">
          Use the sheet from <b>Download Excel</b>: one row per skill. A row with the same Shipment Type, branch, client
          and field as a skill already there changes its value; any other row adds a skill.
        </p>
        <input type="file" accept=".xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" />
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={approve} onChange={(e) => setApprove(e.target.checked)} />
          Approve them - live at once (else they are saved as drafts)
        </label>
        {error && <p className="text-rose-700">{error}</p>}
        {result && (
          <div className="grid gap-1 rounded-lg bg-slate-50 p-3">
            <span><b>{result.created}</b> added · <b>{result.changed}</b> changed · {result.jobs_updated} open jobs updated</span>
            {result.errors.map((e) => <span key={e.row} className="text-rose-700">Row {e.row}: {e.error}</span>)}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Close</Button>
          <Button onClick={run} disabled={!file || busy} isLoading={busy}><Upload className="h-4 w-4" /> Upload</Button>
        </div>
      </div>
    </Modal>
  );
}

export function FixedValueSkillsPage() {
  const { user } = useAuth();
  const isSA = user?.role === "super_admin";
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState<string>("");
  const [skills, setSkills] = useState<FixedValueSkill[] | null>(null);
  const [tab, setTab] = useState<string>(isSA ? "review" : "live");
  const [template, setTemplate] = useState("");
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<FixedValueSkill | null | "new">(null);
  const [history, setHistory] = useState<FixedValueSkill | null>(null);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  useEffect(() => { if (isSA) tenantsApi.listTenants().then(setTenants).catch(() => setTenants([])); }, [isSA]);

  function load() {
    api.listSkills({ tenant_id: tenantId || undefined }).then((r) => setSkills(r.skills)).catch(() => setSkills([]));
  }
  useEffect(load, [tenantId]);

  async function run(s: FixedValueSkill, action: "approve" | "stop" | "confirm") {
    if (action === "stop" && !window.confirm("Stop this skill? Jobs not sent yet get back the value the documents gave.")) return;
    try {
      const r = await api.act(s.id, action);
      const n = r.jobs_updated ?? 0;
      setMessage({ kind: "ok", text: action === "confirm" ? "Final approval given."
        : `${action === "stop" ? "Stopped" : "Live"} - ${n} open job${n === 1 ? "" : "s"} updated.` });
      load();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e, "That did not work. Try again.") });
    }
  }

  const all = skills ?? [];
  const counts = {
    review: all.filter((s) => s.review === "pending").length,
    live: all.filter((s) => s.status === "live").length,
    draft: all.filter((s) => s.status === "draft").length,
    stopped: all.filter((s) => s.status === "stopped").length,
  };
  const templates = Array.from(new Set(all.map((s) => s.template).filter(Boolean))).sort();
  const shown = all.filter((s) => (tab === "review" ? s.review === "pending" : s.status === tab)
    && (!template || s.template === template)
    && (!search || `${s.field_display} ${s.field} ${s.excel_column} ${s.client} ${s.branch} ${s.value}`
      .toLowerCase().includes(search.toLowerCase())));
  const mine = (s: FixedValueSkill) => isSA || s.level === "customer";

  const columns: Column<FixedValueSkill>[] = [
    { header: "For", render: (s) => {
      const [t, b, c] = scopeText(s);
      return (
        <span className="grid gap-0.5 text-sm">
          <span className="font-medium text-slate-900">{c}</span>
          <span className="text-xs text-slate-500">{t} · {b}{isSA && !tenantId ? ` · ${s.customer}` : ""}</span>
        </span>
      );
    } },
    { header: "Goes to", render: (s) => s.target === "field"
      ? <span className="text-sm">{s.field_display || s.field}</span>
      : <span className="text-sm">Excel · {s.excel_sheet} / {s.excel_column}</span> },
    { header: "Value", render: (s) => <span className="font-mono text-sm font-semibold text-slate-900">{s.value || <i className="font-sans text-slate-400">empty</i>}</span> },
    { header: "How", render: (s) => <span className="text-sm text-slate-600">{MODE_WORDS[s.mode]}</span> },
    { header: "Status", render: (s) => <StatusPills s={s} /> },
    { header: "Jobs", render: (s) => <span className="text-sm text-slate-600">{s.jobs}</span> },
    { header: "", className: "text-right", render: (s) => (
      <span className="flex justify-end gap-1">
        {isSA && s.review === "pending" && (
          <Button size="sm" variant="secondary" onClick={() => run(s, "confirm")}><ShieldCheck className="h-4 w-4" /> Final approval</Button>
        )}
        {mine(s) && s.status !== "live" && s.review !== "stopped" && (
          <Button size="sm" variant="secondary" onClick={() => run(s, "approve")}><CheckCircle2 className="h-4 w-4" /> Approve</Button>
        )}
        {mine(s) && s.status === "live" && (
          <Button size="sm" variant="ghost" onClick={() => run(s, "stop")}><Square className="h-4 w-4" /> Stop</Button>
        )}
        {mine(s) && <Button size="sm" variant="ghost" onClick={() => setEditing(s)}><PencilLine className="h-4 w-4" /></Button>}
        <Button size="sm" variant="ghost" onClick={() => setHistory(s)}><History className="h-4 w-4" /></Button>
      </span>
    ) },
  ];

  const canDownload = !isSA || !!tenantId;
  return (
    <AppShell
      title="Fixed value skills"
      subtitle="For these jobs, this field is always this value - by Shipment Type, branch and client. Applied after extraction and in the ERP Excel, also on jobs sent without review."
      actions={
        <div className="flex flex-wrap gap-2">
          {canDownload && <Button variant="secondary" onClick={() => api.downloadSheet(tenantId || undefined)}><Download className="h-4 w-4" /> Download Excel</Button>}
          {canDownload && <Button variant="secondary" onClick={() => setUploading(true)}><Upload className="h-4 w-4" /> Upload Excel</Button>}
          <Button variant="accent" onClick={() => setEditing("new")}><Plus className="h-4 w-4" /> Add skill</Button>
        </div>
      }
    >
      <div className="grid gap-4">
        {message && (
          <p className={`rounded-lg px-4 py-2 text-sm ${message.kind === "ok" ? "bg-emerald-50 text-emerald-800" : "bg-rose-50 text-rose-800"}`}>{message.text}</p>
        )}
        <Tabs value={tab} onChange={setTab} items={[
          ...(isSA ? [{ key: "review", label: "Waiting for final approval", count: counts.review }] : []),
          { key: "live", label: "Live", count: counts.live },
          { key: "draft", label: "Drafts", count: counts.draft },
          { key: "stopped", label: "Stopped", count: counts.stopped },
        ]} />
        <FilterBar onReset={() => { setTemplate(""); setSearch(""); }}>
          {isSA && (
            <FilterField label="Customer">
              <FilterSelect value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
                <option value="">All customers</option>
                {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </FilterSelect>
            </FilterField>
          )}
          <FilterField label="Shipment Type">
            <FilterSelect value={template} onChange={(e) => setTemplate(e.target.value)}>
              <option value="">All</option>
              {templates.map((t) => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Search" width="w-64">
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Field, client, value…"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
          </FilterField>
        </FilterBar>
        <Card>
          <DataTable<FixedValueSkill> columns={columns} rows={shown} keyFor={(s) => s.id}
            emptyMessage={skills === null ? "Loading…" : tab === "review" ? "Nothing waiting for the final approval."
              : "No skills here yet. Add skill sets a value for a Shipment Type, a branch or a client."} />
        </Card>
      </div>
      {editing && (
        <Editor skill={editing === "new" ? null : editing} tenantId={tenantId || undefined} onClose={() => setEditing(null)}
          onSaved={(msg) => { setEditing(null); setMessage({ kind: "ok", text: msg }); load(); }} />
      )}
      {history && <HistoryModal skill={history} onClose={() => setHistory(null)} />}
      {uploading && <UploadModal tenantId={tenantId || undefined} onClose={() => setUploading(false)} onDone={load} />}
    </AppShell>
  );
}
