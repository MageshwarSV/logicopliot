import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, CircleSlash, PencilLine, Server, Wand2 } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Pill } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { formatDateTime } from "../../utils/dateTime";
import * as correctionsApi from "../../api/extractionCorrections";
import type { CorrectedField, CorrectedLine, CorrectionEdits, CorrectionSummary, DateRange, EmptyField, EmptyJobs,
  EmptySummary, ErpChangedField, ErpChangedSummary, TemplateOption } from "../../api/extractionCorrections";
import * as tenantsApi from "../../api/tenants";
import { FixPromptModal } from "./FixPromptModal";
import type { Tenant } from "../../types/tenant";

/** Super Admin -> Extraction Corrections: the fields whose extraction needs work, seen three ways - what operators
 *  corrected in Cargora, what the AI left blank, and what the team changed after the value reached the ERP (the
 *  only signal for jobs sent to the ERP without review). Fix opens the field's prompt editor in every view. */

const KIND_STYLE: Record<CorrectedLine["kind"], string> = {
  wrong: "bg-rose-50 text-rose-700",
  missed: "bg-amber-50 text-amber-700",
  cleared: "bg-slate-100 text-slate-600",
};
const KIND_LABEL: Record<CorrectedLine["kind"], string> = {
  wrong: "Wrong", missed: "Missed", cleared: "Cleared",
};

/** The part both values share at the start and end stays plain; only the middle that differs
 *  is marked - struck through on the AI side, highlighted on the saved side. */
function Diff({ before, after }: { before: string | null; after: string | null }) {
  const a = before ?? "";
  const b = after ?? "";
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let end = 0;
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  const part = (s: string) => [s.slice(0, start), s.slice(start, s.length - end), s.slice(s.length - end)];
  const [ap, am, as] = part(a);
  const [bp, bm, bs] = part(b);
  return (
    <div className="grid gap-1 font-mono text-xs">
      <div className="flex items-baseline gap-2">
        <span className="w-10 shrink-0 font-sans text-[11px] text-slate-400">AI</span>
        <span className="break-all">
          {a ? <>{ap}<del className="rounded bg-rose-100 px-0.5 text-rose-700">{am}</del>{as}</>
            : <i className="font-sans text-slate-400">blank</i>}
        </span>
      </div>
      <div className="flex items-baseline gap-2">
        <span className="w-10 shrink-0 font-sans text-[11px] text-slate-400">Saved</span>
        <span className="break-all">
          {b ? <>{bp}<ins className="rounded bg-emerald-100 px-0.5 text-emerald-800 no-underline">{bm}</ins>{bs}</>
            : <i className="font-sans text-slate-400">blank</i>}
        </span>
      </div>
    </div>
  );
}

type Period = "all" | "today" | "yesterday" | "last7" | "last30" | "month" | "custom";
type View = "edits" | "empty" | "erp";

const PERIOD_LABEL: Record<Period, string> = {
  all: "All time", today: "Today", yesterday: "Yesterday", last7: "Last 7 days", last30: "Last 30 days",
  month: "This month", custom: "Custom range",
};

/** A calendar day as YYYY-MM-DD in the viewer's own time zone (the server reads it as an
 *  India calendar day). */
