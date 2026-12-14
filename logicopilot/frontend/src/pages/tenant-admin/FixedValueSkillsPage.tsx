import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import axios from "axios";
import {
  ArrowDown, ArrowRight, ArrowUp, ArrowUpDown, Bot, Building2, Check, CheckCircle2, Circle, CirclePause, Clock3, Download, FileSpreadsheet,
  History, Info, Layers, Lightbulb, Monitor, PencilLine, Play, Plus, Save, Search, Trash2, Upload, Users, X,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card, StatCard } from "../../components/ui/Card";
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
import type { Choices, FixedValueSkill, HistoryEntry, ImportResult, SkillInput, Suggestion } from "../../api/fixedValueSkills";
import * as tenantsApi from "../../api/tenants";
import type { Tenant } from "../../types/tenant";

/** Fixed value skills: "for these jobs, this field is always this value" - by Shipment Type, branch and client.
 *  A Tenant Admin or Manager approves: live at once, no Cargora approval (13 Dec 2026). Shown in the Skills
 *  portal (/my-skills/fixed) and Skill Studio (/skills/fixed) - FixedValueSkillsView. Applied after extraction
 *  and when the ERP Excel is built (backend app/core/fixed_value_skills.py). */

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
    <span className="grid justify-items-start gap-1">
      {s.status === "live" && <Pill tone="emerald">Live</Pill>}
      {s.status === "draft" && <Pill tone="slate">Draft</Pill>}
      {s.status === "stopped" && <Pill tone="rose">Stopped</Pill>}
      {s.review === "stopped" && <Pill tone="rose">Stopped by Cargora</Pill>}
    </span>
  );
}

const EMPTY: SkillInput = {
  direction: "", group_id: null, branch: "", client: "", target: "field", field: "", field_display: "",
  excel_sheet: "", excel_column: "", value: "", mode: "always", note: "",
};

/** Add / edit one skill. */
function Editor({ skill, draft, tenantId, onClose, onSaved }: {
  skill: FixedValueSkill | null; draft?: Partial<SkillInput>; tenantId?: string; onClose: () => void; onSaved: (msg: string) => void;
}) {
  const [f, setF] = useState<SkillInput>(skill ? {
    direction: skill.direction, group_id: skill.group_id, branch: skill.branch, client: skill.client,
    target: skill.target, field: skill.field, field_display: skill.field_display, excel_sheet: skill.excel_sheet,
    excel_column: skill.excel_column, value: skill.value, mode: skill.mode, note: skill.note,
  } : { ...EMPTY, ...draft });
  const [choices, setChoices] = useState<Choices | null>(null);
  const [clients, setClients] = useState<{ name: string; jobs: number }[]>([]);
  const [clientQ, setClientQ] = useState("");
  const [screen, setScreen] = useState("");
  const [sheet, setSheet] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // An operator's save is approved at once (live) - no draft step for them (14 Dec 2026).
  const operator = useAuth().user?.role === "operator";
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
    .map((x) => ({ value: x.field, label: x.display,
      hint: [x.tab || "Other", x.lines ? "every item line" : "", x.display !== x.field ? x.field : ""].filter(Boolean).join(" · "),
      group: x.tab || "Other" })),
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
  // ERP-screen picker: the fields the ERP script types that the Excel does not carry.
  const erpOptions = useMemo<SearchOption[]>(() => (choices?.erp_fields ?? []).map((x) => ({
    value: x.field, label: x.display,
    hint: [x.display !== x.field ? x.field : "", x.on_screen ? "also on the job screen" : "only on the ERP screen",
      x.lines ? "every item line" : "", x.script].filter(Boolean).join(" · "),
  })), [choices]);
  const lineField = f.target === "field" && !!(choices?.fields ?? []).find((x) => x.field === f.field)?.lines;
  const clientOptions = useMemo<SearchOption[]>(() => clients.map((c) => ({ value: c.name, label: c.name, hint: `${c.jobs} jobs` })), [clients]);
  const branchOptions = useMemo<SearchOption[]>(() => (choices?.branches ?? []).map((b) => ({ value: b, label: b })), [choices]);
  const live = skill?.status === "live";
  function pickTarget(t: string) {
    setF((x) => (x.target === t ? x : { ...x, target: t as SkillInput["target"], field: "", field_display: "", excel_sheet: "", excel_column: "" }));
  }

  async function save(approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      const body = { ...f, tenant_id: tenantId ?? null, approve };
      const r = skill ? await api.editSkill(skill.id, body) : await api.createSkill(body);
      const goesLive = approve || live || operator;
      onSaved(goesLive
        ? `Saved and live. ${r.jobs_updated} open job${r.jobs_updated === 1 ? "" : "s"} updated now.`
        : "Saved as a draft. It applies once it is approved.");
    } catch (e) {
      setError(errorText(e, "The skill could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  const tpl = (choices?.templates ?? []).find((t) => t.id === f.group_id);
  const scopeDone = true;
  const targetDone = f.target === "excel" ? !!(f.excel_sheet && f.excel_column) : !!f.field;
  const valueDone = targetDone && f.value.trim() !== "";
  const where = f.target === "excel" ? `${f.excel_sheet} / ${f.excel_column}` : (f.field_display || f.field);
  const forWhom = [f.client || "all clients", tpl ? tpl.name : f.direction ? `every ${f.direction}` : "every Shipment Type",
    f.branch || "all branches"].join(" · ");
  const refs = [useRef<HTMLDivElement>(null), useRef<HTMLDivElement>(null), useRef<HTMLDivElement>(null), useRef<HTMLDivElement>(null)];
  const steps = [
    { title: "Scope", sub: "For which jobs?", done: scopeDone },
    { title: "Target", sub: "Where the value goes?", done: targetDone },
    { title: "Value & rule", sub: "What value and how?", done: valueDone },
    { title: "Review", sub: "Confirm and save", done: false },
  ];

  return (
    <Modal open onClose={onClose} title={skill ? "Change fixed value skill" : "Add fixed value skill"} maxWidth="max-w-5xl">
      <div className="grid gap-6 md:grid-cols-[13rem_1fr]">
        <nav aria-label="Steps" className="hidden md:block">
          <ol className="sticky top-0 grid gap-1">
            {steps.map((st, i) => (
              <li key={st.title}>
                <button type="button" onClick={() => refs[i].current?.scrollIntoView({ behavior: "smooth", block: "start" })}
                  className="flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left hover:bg-slate-50">
                  <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold ${
                    st.done ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-slate-300 text-slate-600"}`}>
                    {st.done ? <Check className="h-4 w-4" /> : i + 1}
                  </span>
                  <span className="grid">
                    <span className="text-sm font-semibold text-ink">{st.title}</span>
                    <span className="text-xs text-slate-500">{st.sub}</span>
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </nav>

        <div className="grid gap-5">
          <p className="text-sm text-slate-500">Set a fixed value for a field and apply it to the jobs you choose.</p>

          <Section n={1} title="Scope - for which jobs?" sub="Leave a level on All to apply to every job." boxRef={refs[0]}>
            <div className="grid gap-3 sm:grid-cols-2">
              <Select label="Shipment Type (template)" value={f.group_id ?? ""}
                onChange={(e) => setF((x) => ({ ...x, group_id: e.target.value || null, field: "", field_display: "", excel_sheet: "", excel_column: "" }))}>
                <option value="">All Shipment Types</option>
                {(choices?.templates ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}{t.shipment_type ? ` · ${t.shipment_type}` : ""}</option>)}
              </Select>
              {!f.group_id ? (
                <Select label="Import / Export" value={f.direction} onChange={(e) => set("direction", e.target.value)}>
                  <option value="">Both</option>
                  <option value="Import">Import</option>
                  <option value="Export">Export</option>
                </Select>
              ) : (
                <div className="flex flex-col gap-1.5">
                  <span className="text-sm font-medium text-slate-700">Import / Export</span>
                  <span className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-600">Set by the template</span>
                </div>
              )}
              <SearchSelect label="Branch" placeholder="All branches - type to search" value={f.branch} allowFree
                options={branchOptions} onChange={(v) => set("branch", v)} />
              <SearchSelect label="Client" placeholder="All clients - type to search" value={f.client} allowFree
                options={clientOptions} onQuery={setClientQ} onChange={(v) => set("client", v)} />
            </div>
          </Section>

          <Section n={2} title="Where does the value go?" sub="Choose where this fixed value is applied." boxRef={refs[1]}>
            <div className="grid gap-3 sm:grid-cols-3">
              <TargetCard on={f.target === "field"} onPick={() => pickTarget("field")} icon={<Monitor className="h-6 w-6 text-brand-600" />}
                title="A field on the job screen" example="e.g. Insurance Rate (%)" />
              <TargetCard on={f.target === "excel"} onPick={() => pickTarget("excel")} icon={<FileSpreadsheet className="h-6 w-6 text-emerald-600" />}
                title="An ERP Excel column" example="e.g. IGST_LevyNotn" />
              <TargetCard on={f.target === "erp"} onPick={() => pickTarget("erp")} icon={<Bot className="h-6 w-6 text-violet-600" />}
                title="An ERP-screen field" example="e.g. a field the robot types in Live IMPEX" />
            </div>
          </Section>

          <Section n={3} title="Value & rule" sub="Pick the field, set the value and when to use it." boxRef={refs[2]}>
            <div className="grid gap-4">
            {f.target === "erp" ? (
              f.group_id ? (
                <SearchSelect label="ERP-screen field" placeholder="Type to search a field the ERP script fills…" value={f.field}
                  options={erpOptions} emptyText="The ERP script of this Shipment Type types no field outside the Excel"
                  onChange={(v) => {
                    const hit = (choices?.erp_fields ?? []).find((x) => x.field === v);
                    setF((x) => ({ ...x, field: v, field_display: hit?.display ?? v }));
                  }} />
              ) : (
                <p className="text-sm text-slate-500">An ERP-screen field comes from one Shipment Type's ERP script: pick the Shipment Type above.</p>
              )
            ) : f.target === "field" ? (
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
              {lineField && (
                <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3.5 py-2.5 text-sm text-amber-800">
                  <Info className="mt-0.5 h-4 w-4 shrink-0" />
                  An item-line field: the value goes on every line of every invoice of the job.
                </p>
              )}
              {f.target === "erp" && (
                <p className="flex items-start gap-2 rounded-lg bg-violet-50 px-3.5 py-2.5 text-sm text-violet-800">
                  <Bot className="mt-0.5 h-4 w-4 shrink-0" />
                  The robot types this value where the ERP script uses this field. The robot itself is not changed.
                </p>
              )}
              <div className="grid gap-3 sm:grid-cols-2">
                <Input label="Value" value={f.value} onChange={(e) => set("value", e.target.value)} placeholder="e.g. 0.013" />
                <Select label="Apply rule" value={f.mode} onChange={(e) => set("mode", e.target.value)}>
                  <option value="always">Always - replace what the documents have</option>
                  <option value="if_empty">Only if empty - when the documents give nothing</option>
                </Select>
              </div>
              <p className="flex items-start gap-2 rounded-lg bg-brand-50 px-3.5 py-2.5 text-sm text-brand-800">
                <Info className="mt-0.5 h-4 w-4 shrink-0" />
                If an operator changes this field on a job, their value is used for that job. Jobs not sent to the ERP yet follow a change at once.
              </p>
              <Textarea label="Why (optional)" rows={2} value={f.note} placeholder="e.g. Nokia's insurance rate from the 2026 contract"
                onChange={(e) => set("note", e.target.value)} />
            </div>
          </Section>

          <Section n={4} title="Review" sub="Check it reads right, then save." boxRef={refs[3]}>
            <div className="grid gap-2 text-sm text-slate-700">
              <p>
                For <b className="text-ink">{forWhom}</b>,{" "}
                <b className="text-ink">{where || "(pick a field)"}</b>{f.target === "excel" ? " in the ERP Excel" : f.target === "erp" ? " on the ERP screen" : lineField ? " on every item line" : ""}{" "}
                {f.mode === "always" ? "is always" : "is, when the documents give nothing,"}{" "}
                <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono font-semibold text-ink">{f.value || "(no value)"}</span>.
              </p>
              <p className="text-xs text-slate-500">
                {live ? "This skill is live: a change applies at once." : operator ? "Saving makes it live at once - jobs not sent to the ERP yet follow it."
                  : "Save and approve makes it live at once. A draft does nothing until it is approved."}
              </p>
            </div>
          </Section>

          {error && <p className="text-sm text-rose-700">{error}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>Cancel</Button>
            {!live && !operator && <Button variant="secondary" onClick={() => save(false)} disabled={busy}><Save className="h-4 w-4" /> Save as draft</Button>}
            <Button onClick={() => save(true)} isLoading={busy} disabled={busy}>
              <CheckCircle2 className="h-4 w-4" /> {live ? "Save (stays live)" : operator ? "Save - live at once" : "Save and approve"}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

/** One numbered block of the editor (Scope / Target / Value & rule / Review). */
function Section({ n, title, sub, boxRef, children }: {
  n: number; title: string; sub: string; boxRef: React.RefObject<HTMLDivElement | null>; children: React.ReactNode;
}) {
  return (
    <section ref={boxRef} className="scroll-mt-2 rounded-2xl border border-slate-200">
      {/* no overflow-hidden: a picker's list (SearchSelect) must open past the box's edge */}
      <header className="flex items-start gap-3 rounded-t-2xl bg-brand-50/60 px-4 py-3">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-600 text-xs font-semibold text-white">{n}</span>
        <span className="grid">
          <span className="text-base font-semibold text-ink">{title}</span>
          <span className="text-xs text-slate-500">{sub}</span>
        </span>
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

/** A choice card for "where the value goes". */
function TargetCard({ on, onPick, icon, title, example, disabled, badge }: {
  on: boolean; onPick?: () => void; icon: React.ReactNode; title: string; example: string; disabled?: boolean; badge?: React.ReactNode;
}) {
  return (
    <button type="button" onClick={onPick} disabled={disabled} aria-pressed={on}
      className={`relative grid gap-2 rounded-xl border p-4 text-left transition-colors ${on
        ? "border-brand-500 bg-brand-50/50 ring-1 ring-brand-500"
        : "border-slate-200 hover:border-slate-300"} ${disabled ? "cursor-not-allowed opacity-60" : ""}`}>
      <span className="flex items-start justify-between">
        {icon}
        {badge ?? (on ? <CheckCircle2 className="h-5 w-5 text-brand-600" /> : <Circle className="h-5 w-5 text-slate-300" />)}
      </span>
      <span className="text-sm font-semibold text-ink">{title}</span>
      <span className="text-xs text-slate-500">{example}</span>
    </button>
  );
}

function HistoryModal({ skill, onClose }: { skill: FixedValueSkill; onClose: () => void }) {
  const [rows, setRows] = useState<HistoryEntry[] | null>(null);
  useEffect(() => { api.getHistory(skill.id).then(setRows).catch(() => setRows([])); }, [skill.id]);
  const words: Record<string, string> = { created: "Created", edited: "Changed", approved: "Approved - live",
    stopped: "Stopped", confirmed: "Final approval by Cargora", restarted: "Switched on again", deleted: "Deleted" };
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

/** "Delete this skill?" - says what goes and what happens to the jobs before anything is deleted. */
function DeleteModal({ skill, onClose, onDone }: { skill: FixedValueSkill; onClose: () => void; onDone: (text: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const live = skill.status === "live";
  const what = skill.field_display || skill.excel_column || skill.field;
  const who = [skill.client, skill.branch].filter(Boolean).join(" · ") || "Every job in scope";

  async function run() {
    setBusy(true);
    setError("");
    try {
      const r = await api.deleteSkill(skill.id);
      const n = r.jobs_updated ?? 0;
      onDone(live ? `Deleted - ${n} open job${n === 1 ? "" : "s"} got their value back.` : "Deleted.");
    } catch (e) {
      setError(errorText(e, "Could not delete. Try again."));
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={busy ? () => undefined : onClose} title="Delete this skill?" maxWidth="max-w-lg">
      <div className="space-y-4">
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm">
          <p className="font-medium text-ink">{what}: <span className="font-mono">{skill.value || "empty"}</span></p>
          <p className="mt-1 text-slate-600">{who}</p>
        </div>
        <p className="text-sm text-slate-600">
          {live
            ? "The skill is live. It stops at once: jobs not sent yet get back the value the documents gave. Jobs already sent are not changed."
            : "It is not live, so no job changes."}
          {" "}It cannot be brought back - you would add it again. Its history is kept.
        </p>
        {error && <p className="text-sm text-rose-600">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={run} isLoading={busy}><Trash2 className="h-4 w-4" /> Delete</Button>
        </div>
      </div>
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

/** What frames the screen: the Skills portal's shell or Skill Studio's panel. */
export type FixedValueFrame = (p: { title: string; subtitle: string; icon: ReactNode; actions: ReactNode; children: ReactNode }) => ReactNode;

/** Skill Studio's frame: a heading row with the buttons, inside the Studio's own shell. */
export const panelFrame: FixedValueFrame = ({ title, subtitle, icon, actions, children }) => (
  <section className="grid gap-5">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex items-start gap-3">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-600">{icon}</span>
        <div>
          <h2 className="text-2xl font-bold text-ink">{title}</h2>
          <p className="mt-1 text-sm text-slate-500">{subtitle}</p>
        </div>
      </div>
      {actions}
    </div>
    {children}
  </section>
);

/** The Fixed value skills screen. `start` "ideas" opens Suggestions; `?open=<id>` in the address opens that skill
 *  in the editor (from a checklist comparison's "Open Skills"). */
export function FixedValueSkillsView({ frame, start }: { frame: FixedValueFrame; start?: "ideas" }) {
  const { user } = useAuth();
  const isSA = user?.role === "super_admin";
  // Operators (Settings > Fixed value skills): add, change, approve and stop; delete, the Excel upload, moving
  // old skills and hiding suggestions stay with the Tenant Admin / Manager.
  const isOp = user?.role === "operator";
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState<string>("");
  const [skills, setSkills] = useState<FixedValueSkill[] | null>(null);
  const [tab, setTab] = useState<string>(start ?? "all");
  useEffect(() => { setTab(start ?? "all"); }, [start]);
  const [openId, setOpenId] = useState(() => new URLSearchParams(window.location.search).get("open"));
  const [toMove, setToMove] = useState<api.ToMove[]>([]);
  const [template, setTemplate] = useState("");
  const [direction, setDirection] = useState("");
  const [branch, setBranch] = useState("");
  const [client, setClient] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ key: "for" | "jobs" | "updated"; desc: boolean }>({ key: "updated", desc: true });
  const [editing, setEditing] = useState<FixedValueSkill | null | "new">(null);
  const [draft, setDraft] = useState<Partial<SkillInput> | undefined>(undefined);
  const [ideas, setIdeas] = useState<Suggestion[] | null>(null);
  const [history, setHistory] = useState<FixedValueSkill | null>(null);
  const [uploading, setUploading] = useState(false);
  const [deleting, setDeleting] = useState<FixedValueSkill | null>(null);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  useEffect(() => { if (isSA) tenantsApi.listTenants().then(setTenants).catch(() => setTenants([])); }, [isSA]);

  function load() {
    api.listSkills({ tenant_id: tenantId || undefined }).then((r) => setSkills(r.skills)).catch(() => setSkills([]));
    api.listSuggestions(tenantId || undefined).then((r) => setIdeas(r.suggestions)).catch(() => setIdeas([]));
    if (!isOp) api.listToMove(tenantId || undefined).then((r) => setToMove(r.skills)).catch(() => setToMove([]));
  }
  useEffect(load, [tenantId]);
  // "Open Skills" on a checklist comparison: that skill, open in the editor
  useEffect(() => {
    if (!openId || !skills) return;
    const s = skills.find((x) => x.id === openId);
    if (s) { setTab(s.status === "live" ? "live" : s.status === "stopped" ? "stopped" : "draft"); setEditing(s); }
    setOpenId(null);
  }, [openId, skills]);

  async function move(d: api.ToMove) {
    try {
      const r = await api.moveSkill(d.id);
      setMessage({ kind: "ok", text: r.existing ? "It was here already - the old one in Skills is set aside."
        : r.status === "live" ? "Moved - it is live here, as it was. Open jobs follow it."
          : r.status === "stopped" ? "Moved - it is here, stopped, as it was."
            : "Moved - it is a draft here now. Check it and approve it to make it live." });
      setTab(r.status === "live" ? "live" : r.status === "stopped" ? "stopped" : "draft");
      load();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e, "Could not move it. Try again.") });
    }
  }

  async function setAside(d: api.ToMove) {
    if (!window.confirm(`Set "${d.field_display}: ${d.value}" aside? It is not moved here and is not used.`)) return;
    try {
      await api.setAsideSkill(d.id);
      setMessage({ kind: "ok", text: "Set aside." });
      load();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e, "Could not set it aside. Try again.") });
    }
  }

  async function run(s: FixedValueSkill, action: "approve" | "stop") {
    if (action === "stop" && !window.confirm("Stop this skill? Jobs not sent yet get back the value the documents gave.")) return;
    try {
      const r = await api.act(s.id, action);
      const n = r.jobs_updated ?? 0;
      setMessage({ kind: "ok", text: `${action === "stop" ? "Stopped" : "Live"} - ${n} open job${n === 1 ? "" : "s"} updated.` });
      load();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e, "That did not work. Try again.") });
    }
  }

  const all = skills ?? [];
  const counts = {
    all: all.length,
    live: all.filter((s) => s.status === "live").length,
    draft: all.filter((s) => s.status === "draft").length,
    stopped: all.filter((s) => s.status === "stopped").length,
  };
  const uniq = (xs: string[]) => Array.from(new Set(xs.filter(Boolean))).sort();
  const templates = uniq(all.map((s) => s.template));
  const branchList = uniq(all.map((s) => s.branch));
  const clientList = uniq(all.map((s) => s.client));
  const dirOf = (s: FixedValueSkill) => (s.direction || s.shipment_type || s.template).toLowerCase();
  const shown = all.filter((s) => (tab === "all" ? true : s.status === tab)
    && (!template || s.template === template)
    && (!direction || dirOf(s).includes(direction.toLowerCase()))
    && (!branch || (branch === "-" ? !s.branch : s.branch === branch))
    && (!client || (client === "-" ? !s.client : s.client === client))
    && (!search || `${s.field_display} ${s.field} ${s.excel_column} ${s.client} ${s.branch} ${s.value} ${s.template}`
      .toLowerCase().includes(search.toLowerCase())))
    .sort((x, y) => {
      const v = sort.key === "jobs" ? x.jobs - y.jobs
        : sort.key === "for" ? (x.client || "~").localeCompare(y.client || "~")
          : (x.updated_at ?? "").localeCompare(y.updated_at ?? "");
      return sort.desc ? -v : v;
    });
  const mine = (s: FixedValueSkill) => isSA || s.level === "customer";
  const sortHead = (key: typeof sort.key, label: string) => (
    <button type="button" className="inline-flex items-center gap-1 hover:text-ink"
      onClick={() => setSort((o) => ({ key, desc: o.key === key ? !o.desc : key !== "for" }))}>
      {label}
      {sort.key !== key ? <ArrowUpDown className="h-3.5 w-3.5 text-slate-400" />
        : sort.desc ? <ArrowDown className="h-3.5 w-3.5" /> : <ArrowUp className="h-3.5 w-3.5" />}
    </button>
  );
  const iconBtn = "rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-ink";

  const columns: Column<FixedValueSkill>[] = [
    { header: "For (scope)", headerNode: sortHead("for", "For (scope)"), render: (s) => (
      <span className="flex items-center gap-2.5">
        <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${s.client ? "bg-brand-50 text-brand-600" : "bg-slate-100 text-slate-500"}`}>
          {s.client ? <Building2 className="h-4 w-4" /> : <Users className="h-4 w-4" />}
        </span>
        <span className="grid w-40 gap-0.5 whitespace-normal">
          <span className="font-semibold leading-snug text-ink">{s.client || "All clients"}</span>
          <span className="text-xs text-slate-500">
            {s.shipment_type || s.template || (s.direction ? `Every ${s.direction}` : "Every Shipment Type")} · {s.branch || "All branches"}
            {isSA && !tenantId ? ` · ${s.level === "trade" ? "All customers" : s.customer}` : ""}
          </span>
        </span>
      </span>
    ) },
    { header: "Field / goes to", render: (s) => (
      <span className="flex items-center gap-3">
        {s.target === "field" ? <Monitor className="h-5 w-5 shrink-0 text-brand-600" />
          : s.target === "erp" ? <Bot className="h-5 w-5 shrink-0 text-violet-600" />
            : <FileSpreadsheet className="h-5 w-5 shrink-0 text-emerald-600" />}
        <span className="grid w-36 gap-0.5 whitespace-normal">
          <span className="font-medium leading-snug text-ink">{s.target === "excel" ? s.excel_column : (s.field_display || s.field)}</span>
          <span className="text-xs text-slate-500">{s.target === "field" ? "Job screen" : s.target === "erp" ? "ERP screen (robot)" : `ERP Excel column · ${s.excel_sheet}`}</span>
        </span>
      </span>
    ) },
    { header: "Value", render: (s) => (
      <span className="grid justify-items-start gap-1">
        {s.value
          ? <span className="rounded-md bg-brand-50 px-2.5 py-1 font-mono text-sm font-semibold text-ink">{s.value}</span>
          : <i className="text-sm text-slate-400">empty</i>}
        <span className="text-xs text-slate-500">{MODE_WORDS[s.mode]}</span>
      </span>
    ) },
    { header: "Status", render: (s) => <StatusPills s={s} /> },
    { header: "Jobs", headerNode: sortHead("jobs", "Jobs"), render: (s) => <span className="text-sm font-medium text-brand-700">{s.jobs}</span> },
    { header: "Last updated", headerNode: sortHead("updated", "Last updated"),
      render: (s) => {
        if (!s.updated_at) return <span className="text-sm text-slate-400">—</span>;
        const [day, ...time] = formatDateTime(s.updated_at).split(", ");
        return <span className="grid text-sm text-slate-600">{day}<span className="text-xs text-slate-500">{time.join(", ")}</span></span>;
      } },
    { header: "Actions", className: "text-right", render: (s) => (
      <span className="flex items-center justify-end">
        {mine(s) && s.status !== "live" && s.review !== "stopped" && (
          <Button size="sm" variant="secondary" onClick={() => run(s, "approve")}><CheckCircle2 className="h-4 w-4" /> Approve</Button>
        )}
        {mine(s) && <button type="button" className={iconBtn} title="Change" aria-label="Change" onClick={() => setEditing(s)}><PencilLine className="h-4 w-4" /></button>}
        {mine(s) && s.status === "live" && (
          <button type="button" className={iconBtn} title="Stop" aria-label="Stop" onClick={() => run(s, "stop")}><CirclePause className="h-4 w-4" /></button>
        )}
        <button type="button" className={iconBtn} title="History" aria-label="History" onClick={() => setHistory(s)}><History className="h-4 w-4" /></button>
        {mine(s) && !isOp && (
          <button type="button" className={`${iconBtn} hover:bg-rose-50 hover:text-rose-600`} title="Delete" aria-label="Delete" onClick={() => setDeleting(s)}><Trash2 className="h-4 w-4" /></button>
        )}
      </span>
    ) },
  ];

  async function hide(x: Suggestion) {
    try {
      await api.hideSuggestion(x.key, tenantId || undefined);
      setIdeas((all) => (all ?? []).filter((i) => i.key !== x.key));
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e, "That did not work. Try again.") });
    }
  }
  function adopt(x: Suggestion) {
    setDraft({ group_id: x.group_id, client: x.client, target: x.target, field: x.field, field_display: x.field_display,
      excel_sheet: x.excel_sheet, excel_column: x.excel_column, value: x.value,
      note: `From the checklist comparisons: ${x.jobs} jobs agree (${x.examples.join(", ")}).` });
    setEditing("new");
  }
  const ideaColumns: Column<Suggestion>[] = [
    { header: "For", render: (x) => (
      <span className="grid w-48 gap-0.5 whitespace-normal">
        <span className="font-semibold leading-snug text-ink">{x.client || "All clients"}</span>
        <span className="text-xs text-slate-500">{x.shipment_type || x.template}</span>
      </span>
    ) },
    { header: "Field", render: (x) => (
      <span className="grid w-44 gap-0.5 whitespace-normal">
        <span className="font-medium leading-snug text-ink">{x.target === "excel" ? x.excel_column : (x.field_display || x.field)}</span>
        <span className="text-xs text-slate-500">{x.target === "excel" ? `ERP Excel column · ${x.excel_sheet}` : "Job screen"}</span>
      </span>
    ) },
    { header: "Value", render: (x) => <span className="rounded-md bg-brand-50 px-2.5 py-1 font-mono text-sm font-semibold text-ink">{x.value}</span> },
    { header: "Why", render: (x) => (
      <span className="grid w-72 gap-0.5 whitespace-normal text-sm">
        <span className="text-slate-700"><b>{x.jobs} jobs</b> on the checklists agree ({Math.round(x.share * 100)}%)</span>
        <span className="text-xs text-slate-500">{x.examples.join(", ")}</span>
        {x.other_values.length > 0 && (
          <span className="text-xs text-slate-500">Also seen: {x.other_values.map((o) => `${o.value} (${o.times})`).join(", ")}</span>
        )}
      </span>
    ) },
    { header: "Actions", className: "text-right", render: (x) => (
      <span className="flex justify-end gap-1">
        <Button size="sm" variant="secondary" onClick={() => adopt(x)}><Plus className="h-4 w-4" /> Create skill</Button>
        {!isOp && <Button size="sm" variant="ghost" onClick={() => hide(x)}>Not a skill</Button>}
      </span>
    ) },
  ];

  const canDownload = !isSA || !!tenantId;
  const tile = (key: string) => ({ onClick: () => setTab(key), active: tab === key, tinted: true });
  return frame({
      title: "Fixed value skills",
      icon: <Layers className="h-6 w-6" />,
      subtitle: isOp ? "One value, set once - Cargora fills it by Shipment Type, branch and client. What you save is live at once."
        : "One value, set once - Cargora fills it by Shipment Type, branch and client. Approved = live at once.",
      actions: (
        <div className="flex flex-wrap gap-2">
          {canDownload && <Button variant="secondary" onClick={() => api.downloadSheet(tenantId || undefined)}><Download className="h-4 w-4" /> Download Excel</Button>}
          {canDownload && !isOp && <Button variant="secondary" onClick={() => setUploading(true)}><Upload className="h-4 w-4" /> Upload Excel</Button>}
          <Button variant="accent" onClick={() => { setDraft(undefined); setEditing("new"); }}><Plus className="h-4 w-4" /> Add skill</Button>
        </div>
      ),
      children: (<>
      <div className="grid gap-5">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard label="Total skills" value={counts.all} tone="brand" icon={<Layers className="h-5 w-5" />} {...tile("all")} />
          <StatCard label="Live" value={counts.live} tone="emerald" icon={<Play className="h-5 w-5" />} {...tile("live")} />
          <StatCard label="Drafts" value={counts.draft} tone="amber" icon={<Clock3 className="h-5 w-5" />} {...tile("draft")} />
          <StatCard label="Stopped" value={counts.stopped} tone="rose" icon={<CirclePause className="h-5 w-5" />} {...tile("stopped")} />
        </div>
        {message && (
          <div className={`flex items-center gap-3 rounded-xl border px-4 py-3 text-sm font-medium ${message.kind === "ok"
            ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800"}`}>
            {message.kind === "ok" ? <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" /> : <Info className="h-5 w-5 shrink-0 text-rose-600" />}
            <span className="flex-1">{message.text}</span>
            <button type="button" className={iconBtn} aria-label="Close" onClick={() => setMessage(null)}><X className="h-4 w-4" /></button>
          </div>
        )}
        {toMove.length > 0 && <ToMoveCard skills={toMove} onMove={move} onSetAside={setAside} />}
        <Tabs value={tab} onChange={setTab} items={[
          { key: "live", label: "Live", count: counts.live },
          { key: "draft", label: "Drafts", count: counts.draft },
          { key: "stopped", label: "Stopped", count: counts.stopped },
          { key: "all", label: "All", count: counts.all },
          { key: "ideas", label: "Suggestions", icon: <Lightbulb className="h-4 w-4" />, count: ideas?.length ?? 0 },
        ]} />
        {tab === "ideas" ? (
          <Card>
            <p className="border-b border-slate-100 px-5 py-3 text-sm text-slate-600">
              Learnt from <b>Skills › Skills from Checklists</b>: a value the team keeps putting in for one client.
              Create skill opens it ready to check; Not a skill hides it for good.
            </p>
            <DataTable<Suggestion> columns={ideaColumns} rows={ideas ?? []} keyFor={(x) => x.key} headClassName="bg-slate-50"
              emptyMessage={ideas === null ? "Loading…" : isSA && !tenantId ? "Pick a customer to see its suggestions."
                : "No suggestions now. Compare more checklists in Skills › Skills from Checklists."} />
          </Card>
        ) : (<>
        <FilterBar onReset={() => { setTemplate(""); setDirection(""); setBranch(""); setClient(""); setSearch(""); }}>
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
              <option value="">All Shipment Types</option>
              {templates.map((t) => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Import / Export" width="w-36">
            <FilterSelect value={direction} onChange={(e) => setDirection(e.target.value)}>
              <option value="">All</option>
              <option value="import">Import</option>
              <option value="export">Export</option>
            </FilterSelect>
          </FilterField>
          <FilterField label="Branch" width="w-40">
            <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All branches</option>
              <option value="-">Skills for all branches</option>
              {branchList.map((t) => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Client" width="w-48">
            <FilterSelect value={client} onChange={(e) => setClient(e.target.value)}>
              <option value="">All clients</option>
              <option value="-">Skills for all clients</option>
              {clientList.map((t) => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Search" width="w-56">
            <span className="relative block">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by field, client, value…"
                className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm" />
            </span>
          </FilterField>
        </FilterBar>
        <Card>
          <DataTable<FixedValueSkill> columns={columns} rows={shown} keyFor={(s) => s.id} headClassName="bg-slate-50"
            emptyMessage={skills === null ? "Loading…" : "No skills here yet. Add skill sets a value for a Shipment Type, a branch or a client."} />
        </Card>
        </>)}
      </div>
      {editing && (
        <Editor skill={editing === "new" ? null : editing} draft={editing === "new" ? draft : undefined} tenantId={tenantId || undefined}
          onClose={() => { setEditing(null); setDraft(undefined); }}
          onSaved={(msg) => { setEditing(null); setDraft(undefined); setMessage({ kind: "ok", text: msg }); load(); }} />
      )}
      {history && <HistoryModal skill={history} onClose={() => setHistory(null)} />}
      {deleting && (
        <DeleteModal skill={deleting} onClose={() => setDeleting(null)}
          onDone={(text) => { setDeleting(null); setMessage({ kind: "ok", text }); load(); }} />
      )}
      {uploading && <UploadModal tenantId={tenantId || undefined} onClose={() => setUploading(false)} onDone={load} />}
      </>),
  });
}

/** "field = value" skills still in Skills (taught in Teach Cargora, or made before 13 Dec 2026): one kind of skill
 *  lives in one place - a person moves each one here (a live one stays live) or sets it aside. */
function ToMoveCard({ skills, onMove, onSetAside }: { skills: api.ToMove[]; onMove: (d: api.ToMove) => void; onSetAside: (d: api.ToMove) => void }) {
  const tone = { live: "emerald", stopped: "rose", draft: "slate" } as const;
  return (
    <Card className="border-amber-200 p-5">
      <div className="mb-3 flex items-start gap-3">
        <Info className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
        <div>
          <p className="font-semibold text-ink">Fixed values still in Skills ({skills.length})</p>
          <p className="text-sm text-slate-600">These set one field to one value, so they belong here. Move each one - a live one stays
            live, a stopped one stays stopped - or set it aside. The old one in Skills is then retired.</p>
        </div>
      </div>
      <div className="grid gap-2">
        {skills.map((d) => (
          <div key={d.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 px-4 py-2.5 text-sm">
            <span className="min-w-0 flex-1">
              <span className="font-medium text-ink">{d.field_display}</span>: <span className="font-mono">{d.value || "empty"}</span>
              <span className="block text-xs text-slate-500">{[d.client || "All clients", d.template].filter(Boolean).join(" · ")}</span>
            </span>
            <Pill tone={tone[d.status]}>{d.status === "live" ? "Live" : d.status === "stopped" ? "Stopped" : "Draft"}</Pill>
            <Button size="sm" variant="secondary" onClick={() => onMove(d)}><ArrowRight className="h-4 w-4" /> Move here</Button>
            {d.status !== "live" && <Button size="sm" variant="ghost" onClick={() => onSetAside(d)}>Set aside</Button>}
          </div>
        ))}
      </div>
    </Card>
  );
}
/** Settings > Fixed value skills: the same screen inside the normal layout, for operators (and the Tenant Admin /
 *  Manager from their jobs tab). 14 Dec 2026. */
export function FixedValueSkillsSettingsPage() {
  return (
    <FixedValueSkillsView frame={({ title, subtitle, icon, actions, children }) => (
      <AppShell title={title} subtitle={subtitle} icon={icon} actions={actions}>{children}</AppShell>
    )} />
  );
}