function ymd(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function rangeFor(period: Period, from: string, to: string): DateRange {
  const now = new Date();
  const back = (n: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() - n);
  if (period === "today") return { date_from: ymd(now), date_to: ymd(now) };
  if (period === "yesterday") return { date_from: ymd(back(1)), date_to: ymd(back(1)) };
  if (period === "last7") return { date_from: ymd(back(6)), date_to: ymd(now) };
  if (period === "last30") return { date_from: ymd(back(29)), date_to: ymd(now) };
  if (period === "month") return { date_from: ymd(new Date(now.getFullYear(), now.getMonth(), 1)), date_to: ymd(now) };
  if (period === "custom") return { date_from: from || undefined, date_to: to || undefined };
  return {};
}

type AnyField = { group_id: string; template_document_id: string | null; label_name: string };
function fieldKey(f: AnyField) {
  return `${f.group_id}|${f.template_document_id ?? ""}|${f.label_name}`;
}

/** Fix opens the same prompt editor from every view. */
function asCorrected(f: EmptyField | ErpChangedField, jobs: number): CorrectedField {
  return { group_id: f.group_id, template_document_id: f.template_document_id, label_name: f.label_name,
    template: f.template, document: f.document, tenant: f.tenant, jobs_corrected: jobs, total_edits: 0, lines_corrected: 0,
    jobs_with_field: 0, correction_rate: null, wrong: 0, missed: 0, cleared: 0, last_seen: null, examples: [] };
}

/** Higher = worse: red from 30%, amber from 10%. */
function rateTone(rate: number | null): "rose" | "amber" | "emerald" | "slate" {
  if (rate == null) return "slate";
  return rate >= 30 ? "rose" : rate >= 10 ? "amber" : "emerald";
}

const VIEWS: { key: View; label: string; icon: ReactNode; title: string; help: string }[] = [
  { key: "edits", label: "Operator edits", icon: <PencilLine className="h-4 w-4" />, title: "Fields corrected in Cargora",
    help: "What operators corrected in Cargora before the job went on. Jobs sent to the ERP without review are only here when they failed and someone fixed them." },
  { key: "empty", label: "Empty at extraction", icon: <CircleSlash className="h-4 w-4" />, title: "Fields the AI left blank",
    help: "On how many jobs (created in the period) the AI left each field blank, and whether a person filled it later. Fields blank on nearly every job are listed apart - most likely not printed on the documents." },
  { key: "erp", label: "Changed on the checklist", icon: <Server className="h-4 w-4" />, title: "Fields the team changed after sending",
    help: "What the team changed after Cargora's value reached the ERP, from the checklist comparisons (the checklist at entry against the latest checklist). ERP format differences are not counted." },
];

export function ExtractionCorrectionsPage() {
  const [view, setView] = useState<View>("edits");
  const [minJobs, setMinJobs] = useState(3);
  const [period, setPeriod] = useState<Period>("all");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const range = useMemo(() => rangeFor(period, customFrom, customTo), [period, customFrom, customTo]);
  const rangeKey = `${range.date_from ?? ""}|${range.date_to ?? ""}`;
  const [tenantId, setTenantId] = useState("");
  const [groupId, setGroupId] = useState("");
  const [autoOnly, setAutoOnly] = useState(false);
  const [withOperatorFields, setWithOperatorFields] = useState(false);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [templates, setTemplates] = useState<TemplateOption[]>([]);
  const [summary, setSummary] = useState<CorrectionSummary | null>(null);
  const [empty, setEmpty] = useState<EmptySummary | null>(null);
  const [erp, setErp] = useState<ErpChangedSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<CorrectedField | null>(null);
  const [edits, setEdits] = useState<CorrectionEdits | null>(null);
  const [editsLoading, setEditsLoading] = useState(false);
  const [openHistory, setOpenHistory] = useState<string | null>(null);
  const [openEmpty, setOpenEmpty] = useState<string | null>(null);
  const [emptyJobs, setEmptyJobs] = useState<EmptyJobs | null>(null);
  const [fixing, setFixing] = useState<CorrectedField | null>(null);

  useEffect(() => {
    tenantsApi.listTenants().then(setTenants).catch(() => setTenants([]));
  }, []);
  useEffect(() => {
    correctionsApi.getTemplates(tenantId || undefined).then(setTemplates).catch(() => setTemplates([]));
  }, [tenantId]);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    const base = { min_jobs: minJobs, ...range, tenant_id: tenantId || undefined, group_id: groupId || undefined };
    const req = view === "edits"
      ? correctionsApi.getSummary({ ...base, include_operator_fields: withOperatorFields || undefined }).then((s) => { if (live) setSummary(s); })
      : view === "empty"
        ? correctionsApi.getEmpty({ ...base, include_operator_fields: withOperatorFields || undefined, auto_only: autoOnly || undefined }).then((s) => { if (live) setEmpty(s); })
        : correctionsApi.getErpChanges({ ...base, auto_only: autoOnly || undefined }).then((s) => { if (live) setErp(s); });
    req.catch(() => { if (live) setError("Could not load this view. Try again in a moment."); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, minJobs, rangeKey, tenantId, groupId, withOperatorFields, autoOnly]);

  useEffect(() => {
    if (!selected) { setEdits(null); return; }
    let live = true;
    setEditsLoading(true);
    correctionsApi.getEdits(selected, range, tenantId || undefined)
      .then((e) => { if (live) setEdits(e); })
      .catch(() => { if (live) setEdits(null); })
      .finally(() => { if (live) setEditsLoading(false); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, rangeKey, tenantId]);

  function toggleEmpty(f: EmptyField) {
    const k = fieldKey(f);
    if (openEmpty === k) { setOpenEmpty(null); return; }
    setOpenEmpty(k);
    setEmptyJobs(null);
    correctionsApi.getEmptyJobs(f, range, tenantId || undefined, autoOnly || undefined).then(setEmptyJobs).catch(() => setEmptyJobs(null));
  }

  const meta = VIEWS.find((v) => v.key === view)!;
  const fix = (f: CorrectedField) => (
    <Button size="sm" variant="secondary" onClick={(e) => { e.stopPropagation(); setFixing(f); }}><Wand2 className="h-4 w-4" /> Fix</Button>);
  const fieldCell = (f: { label_name: string; tenant: string }) => (
    <span className="block whitespace-normal break-words min-w-28 max-w-40 font-medium text-ink">{f.label_name}{!tenantId && f.tenant && <span className="block text-xs font-normal text-slate-400">{f.tenant}</span>}</span>);
  const docCell = (f: { template: string; document: string }) => (
    <span className="block whitespace-normal break-words min-w-32 max-w-44 text-slate-600">{f.template}<span className="block text-xs text-slate-400">{f.document}</span></span>);

  const editCols: Column<CorrectedField>[] = [
    { header: "Field", render: fieldCell },
    { header: "Template · Document", render: docCell },
    { header: "Jobs corrected", headerNode: <span className="block w-16 whitespace-normal">Jobs corrected</span>, className: "text-right", render: (f) => <span className="font-semibold tabular-nums">{f.jobs_corrected}</span> },
    { header: "Edits", className: "text-right", render: (f) => <span className="tabular-nums">{f.total_edits}</span> },
    { header: "Correction rate", headerNode: <span className="block w-20 whitespace-normal">Correction rate</span>, render: (f) => <span title={`${f.jobs_corrected} of ${f.jobs_with_field} jobs with this field needed a correction`}>
        <Pill tone={rateTone(f.correction_rate)}>{f.correction_rate != null ? `${f.correction_rate}%` : "—"}</Pill></span> },
    { header: "Wrong / Missed / Cleared", headerNode: <span className="block w-20 whitespace-normal">Wrong / Missed / Cleared</span>, render: (f) => <span className="text-xs tabular-nums"><span className="text-rose-600">{f.wrong}</span>{" / "}<span className="text-amber-600">{f.missed}</span>{" / "}<span className="text-slate-500">{f.cleared}</span></span> },
    { header: "Latest AI → Saved", render: (f) => { const ex = f.examples[f.examples.length - 1]; return ex
        ? <span className="flex max-w-52 flex-wrap items-center gap-1 whitespace-normal break-words text-xs"><span className="text-slate-400">{ex.ai_value || "blank"}</span><ArrowRight className="h-3 w-3 text-slate-400" /><span className="text-ink">{ex.final_value || "blank"}</span></span> : null; } },
    { header: "Last seen", render: (f) => <span className="block w-16 whitespace-normal text-xs text-slate-500">{formatDateTime(f.last_seen)}</span> },
    { header: "", className: "text-right", render: fix },
  ];
  const emptyCols: Column<EmptyField>[] = [
    { header: "Field", render: fieldCell },
    { header: "Template · Document", render: docCell },
    { header: "Jobs blank", className: "text-right", render: (f) => <span className="font-semibold tabular-nums">{f.jobs_empty}<span className="font-normal text-slate-400"> of {f.jobs_with_field}</span></span> },
    { header: "Empty rate", render: (f) => <Pill tone={f.always_empty ? "slate" : rateTone(f.empty_rate)}>{f.empty_rate}%</Pill> },
    { header: "Still blank / Filled by a person", headerNode: <span className="block w-32 whitespace-normal">Still blank / Filled by a person</span>, render: (f) => <span className="text-xs tabular-nums"><span className="text-rose-600">{f.still_empty}</span>{" / "}<span className="text-emerald-700">{f.filled_by_person}</span></span> },
    { header: "Lines blank", className: "text-right", render: (f) => <span className="text-xs tabular-nums text-slate-500">{f.lines_empty} of {f.lines}</span> },
    { header: "", className: "text-right", render: (f) => fix(asCorrected(f, f.jobs_empty)) },
  ];
  const erpCols: Column<ErpChangedField>[] = [
    { header: "Field", render: fieldCell },
    { header: "Template · Document", render: (f) => <span className="block whitespace-normal break-words min-w-32 max-w-44 text-slate-600">{f.template}<span className={`block text-xs ${f.in_template ? "text-slate-400" : "text-amber-700"}`}>{f.document}</span></span> },
    { header: "Jobs changed", headerNode: <span className="block w-16 whitespace-normal">Jobs changed</span>, className: "text-right", render: (f) => <span className="font-semibold tabular-nums">{f.jobs_changed}<span className="font-normal text-slate-400"> of {f.jobs_learned}</span></span> },
    { header: "Change rate", headerNode: <span className="block w-14 whitespace-normal">Change rate</span>, render: (f) => <Pill tone={rateTone(f.change_rate)}>{f.change_rate != null ? `${f.change_rate}%` : "—"}</Pill> },
    { header: "Changed / Added / Removed", headerNode: <span className="block w-28 whitespace-normal">Changed / Added / Removed</span>, render: (f) => <span className="text-xs tabular-nums"><span className="text-rose-600">{f.changed}</span>{" / "}<span className="text-amber-600">{f.added}</span>{" / "}<span className="text-violet-600">{f.removed}</span></span> },
    { header: "Cargora sent → ERP final", render: (f) => (
      <span className="flex flex-col gap-1">{f.examples.map((x) => (
        <span key={`${x.job_reference}-${x.sent}-${x.final}`} className="flex max-w-60 flex-wrap items-center gap-1 whitespace-normal break-words text-xs">
          <span className="text-slate-400">{x.sent || "blank"}</span><ArrowRight className="h-3 w-3 text-slate-400" /><span className="text-ink">{x.final || "blank"}</span>
          <span className="text-slate-400">{x.job_reference}{x.source === "checklist" ? " · checklist" : ""}</span></span>))}</span>) },
    { header: "Last seen", render: (f) => <span className="block w-16 whitespace-normal text-xs text-slate-500">{formatDateTime(f.last_seen)}</span> },
    { header: "", className: "text-right", render: (f) => f.in_template ? fix(asCorrected(f, f.jobs_changed)) : null },
  ];

  const emptyList = empty?.fields ?? [];
  const emptyMain = emptyList.filter((f) => !f.always_empty);
  const emptyAlways = emptyList.filter((f) => f.always_empty);
  const count = view === "edits" ? summary?.fields.length ?? 0 : view === "empty" ? emptyMain.length : erp?.fields.length ?? 0;
  const emptyDrawer = (f: EmptyField) => openEmpty !== fieldKey(f) ? null : (
    <div className="bg-slate-50 px-5 py-3">
      {!emptyJobs ? <p className="text-sm text-slate-500">Loading…</p> : (
        <>
          <p className="mb-2 text-xs text-slate-500">Blank on {emptyJobs.jobs} job(s){emptyJobs.total_lines > emptyJobs.lines.length ? ` · latest ${emptyJobs.lines.length} lines shown` : ""}</p>
          <div className="flex flex-wrap gap-x-5 gap-y-1.5">
            {emptyJobs.lines.map((l) => (
              <span key={`${l.job_id}-${l.row_index ?? ""}`} className="flex items-center gap-1.5 text-xs">
                <Link to={`/jobs/${l.job_id}`} target="_blank" className="font-mono text-brand-600 hover:underline">{l.job_reference}</Link>
                {l.row_index != null && <span className="text-slate-400">line {l.row_index}</span>}
                {l.auto && <Pill tone="brand">Auto</Pill>}
                {l.erp_status === "failed" && <Pill tone="rose">ERP failed</Pill>}
                {l.final_value ? <span className="text-emerald-700">filled: {l.final_value}</span> : <span className="text-slate-400">still blank</span>}
              </span>))}
          </div>
        </>)}
    </div>);

  return (
    <AppShell
      title="Extraction Corrections"
      subtitle="The fields whose extraction needs work: what operators corrected, what the AI left blank, and what the team changed in the ERP."
    >
      <div className="mb-4">
        <Tabs items={VIEWS.map((v) => ({ key: v.key, label: v.label, icon: v.icon }))} value={view}
          onChange={(k) => { setView(k as View); setSelected(null); setOpenEmpty(null); }} />
      </div>
      <div className="mb-4">
        <FilterBar onReset={() => { setMinJobs(3); setPeriod("all"); setTenantId(""); setGroupId(""); setAutoOnly(false); setWithOperatorFields(false); }}>
          <FilterField label={view === "edits" ? "Corrected on at least" : view === "empty" ? "Blank on at least" : "Changed on at least"} width="w-44">
            <span className="flex items-center gap-2">
              <input id="min-jobs" type="number" min={1} value={minJobs} onChange={(e) => setMinJobs(Math.max(1, Number(e.target.value) || 1))}
                className="w-20 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-ink outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
              <span className="text-sm text-slate-600">jobs</span>
            </span>
          </FilterField>
          <FilterField label={view === "edits" ? "Period (when edited)" : "Period (jobs created)"} width="w-44">
            <FilterSelect id="period" value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
              {(Object.keys(PERIOD_LABEL) as Period[]).map((p) => <option key={p} value={p}>{PERIOD_LABEL[p]}</option>)}
            </FilterSelect>
          </FilterField>
          {period === "custom" && (
            <>
              <FilterField label="From" width="w-40">
                <input id="range-from" type="date" value={customFrom} max={customTo || undefined} onChange={(e) => setCustomFrom(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-ink" />
              </FilterField>
              <FilterField label="To" width="w-40">
                <input id="range-to" type="date" value={customTo} min={customFrom || undefined} onChange={(e) => setCustomTo(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-ink" />
              </FilterField>
            </>)}
          <FilterField label="Customer" width="w-52">
            <FilterSelect id="tenant" value={tenantId} onChange={(e) => { setTenantId(e.target.value); setGroupId(""); setSelected(null); }}>
              <option value="">All customers</option>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Template" width="w-56">
            <FilterSelect id="template" value={groupId} onChange={(e) => { setGroupId(e.target.value); setSelected(null); }}>
              <option value="">All templates</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}{tenantId ? "" : ` · ${t.tenant}`}</option>)}
            </FilterSelect>
          </FilterField>
          <div className="flex flex-col gap-2 pb-1">
            {view !== "edits" && (
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input id="auto-only" type="checkbox" checked={autoOnly} onChange={(e) => setAutoOnly(e.target.checked)} />
                Only jobs sent to the ERP without review
              </label>)}
            {view !== "erp" && (
              <label className="flex items-center gap-2 text-sm text-slate-700" title="Branch, consignee, insurance and other fields the operator fills or that hold a fixed value - the AI never reads them">
                <input id="with-operator-fields" type="checkbox" checked={withOperatorFields}
                  onChange={(e) => { setWithOperatorFields(e.target.checked); setSelected(null); }} />
                Include operator-entry fields
              </label>)}
          </div>
        </FilterBar>
      </div>

      {error && <Card className="mb-4 p-4 text-sm text-rose-600">{error}</Card>}

      <Card className="mb-4">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 px-5 py-3">
          <div>
            <h2 className="font-semibold text-ink">{meta.title} ({minJobs}+ jobs)</h2>
            <p className="mt-0.5 max-w-3xl text-xs text-slate-500">{meta.help}
              {view === "edits" && (summary?.history_since
                ? ` Every edit is recorded since ${formatDateTime(summary.history_since)}; earlier corrections show as "1+" edits.`
                : "")}
              {" "}CTH, Dump CTH Number and Combined Description are not listed: they come from the reference sheets.</p>
          </div>
          <span className="text-xs text-slate-500">{loading ? "Loading…"
            : view === "empty" && empty ? `${count} field(s) · ${empty.jobs} job(s)`
            : view === "erp" && erp ? `${count} field(s) · latest checklist compared for ${erp.jobs_learned} of ${erp.jobs} job(s)`
            : `${count} field(s)`}</span>
        </div>
        {view === "edits" && (
          <DataTable columns={editCols} rows={summary?.fields ?? []} keyFor={fieldKey}
            onRowClick={(f) => { setSelected(selected && fieldKey(selected) === fieldKey(f) ? null : f); setOpenHistory(null); }}
            emptyMessage={loading ? "Loading…" : `No field has been corrected on ${minJobs} or more different jobs${period !== "all" ? ` (${PERIOD_LABEL[period].toLowerCase()})` : ""}.`} />)}
        {view === "empty" && (
          <>
            <DataTable columns={emptyCols} rows={emptyMain} keyFor={fieldKey} onRowClick={toggleEmpty} renderExpanded={emptyDrawer}
              emptyMessage={loading ? "Loading…" : `No field was left blank on ${minJobs} or more jobs.`} />
            {emptyAlways.length > 0 && (
              <details className="border-t border-slate-200 px-5 py-3">
                <summary className="cursor-pointer text-sm font-semibold text-slate-600">Blank on nearly every job - most likely not on the documents ({emptyAlways.length})</summary>
                <p className="mt-1 text-xs text-slate-500">Filled later in the ERP (IGM), picked by the operator, or set by a rule. A field here that should be read needs its prompt checked.</p>
                <div className="mt-2"><DataTable columns={emptyCols} rows={emptyAlways} keyFor={fieldKey} onRowClick={toggleEmpty} renderExpanded={emptyDrawer} emptyMessage="" /></div>
              </details>)}
          </>)}
        {view === "erp" && (
          <DataTable columns={erpCols} rows={erp?.fields ?? []} keyFor={fieldKey}
            emptyMessage={loading ? "Loading…" : erp && !erp.jobs_learned
              ? "No checklist compared for these jobs yet - compare them in Skills › Skills from Checklists."
              : `No field was changed after sending on ${minJobs} or more jobs.`} />)}
      </Card>

      {view === "edits" && selected && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3">
            <h2 className="font-semibold text-ink">
              {selected.label_name} <span className="font-normal text-slate-500">· {selected.template} · {selected.document}</span>
            </h2>
            <span className="text-xs text-slate-500">
              {editsLoading ? "Loading…" : edits ? `${edits.total_lines} corrected value(s) on ${edits.jobs} job(s)${edits.total_lines > edits.lines.length ? ` · latest ${edits.lines.length} shown` : ""}` : ""}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                  <th className="px-5 py-2.5 font-medium">Job No</th>
                  <th className="px-3 py-2.5 font-medium">Line</th>
                  <th className="px-3 py-2.5 font-medium">Before → After</th>
                  <th className="px-3 py-2.5 text-right font-medium">Edits</th>
                  <th className="px-3 py-2.5 font-medium">Type</th>
                  <th className="px-5 py-2.5 font-medium">Last edited</th>
                </tr>
              </thead>
              <tbody>
                {(edits?.lines ?? []).map((l) => {
                  const key = `${l.job_id}|${l.row_index ?? ""}|${l.set_index ?? ""}|${l.job_document_id ?? ""}`;
                  const last = l.history[l.history.length - 1];
                  return (
                    <Fragment key={key}>
                      <tr className="border-b border-slate-100 align-top">
                        <td className="whitespace-nowrap px-5 py-3 font-mono text-xs">
                          {l.job_exists
                            ? <Link to={`/jobs/${l.job_id}`} target="_blank" className="text-brand-600 hover:underline">{l.job_reference}</Link>
                            : <span className="text-slate-400" title="This job has been deleted">{l.job_reference} (deleted)</span>}
                        </td>
                        <td className="px-3 py-3 text-xs text-slate-500">{l.row_index != null ? `Line ${l.row_index}` : "—"}{l.set_index && l.set_index > 1 ? ` · invoice ${l.set_index}` : ""}</td>
                        <td className="min-w-[16rem] px-3 py-3"><Diff before={l.ai_value} after={l.final_value} /></td>
                        <td className="px-3 py-3 text-right tabular-nums">
                          {l.edit_count != null
                            ? <Button size="sm" variant="ghost" onClick={() => setOpenHistory(openHistory === key ? null : key)}>{l.edit_count}</Button>
                            : <span className="text-slate-400" title="Corrected before edit history was recorded">1+</span>}
                        </td>
                        <td className="px-3 py-3"><span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${KIND_STYLE[l.kind]}`}>{KIND_LABEL[l.kind]}</span></td>
                        <td className="whitespace-nowrap px-5 py-3 text-xs text-slate-500">
                          {formatDateTime(l.last_at)}{last?.by ? <div>{last.by}</div> : null}
                        </td>
                      </tr>
                      {openHistory === key && (
                        <tr className="border-b border-slate-100 bg-slate-50">
                          <td colSpan={6} className="px-5 py-3">
                            <ol className="grid gap-1.5 text-xs">
                              {l.history.map((h, i) => (
                                <li key={i} className="flex flex-wrap items-baseline gap-2">
                                  <span className="w-36 shrink-0 text-slate-500">{formatDateTime(h.at)}</span>
                                  <span className="font-mono break-all"><span className="text-slate-400">{h.before || "blank"}</span> → {h.after || "blank"}</span>
                                  <span className="text-slate-500">{h.by ?? ""}{h.source === "carry" ? " · carried to all lines" : ""}</span>
                                </li>
                              ))}
                            </ol>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      {fixing && <FixPromptModal field={fixing} onClose={() => setFixing(null)} />}
    </AppShell>
  );
}
