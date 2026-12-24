// Super Admin > Platform Master Data > Product Master setup (Product Master phase 3, 13 Dec 2026).
// Per company: copy each Shipment Type's CTH dump into the company's Product Master (the dump file is
// only read, never changed) and re-sync it when the dump changes; upload any other product file with
// a column mapping. Every load is counted first (what it will add, change, leave, and the conflicts
// a person must look at) and only loaded on "Load into Product Master". Jobs read it per Shipment Type's
// switch (CTH phase 2, 23 Dec 2026: Off / Shadow / On - SwitchCard below).
// Phase 5: "Try a line" runs one line through the Product Master lookup (and today's dump lookup next to
// it), and "Compare" checks every row of a dump gives the same CTH both ways.
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle, ArrowRight, Boxes, CheckCircle2, CircleSlash, Database, FileSpreadsheet, GitCompare, Loader2,
  History, Plane, RefreshCw, Save, Search, Ship, Sparkles, Upload, UserRound, Wand2,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Tabs } from "../../components/ui/Tabs";
import { listTenants } from "../../api/tenants";
import type { Tenant } from "../../types/tenant";
import * as api from "../../api/productMaster";
import type {
  CheckOutcome, CheckSample, DumpInfo, ImportsOverview, LookupCheck,
  JobCheck, JobOutcome, JobSample, OutputSlot, OutputTarget, OutputsInfo, ProductImport, TryResult,
} from "../../api/productMaster";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";
import { ImportModal, OUTCOMES } from "../../components/productMaster/ProductImportModal";

const STATUS_TEXT: Record<ProductImport["status"], string> = {
  mapping: "Mapping columns", reading: "Counting…", ready: "Counted - not loaded", applying: "Loading…", done: "Loaded", failed: "Failed",
};
const STATUS_CLS: Record<ProductImport["status"], string> = {
  mapping: "bg-slate-100 text-slate-700", reading: "bg-cyan-50 text-cyan-700", ready: "bg-amber-50 text-amber-700",
  applying: "bg-cyan-50 text-cyan-700", done: "bg-emerald-50 text-emerald-700", failed: "bg-rose-50 text-rose-700",
};
const CHECK_OUTCOMES: { key: CheckOutcome; label: string; cls: string }[] = [
  { key: "same", label: "Same CTH", cls: "bg-emerald-50 text-emerald-800" },
  { key: "different", label: "Different CTH", cls: "bg-rose-50 text-rose-800" },
  { key: "old_only", label: "Only the dump answers", cls: "bg-amber-50 text-amber-800" },
  { key: "new_only", label: "Only the Product Master answers", cls: "bg-cyan-50 text-cyan-800" },
  { key: "none", label: "Neither (asks the operator)", cls: "bg-slate-100 text-slate-700" },
];
const n = (v: number | undefined) => (v ?? 0).toLocaleString();
const TypeIcon = ({ t, className }: { t: string; className?: string }) => (/air/i.test(t) ? <Plane className={className} /> : <Ship className={className} />);

function CountsLine({ c }: { c: ProductImport["counts"] }) {
  const parts = OUTCOMES.filter((o) => (c[o.key] ?? 0) > 0 && o.key !== "same" && o.key !== "repeat");
  if (!parts.length) return <span className="text-xs text-slate-500">{c.rows != null ? `${n(c.rows)} rows, nothing to change` : "—"}</span>;
  return (
    <span className="flex w-52 flex-wrap gap-1 whitespace-normal">
      {parts.map((o) => <span key={o.key} className={`rounded-md px-2 py-0.5 text-xs font-medium ${o.cls}`}>{n(c[o.key])} {o.label.toLowerCase()}</span>)}
    </span>
  );
}

export function ProductMasterSetupPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState(() => new URLSearchParams(window.location.search).get("tenant") ?? "");
  const [data, setData] = useState<ImportsOverview | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [starting, setStarting] = useState<string | null>(null);
  const [checks, setChecks] = useState<LookupCheck[]>([]);
  const [openCheck, setOpenCheck] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    void listTenants().then((t) => {
      const list = t.filter((x) => x.is_active).sort((a, b) => a.name.localeCompare(b.name));
      setTenants(list);
      setTenantId((cur) => cur || list[0]?.id || "");
    }).catch((e) => setError(apiError(e, "Could not load the companies.")));
  }, []);

  const load = useCallback(async () => {
    if (!tenantId) return;
    try {
      const [o, c] = await Promise.all([api.importsOverview(tenantId), api.listChecks(tenantId)]);
      setData(o); setChecks(c); setError("");
    } catch (e) { setError(apiError(e, "Could not load the Product Master.")); }
  }, [tenantId]);
  useEffect(() => {
    setData(null);
    void load();
    const url = new URL(window.location.href);
    if (tenantId) { url.searchParams.set("tenant", tenantId); window.history.replaceState(null, "", url); }
  }, [tenantId, load]);

  const copy = async (d: DumpInfo) => {
    setStarting(d.group_id); setError("");
    try { const imp = await api.copyDump(tenantId, d.group_id); setOpen(imp.id); void load(); }
    catch (e) { setError(apiError(e, "Could not start the copy.")); }
    setStarting(null);
  };
  const compare = async (d: DumpInfo) => {
    setStarting(`check:${d.group_id}`); setError("");
    try { const c = await api.startCheck(tenantId, d.group_id); setOpenCheck(c.id); void load(); }
    catch (e) { setError(apiError(e, "Could not start the check.")); }
    setStarting(null);
  };
  const upload = async (f?: File) => {
    if (fileRef.current) fileRef.current.value = "";
    if (!f) return;
    setStarting("upload"); setError("");
    try { const imp = await api.uploadProducts(tenantId, f); setOpen(imp.id); void load(); }
    catch (e) { setError(apiError(e, "Could not read that file.")); }
    setStarting(null);
  };

  const changed = data?.dumps.filter((d) => d.changed_since_copy).length ?? 0;
  return (
    <AppShell title="Product Master setup" icon={<Boxes className="h-5 w-5" />}
      subtitle="Load each company's products into its Product Master: copy the CTH dumps (read only) and upload other product files. Each Shipment Type's switch decides whether jobs use it."
      actions={tenantId ? <>
        <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" onChange={(e) => void upload(e.target.files?.[0])} />
        <Button className="whitespace-nowrap" onClick={() => fileRef.current?.click()} isLoading={starting === "upload"}><Upload className="h-4 w-4" />Upload product file</Button>
      </> : undefined}>
      <div className="grid gap-4">
        {error && <Alert>{error}</Alert>}
        <FilterBar>
          <FilterField label="Company" width="w-80">
            <FilterSelect value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </FilterSelect>
          </FilterField>
        </FilterBar>

        {!data ? <p className="text-sm text-slate-400">Loading…</p> : <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard tinted tone="brand" label="Products" value={n(data.counts.active)} icon={<Boxes className="h-5 w-5" />} valueCaption="active, company-wide + importer" />
            <StatCard tinted tone="cyan" label="Importer-specific" value={n(data.counts.importer_specific)} icon={<UserRound className="h-5 w-5" />} />
            <StatCard tinted tone="emerald" label="Switched off" value={n(data.counts.inactive)} icon={<CircleSlash className="h-5 w-5" />} valueCaption="gone from their dump" />
            <StatCard tinted tone="amber" label="Dumps changed since copy" value={n(changed)} icon={<RefreshCw className="h-5 w-5" />} />
          </div>

          <Card>
            <div className="border-b border-slate-100 px-5 py-3">
              <p className="font-semibold text-ink">CTH dumps</p>
              <p className="text-xs text-slate-500">Each Shipment Type's dump file, as jobs use it today. Copy reads it into the Product Master; the file is never changed. Re-sync after the dump changes.</p>
            </div>
            <DataTable<DumpInfo>
              rows={data.dumps}
              keyFor={(d) => d.group_id}
              emptyMessage="This company has no CTH dump. Upload a product file instead."
              columns={[
                { header: "Shipment Type", render: (d) => (
                  <span className="flex items-center gap-3">
                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-cyan-50 text-cyan-700"><TypeIcon t={d.mode || d.name} className="h-5 w-5" /></span>
                    <span className="block whitespace-normal break-words min-w-0 max-w-48"><span className="block font-semibold text-ink">{d.name}</span><span className="block text-xs text-slate-500">{d.file_name}</span></span>
                  </span>) },
                { header: "Last copy", render: (d) => (d.copied_at
                  ? <span><span className="block text-slate-800">{formatDateTime(d.copied_at)}</span>{d.last_counts && <CountsLine c={d.last_counts} />}</span>
                  : <span className="text-slate-400">Never copied</span>) },
                { header: "Status", render: (d) => (!d.copied_at
                  ? <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">Not copied</span>
                  : d.changed_since_copy
                    ? <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-700"><RefreshCw className="h-3.5 w-3.5" />Dump changed</span>
                    : <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" />Up to date</span>) },
                { header: "Actions", className: "text-right", render: (d) => (
                  <span className="inline-flex gap-2">
                    {d.copied_at && (
                      <Button size="sm" variant="secondary" className="whitespace-nowrap" isLoading={starting === `check:${d.group_id}`} onClick={() => void compare(d)}>
                        <GitCompare className="h-4 w-4" />Compare</Button>
                    )}
                    <Button size="sm" variant={d.copied_at ? "secondary" : "primary"} isLoading={starting === d.group_id} onClick={() => void copy(d)}>
                      {d.copied_at ? <><RefreshCw className="h-4 w-4" />Re-sync</> : <><Database className="h-4 w-4" />Copy</>}
                    </Button>
                  </span>) },
              ]}
            />
          </Card>

          <SwitchCard tenantId={tenantId} />

          <TryLineCard tenantId={tenantId} groups={data.groups} />

          <OutputsCard tenantId={tenantId} groups={data.groups} />

          <Card>
            <div className="border-b border-slate-100 px-5 py-3">
              <p className="font-semibold text-ink">Same-answer checks</p>
              <p className="text-xs text-slate-500">Compare runs every row of a dump through today's dump lookup and the Product Master lookup. Before jobs switch, the two must agree.</p>
            </div>
            <DataTable<LookupCheck>
              rows={checks}
              keyFor={(c) => c.id}
              emptyMessage="No check yet. Copy a dump, then press Compare."
              onRowClick={(c) => setOpenCheck(c.id)}
              columns={[
                { header: "When", render: (c) => <span><span className="block text-slate-800">{formatDateTime(c.created_at)}</span><span className="block text-xs text-slate-500">by {c.by_name || "—"}</span></span> },
                { header: "Shipment Type", render: (c) => <span className="text-slate-800">{data.dumps.find((d) => d.group_id === c.group_id)?.name ?? "—"}</span> },
                { header: "Result", render: (c) => <CheckLine c={c} /> },
              ]}
            />
          </Card>

          <Card>
            <div className="border-b border-slate-100 px-5 py-3">
              <p className="font-semibold text-ink">Loads</p>
              <p className="text-xs text-slate-500">Every copy and upload, newest first. Open one to see what it found and to load it.</p>
            </div>
            <DataTable<ProductImport>
              rows={data.imports}
              keyFor={(i) => i.id}
              emptyMessage="Nothing loaded yet."
              onRowClick={(i) => setOpen(i.id)}
              columns={[
                { header: "When", render: (i) => <span><span className="block text-slate-800">{formatDateTime(i.created_at)}</span><span className="block text-xs text-slate-500">by {i.applied_by_name || i.by_name || "—"}</span></span> },
                { header: "What", render: (i) => (
                  <span className="flex w-56 items-start gap-2 whitespace-normal break-words">
                    {i.kind === "dump" ? <Database className="mt-0.5 h-4 w-4 shrink-0 text-cyan-600" /> : <FileSpreadsheet className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />}
                    <span><span className="block font-medium text-ink">{i.kind === "dump" ? "Dump copy" : "Upload"}</span><span className="block text-xs text-slate-500">{i.file_name}</span></span>
                  </span>) },
                { header: "Status", render: (i) => <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${STATUS_CLS[i.status]}`}>{STATUS_TEXT[i.status]}</span> },
                { header: "Found", render: (i) => <CountsLine c={i.counts} /> },
              ]}
            />
          </Card>
        </>}
      </div>
      {open && <ImportModal id={open} onClose={() => { setOpen(null); void load(); }} />}
      {openCheck && <CheckModal id={openCheck} name={(g) => data?.dumps.find((d) => d.group_id === g)?.name ?? ""} onClose={() => { setOpenCheck(null); void load(); }} />}
    </AppShell>
  );
}


function CheckLine({ c }: { c: LookupCheck }) {
  if (c.status === "running") return <span className="inline-flex items-center gap-1 rounded-full bg-cyan-50 px-2.5 py-1 text-xs font-medium text-cyan-700"><Loader2 className="h-3.5 w-3.5 animate-spin" />Comparing…</span>;
  if (c.status === "failed") return <span className="rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700">Failed</span>;
  const bad = (c.counts.different ?? 0) + (c.counts.old_only ?? 0) + (c.counts.new_only ?? 0);
  return bad === 0
    ? <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" />Same answer on all {n(c.counts.rows)} rows</span>
    : <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-700"><AlertTriangle className="h-3.5 w-3.5" />{n(bad)} of {n(c.counts.rows)} rows differ</span>;
}

function CheckModal({ id, name, onClose }: { id: string; name: (groupId: string) => string; onClose: () => void }) {
  const [c, setC] = useState<LookupCheck | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<CheckOutcome>("different");
  useEffect(() => { void api.getCheck(id).then(setC).catch((e) => setError(apiError(e, "Could not load the check."))); }, [id]);
  useEffect(() => {
    if (!c || c.status !== "running") return;
    const t = window.setTimeout(() => { void api.getCheck(id).then(setC).catch(() => undefined); }, 2000);
    return () => window.clearTimeout(t);
  }, [c, id]);
  useEffect(() => {
    if (!c?.samples) return;
    const first = CHECK_OUTCOMES.find((o) => (c.samples?.[o.key]?.length ?? 0) > 0);
    if (first) setTab((cur) => ((c.samples?.[cur]?.length ?? 0) > 0 ? cur : first.key));
  }, [c]);
  if (!c) return <Modal open onClose={onClose} title="Same-answer check">{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-400">Loading…</p>}</Modal>;
  const samples: CheckSample[] = c.samples?.[tab] ?? [];
  return (
    <Modal open onClose={onClose} maxWidth="max-w-4xl" title={`Same-answer check - ${name(c.group_id)}`}>
      <div className="grid gap-4">
        {c.status === "running" ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center">
            <Loader2 className="h-8 w-8 animate-spin text-brand-600" />
            <p className="font-medium text-ink">Comparing every row of the dump…</p>
            <p className="text-sm text-slate-500">A big dump takes a minute or two. You can close this - it keeps going.</p>
          </div>
        ) : <>
          {c.status === "failed" && <Alert>{c.error || "The check failed."}</Alert>}
          <p className="text-sm text-slate-600">Each different part code + description in the dump, looked up the way a job line is today and through the Product Master (company-wide, no importer).</p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            <span className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700"><b className="block text-lg text-ink">{n(c.counts.rows)}</b>lines checked</span>
            {CHECK_OUTCOMES.map((o) => <span key={o.key} className={`rounded-lg px-3 py-2 text-sm ${o.cls}`}><b className="block text-lg">{n(c.counts[o.key])}</b>{o.label}</span>)}
          </div>
          {(c.counts.none ?? 0) > 0 && <p className="text-xs text-slate-500">"Neither" lines are the ones the dump itself cannot settle (the same description under several CTHs): both ask the operator, so they count as agreeing.</p>}
          <Tabs value={tab} onChange={(k) => setTab(k as CheckOutcome)}
            items={CHECK_OUTCOMES.filter((o) => o.key !== "same" && (c.samples?.[o.key]?.length ?? 0) > 0).map((o) => ({ key: o.key, label: o.label, count: c.counts[o.key] }))} />
          {samples.length > 0 && (
            <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200">
              <DataTable<CheckSample>
                rows={samples}
                keyFor={(s) => `${s.row}|${s.part_code}|${s.description}`}
                columns={[
                  { header: "Row", render: (s) => <span className="text-xs text-slate-500">{s.row}</span> },
                  { header: "Part code", render: (s) => <span className="font-mono text-xs">{s.part_code || "—"}</span> },
                  { header: "Description", render: (s) => <span className="block w-64 whitespace-normal text-xs">{s.description || "—"}</span> },
                  { header: "Dump lookup", render: (s) => <span className="font-mono text-xs">{s.old || "—"}{s.old_on && <span className="block font-sans text-slate-500">{s.old_on}</span>}</span> },
                  { header: "Product Master", render: (s) => <span className="font-mono text-xs">{s.new || "—"}{s.new_on && <span className="block font-sans text-slate-500">{s.new_on}</span>}</span> },
                ]}
              />
            </div>
          )}
          {samples.length > 0 && <p className="text-xs text-slate-500">The first 50 of each kind are shown.</p>}
        </>}
        <div className="flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>
      </div>
    </Modal>
  );
}

const SCOPE_TEXT: Record<string, string> = { importer: "the importer's own product", company: "a company-wide product" };

type Group = ImportsOverview["groups"][number];

function TryLineCard({ tenantId, groups }: { tenantId: string; groups: Group[] }) {
  const [f, setF] = useState({ part_code: "", description: "", importer: "", origin: "", group_id: "", on: "" });
  const [res, setRes] = useState<TryResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setRes(null); setError(""); }, [tenantId]);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const go = async () => {
    setBusy(true); setError("");
    try { setRes(await api.tryLine({ tenant_id: tenantId, ...f, group_id: f.group_id || undefined, on: f.on || undefined })); }
    catch (e) { setError(apiError(e, "Could not look it up.")); setRes(null); }
    setBusy(false);
  };
  const duties = Object.entries(res?.new.duties ?? {});
  return (
    <Card>
      <div className="border-b border-slate-100 px-5 py-3">
        <p className="font-semibold text-ink">Try a line</p>
        <p className="text-xs text-slate-500">What the Product Master would give a job line, and what today's dump lookup gives for the same line.</p>
      </div>
      <div className="grid gap-4 p-5">
        <div className="grid gap-3 sm:grid-cols-3">
          <Input label="Part code" value={f.part_code} onChange={set("part_code")} />
          <Input label="Description" value={f.description} onChange={set("description")} />
          <label className="flex flex-col gap-1.5">
            <span className="text-sm font-medium text-slate-700">Shipment Type</span>
            <FilterSelect value={f.group_id} onChange={set("group_id")}>
              <option value="">Any (no dump to compare)</option>
              {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
            </FilterSelect>
          </label>
          <Input label="Importer (optional)" value={f.importer} onChange={set("importer")} />
          <Input label="Origin country (optional)" value={f.origin} onChange={set("origin")} />
          <Input label="Date (optional)" type="date" value={f.on} onChange={set("on")} />
        </div>
        <div className="flex justify-end">
          <Button onClick={() => void go()} isLoading={busy} disabled={!f.part_code.trim() && !f.description.trim()}><Search className="h-4 w-4" />Look up</Button>
        </div>
        {error && <Alert>{error}</Alert>}
        {res && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-4">
              <p className="text-xs font-medium uppercase text-slate-500">Product Master</p>
              {res.new.cth ? <>
                <p className="mt-1 font-mono text-lg font-semibold text-ink">{res.new.cth}</p>
                <p className="text-xs text-slate-500">matched on {res.new.matched_on}, from {SCOPE_TEXT[res.new.scope] ?? "—"}</p>
                {res.product && <p className="mt-2 text-sm text-slate-700">{res.product.part_code || "—"} · {res.product.description || "—"}{res.product.importer && ` · ${res.product.importer}`}</p>}
                <div className="mt-2 flex flex-wrap gap-1">
                  {duties.length ? duties.map(([k, d]) => (
                    <span key={k} className="max-w-64 truncate rounded-md bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800">{k.replace(/_/g, " ")}: {d.notification}{d.serial ? ` / ${d.serial}` : ""}</span>
                  )) : <span className="text-xs text-slate-500">No duty values for this line.</span>}
                </div>
              </> : <p className="mt-1 text-sm text-slate-600">No answer - the operator would be asked.</p>}
            </div>
            <div className="rounded-xl border border-slate-200 p-4">
              <p className="text-xs font-medium uppercase text-slate-500">Today's dump lookup</p>
              {!res.old ? <p className="mt-1 text-sm text-slate-500">Pick a Shipment Type with a dump to compare.</p>
                : !res.old.ready ? <p className="mt-1 text-sm text-slate-500">The dump is being read - look up again in a minute.</p>
                  : res.old.cth ? <>
                    <p className="mt-1 font-mono text-lg font-semibold text-ink">{res.old.cth}</p>
                    <p className="text-xs text-slate-500">matched on {res.old.matched_on}</p>
                  </> : <p className="mt-1 text-sm text-slate-600">No answer - the operator would be asked.</p>}
              {res.old?.ready && (
                res.old.cth === res.new.cth
                  ? <p className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" />Same answer</p>
                  : <p className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-amber-700"><AlertTriangle className="h-3.5 w-3.5" />Different answer</p>
              )}
            </div>
            {f.group_id && (
              <div className="rounded-xl border border-slate-200 sm:col-span-2">
                <p className="border-b border-slate-100 px-4 py-2 text-xs font-medium uppercase text-slate-500">Into the ERP Excel (once switched on)</p>
                {res.outputs.length ? (
                  <div className="grid gap-x-6 gap-y-1 p-4 sm:grid-cols-2">
                    {res.outputs.map((o) => (
                      <span key={o.slot} className="flex items-center gap-2 text-sm">
                        <span className="w-40 shrink-0 truncate font-mono text-xs text-slate-600">{o.column}</span>
                        <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        {o.value ? <span className="font-mono text-xs font-semibold text-ink">{o.value}</span> : <span className="text-xs text-slate-400">left as it is</span>}
                      </span>
                    ))}
                  </div>
                ) : <p className="px-4 py-3 text-sm text-slate-500">No columns chosen for this Shipment Type yet - see "Where the answers go".</p>}
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

function OutputsCard({ tenantId, groups }: { tenantId: string; groups: Group[] }) {
  const [groupId, setGroupId] = useState("");
  const [info, setInfo] = useState<OutputsInfo | null>(null);
  const [mapping, setMapping] = useState<Record<string, OutputTarget>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => { setGroupId(groups[0]?.id ?? ""); }, [groups]);
  useEffect(() => {
    setInfo(null); setError(""); setSaved(false);
    if (!groupId) return;
    void api.getOutputs(tenantId, groupId).then((i) => { setInfo(i); setMapping(i.mapping); })
      .catch((e) => setError(apiError(e, "Could not load the ERP Excel columns.")));
  }, [tenantId, groupId]);

  const keyOf = (s: OutputSlot) => `${s.duty_type}.${s.part}`;
  const colKey = (t?: OutputTarget) => (t ? `${t.sheet}\u0001${t.column}` : "");
  const sheets = new Set(info?.columns.map((c) => c.sheet) ?? []);
  const colLabel = (sheet: string, column: string) => (sheets.size > 1 ? `${sheet} / ${column}` : column);
  const pick = (slot: string, value: string) => {
    setSaved(false);
    const next = { ...mapping };
    if (!value) delete next[slot];
    else { const [sheet, column] = value.split("\u0001"); next[slot] = { sheet, column }; }
    setMapping(next);
  };
  const guessCount = info ? Object.keys(info.suggested).filter((k) => !mapping[k]).length : 0;
  const useGuesses = () => { if (info) { setSaved(false); setMapping({ ...info.suggested, ...mapping }); } };
  const save = async () => {
    setBusy(true); setError("");
    try {
      const r = await api.saveOutputs(tenantId, groupId, mapping);
      setMapping(r.mapping); setInfo((cur) => (cur ? { ...cur, mapping: r.mapping } : cur)); setSaved(true);
    }
    catch (e) { setError(apiError(e, "Could not save.")); }
    setBusy(false);
  };
  const changed = info && JSON.stringify(Object.entries(mapping).sort()) !== JSON.stringify(Object.entries(info.mapping).sort());

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-3">
        <div>
          <p className="font-semibold text-ink">Where the answers go</p>
          <p className="text-xs text-slate-500">Per Shipment Type: which ERP Excel column gets the CTH and each duty value. Used once the Shipment Type is switched on; nothing changes before that.</p>
        </div>
        <div className="w-72">
          <FilterSelect value={groupId} onChange={(e) => setGroupId(e.target.value)}>
            {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </FilterSelect>
        </div>
      </div>
      <div className="grid gap-3 p-5">
        {error && <Alert>{error}</Alert>}
        {!groupId ? <p className="text-sm text-slate-500">This company has no Shipment Types.</p>
          : !info ? (!error && <p className="text-sm text-slate-400">Loading…</p>)
            : !info.columns.length ? <p className="text-sm text-slate-500">This Shipment Type has no ERP Excel columns set up.</p> : <>
              {guessCount > 0 && (
                <p className="flex flex-wrap items-center gap-2 rounded-lg border border-cyan-200 bg-cyan-50 px-3.5 py-2.5 text-sm text-cyan-800">
                  <Sparkles className="h-4 w-4" />{guessCount} column{guessCount === 1 ? "" : "s"} found by their headings.
                  <Button size="sm" variant="secondary" onClick={useGuesses}><Wand2 className="h-4 w-4" />Fill them in</Button>
                </p>
              )}
              <div className="rounded-xl border border-slate-200">
                <DataTable<OutputSlot>
                  rows={info.slots}
                  keyFor={keyOf}
                  columns={[
                    { header: "Answer", render: (s) => <span><span className="block font-medium text-ink">{s.duty_name}</span>{s.duty_type !== "CTH" && <span className="block text-xs text-slate-500">{s.part_label}</span>}</span> },
                    { header: "ERP Excel column", render: (s) => (
                      <span className="block w-72">
                        <FilterSelect value={colKey(mapping[keyOf(s)])} onChange={(e) => pick(keyOf(s), e.target.value)}>
                          <option value="">Not sent</option>
                          {info.columns.map((c) => {
                            const used = Object.entries(mapping).find(([k, t]) => k !== keyOf(s) && colKey(t) === colKey(c));
                            return <option key={colKey(c)} value={colKey(c)} disabled={!!used}>{colLabel(c.sheet, c.column)}{used ? " (used)" : ""}</option>;
                          })}
                        </FilterSelect>
                      </span>) },
                    { header: "Today", render: (s) => {
                      const t = mapping[keyOf(s)];
                      const c = t && info.columns.find((x) => colKey(x) === colKey(t));
                      if (!c) return <span className="text-xs text-slate-400">—</span>;
                      return (
                        <span className="block w-64 whitespace-normal text-xs text-slate-600">
                          {c.fixed_skills > 0 ? <span className="rounded-md bg-amber-50 px-2 py-0.5 font-medium text-amber-800">{c.fixed_skills} Fixed value skill{c.fixed_skills === 1 ? "" : "s"} fill it</span>
                            : c.on_screen ? `From the job screen (${c.field})` : c.now ? `Always "${c.now}"` : "Empty"}
                        </span>);
                    } },
                  ]}
                />
              </div>
              <div className="flex items-center justify-end gap-3">
                {saved && !changed && <span className="inline-flex items-center gap-1 text-sm text-emerald-700"><CheckCircle2 className="h-4 w-4" />Saved</span>}
                <Button onClick={() => void save()} isLoading={busy} disabled={!changed}><Save className="h-4 w-4" />Save</Button>
              </div>
              <PastJobs tenantId={tenantId} groupId={groupId} ready={Object.keys(info.mapping).length > 0 && !changed} labels={Object.fromEntries(info.slots.map((s) => [keyOf(s), s.label]))} />
            </>}
      </div>
    </Card>
  );
}

const JOB_OUTCOMES: { key: JobOutcome | "team_changed"; label: string; cls: string }[] = [
  { key: "different", label: "Different", cls: "bg-rose-50 text-rose-800" },
  { key: "pm_blank", label: "No Product Master answer", cls: "bg-amber-50 text-amber-800" },
  { key: "pm_only", label: "Only the Product Master", cls: "bg-cyan-50 text-cyan-800" },
  { key: "team_changed", label: "Changed by the team after entry", cls: "bg-violet-50 text-violet-800" },
];
const pct = (a?: number, b?: number) => (b ? `${Math.round(((a ?? 0) * 1000) / b) / 10}%` : "—");

function PastJobs({ tenantId, groupId, ready, labels }: { tenantId: string; groupId: string; ready: boolean; labels: Record<string, string> }) {
  const [checks, setChecks] = useState<JobCheck[]>([]);
  const [limit, setLimit] = useState("200");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setChecks((await api.listJobChecks(tenantId)).filter((c) => c.group_id === groupId)); } catch { /* the list is optional */ }
  }, [tenantId, groupId]);
  useEffect(() => { void load(); }, [load]);
  const run = async () => {
    setBusy(true); setError("");
    try {
      const c = await api.startJobCheck({ tenant_id: tenantId, group_id: groupId, limit: Number(limit), date_from: from || undefined, date_to: to || undefined });
      setOpen(c.id); void load();
    } catch (e) { setError(apiError(e, "Could not start the comparison.")); }
    setBusy(false);
  };
  return (
    <div className="grid gap-3 rounded-xl border border-slate-200 p-4">
      <div>
        <p className="font-semibold text-ink">Compare with past jobs</p>
        <p className="text-xs text-slate-500">Each past job's ERP Excel (and what the team changed after entry, from Skill Studio's checklist comparisons) beside what the Product Master would have put in these columns. Only reads; nothing on the jobs changes.</p>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex w-40 flex-col gap-1.5"><span className="text-sm font-medium text-slate-700">Jobs</span>
          <FilterSelect value={limit} onChange={(e) => setLimit(e.target.value)}>
            {["50", "100", "200", "500", "1000"].map((v) => <option key={v} value={v}>Latest {v}</option>)}
          </FilterSelect>
        </label>
        <div className="w-44"><Input label="From (optional)" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
        <div className="w-44"><Input label="To (optional)" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></div>
        <Button onClick={() => void run()} isLoading={busy} disabled={!ready}><History className="h-4 w-4" />Compare</Button>
        {!ready && <span className="text-xs text-slate-500">Save the columns first.</span>}
      </div>
      {error && <Alert>{error}</Alert>}
      {checks.length > 0 && (
        <DataTable<JobCheck>
          rows={checks}
          keyFor={(c) => c.id}
          onRowClick={(c) => setOpen(c.id)}
          columns={[
            { header: "When", render: (c) => <span><span className="block text-slate-800">{formatDateTime(c.created_at)}</span><span className="block text-xs text-slate-500">by {c.by_name || "—"}</span></span> },
            { header: "Jobs", render: (c) => <span className="text-slate-800">{c.status === "done" ? `${n(c.counts.jobs)} jobs, ${n(c.counts.lines)} lines` : "—"}</span> },
            { header: "Result", render: (c) => (c.status === "running"
              ? <span className="inline-flex items-center gap-1 rounded-full bg-cyan-50 px-2.5 py-1 text-xs font-medium text-cyan-700"><Loader2 className="h-3.5 w-3.5 animate-spin" />Comparing…</span>
              : c.status === "failed" ? <span className="rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700">Failed</span>
                : <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">{pct(c.counts.same, c.counts.values)} the same</span>) },
          ]}
        />
      )}
      {open && <JobCheckModal id={open} labels={labels} onClose={() => { setOpen(null); void load(); }} />}
    </div>
  );
}

function JobCheckModal({ id, labels, onClose }: { id: string; labels: Record<string, string>; onClose: () => void }) {
  const [c, setC] = useState<JobCheck | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<JobOutcome | "team_changed">("different");
  useEffect(() => { void api.getJobCheck(id).then(setC).catch((e) => setError(apiError(e, "Could not load the comparison."))); }, [id]);
  useEffect(() => {
    if (!c || c.status !== "running") return;
    const t = window.setTimeout(() => { void api.getJobCheck(id).then(setC).catch(() => undefined); }, 2000);
    return () => window.clearTimeout(t);
  }, [c, id]);
  useEffect(() => {
    if (!c?.samples) return;
    const first = JOB_OUTCOMES.find((o) => (c.samples?.[o.key]?.length ?? 0) > 0);
    if (first) setTab((cur) => ((c.samples?.[cur]?.length ?? 0) > 0 ? cur : first.key));
  }, [c]);
  if (!c) return <Modal open onClose={onClose} title="Compare with past jobs">{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-400">Loading…</p>}</Modal>;
  const k = c.counts;
  const samples: JobSample[] = c.samples?.[tab] ?? [];
  const slotRows = Object.entries(k.slots ?? {}).map(([slot, v]) => ({ slot, ...v }));
  return (
    <Modal open onClose={onClose} maxWidth="max-w-5xl" title="Compare with past jobs">
      <div className="grid gap-4">
        {c.status === "running" ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center">
            <Loader2 className="h-8 w-8 animate-spin text-brand-600" />
            <p className="font-medium text-ink">Reading the past jobs' ERP Excel files…</p>
            <p className="text-sm text-slate-500">200 jobs take a minute or two. You can close this - it keeps going.</p>
          </div>
        ) : c.status === "failed" ? <Alert>{c.error || "The comparison failed."}</Alert> : <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <span className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700"><b className="block text-lg text-ink">{n(k.jobs)}</b>jobs ({n(k.lines)} lines)</span>
            <span className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800"><b className="block text-lg">{pct(k.same, k.values)}</b>the same ({n(k.same)} of {n(k.values)} values)</span>
            <span className="rounded-lg bg-violet-50 px-3 py-2 text-sm text-violet-800"><b className="block text-lg">{n(k.team_changed)}</b>changed by the team after entry</span>
            <span className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800"><b className="block text-lg">{n(k.pm_had_it)}</b>of those the Product Master already had</span>
          </div>
          {(k.jobs_no_excel ?? 0) > 0 && <p className="text-xs text-slate-500">{n(k.jobs_no_excel)} job(s) left out: no ERP Excel kept for them.</p>}
          {(k.no_product_columns?.length ?? 0) > 0 && <Alert>Sheet {k.no_product_columns?.join(", ")} has no part code or description column, so its lines cannot be looked up.</Alert>}
          <div className="rounded-xl border border-slate-200">
            <DataTable<{ slot: string } & Record<JobOutcome, number>>
              rows={slotRows}
              keyFor={(r) => r.slot}
              emptyMessage="No values to compare."
              columns={[
                { header: "Column", render: (r) => <span className="font-medium text-ink">{labels[r.slot] ?? r.slot}</span> },
                { header: "Same", render: (r) => <span className="text-emerald-700">{n(r.same)} <span className="text-xs text-slate-500">({pct(r.same, r.same + r.different + r.pm_blank + r.pm_only)})</span></span> },
                { header: "Different", render: (r) => <span className={r.different ? "font-medium text-rose-700" : "text-slate-500"}>{n(r.different)}</span> },
                { header: "No PM answer", render: (r) => <span className={r.pm_blank ? "text-amber-700" : "text-slate-500"}>{n(r.pm_blank)}</span> },
                { header: "Only PM", render: (r) => <span className={r.pm_only ? "text-cyan-700" : "text-slate-500"}>{n(r.pm_only)}</span> },
              ]}
            />
          </div>
          <Tabs value={tab} onChange={(x) => setTab(x as JobOutcome | "team_changed")}
            items={JOB_OUTCOMES.filter((o) => (c.samples?.[o.key]?.length ?? 0) > 0).map((o) => ({ key: o.key, label: o.label, count: o.key === "team_changed" ? k.team_changed : k[o.key as JobOutcome] }))} />
          {samples.length > 0 && (
            <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200">
              <DataTable<JobSample>
                rows={samples}
                keyFor={(s) => `${s.job_id}|${s.sheet}|${s.line}|${s.slot}`}
                columns={[
                  { header: "Job", render: (s) => <span className="text-xs"><span className="block font-medium text-ink">{s.job}</span><span className="text-slate-500">line {s.line}</span></span> },
                  { header: "Part / description", render: (s) => <span className="block w-48 whitespace-normal text-xs"><span className="font-mono">{s.part_code || "—"}</span> {s.description}</span> },
                  { header: "Column", render: (s) => <span className="block w-32 whitespace-normal text-xs">{labels[s.slot] ?? s.slot}</span> },
                  { header: "Sent", render: (s) => <span className="font-mono text-xs">{s.sent || "—"}</span> },
                  { header: "Final", render: (s) => <span className="font-mono text-xs">{s.final || "—"}</span> },
                  { header: "Product Master", render: (s) => <span className="font-mono text-xs font-semibold">{s.new || "—"}</span> },
                ]}
              />
            </div>
          )}
          {samples.length > 0 && <p className="text-xs text-slate-500">The first 50 of each kind are shown. "Final" is the latest checklist's value where the team changed it after entry, otherwise what was sent.</p>}
        </>}
        <div className="flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>
      </div>
    </Modal>
  );
}


// ---------------------------------------------------------------- CTH phase 2: which list jobs use

const MODE_TEXT: Record<api.SwitchMode, string> = {
  off: "Off - the CTH dump",
  shadow: "Shadow - dump, Product Master recorded",
  on: "On - Product Master first",
};
const SHADOW_OUTCOMES: { key: api.ShadowOutcome; label: string; cls: string }[] = [
  { key: "same", label: "Same", cls: "bg-emerald-50 text-emerald-800" },
  { key: "different", label: "Different", cls: "bg-rose-50 text-rose-800" },
  { key: "dump_only", label: "Only the dump", cls: "bg-amber-50 text-amber-800" },
  { key: "master_only", label: "Only the Product Master", cls: "bg-cyan-50 text-cyan-800" },
  { key: "candidates_differ", label: "AI choices differ", cls: "bg-violet-50 text-violet-800" },
  { key: "neither", label: "Neither", cls: "bg-slate-100 text-slate-700" },
];
const SHADOW_DAYS = 7;

function ShadowCounts({ g }: { g?: api.ShadowGroup }) {
  if (!g || !g.lines) return <span className="text-xs text-slate-400">No job lines in the last {SHADOW_DAYS} days</span>;
  const parts = SHADOW_OUTCOMES.filter((o) => (g.outcomes[o.key] ?? 0) > 0);
  return (
    <span className="flex w-64 flex-wrap gap-1 whitespace-normal">
      <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">{n(g.jobs)} jobs, {n(g.lines)} lines</span>
      {parts.map((o) => <span key={o.key} className={`rounded-md px-2 py-0.5 text-xs font-medium ${o.cls}`}>{n(g.outcomes[o.key])} {o.label.toLowerCase()}</span>)}
    </span>
  );
}

function SwitchCard({ tenantId }: { tenantId: string }) {
  const [rows, setRows] = useState<api.SwitchRow[] | null>(null);
  const [modes, setModes] = useState<api.SwitchMode[]>([]);
  const [shadow, setShadow] = useState<Record<string, api.ShadowGroup>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<{ row: api.SwitchRow; mode: api.SwitchMode } | null>(null);
  const [linesOf, setLinesOf] = useState<api.SwitchRow | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, r] = await Promise.all([api.listSwitches(tenantId), api.shadowResults(tenantId, SHADOW_DAYS)]);
      setRows(s.switches); setModes(s.settable_modes);
      setShadow(Object.fromEntries(r.groups.map((g) => [g.group_id, g])));
      setError("");
    } catch (e) { setError(apiError(e, "Could not load the switches.")); }
  }, [tenantId]);
  useEffect(() => { setRows(null); void load(); }, [load]);

  const set = async (row: api.SwitchRow, mode: api.SwitchMode) => {
    setConfirm(null); setBusy(row.group_id); setError("");
    try { await api.setSwitch(tenantId, row.group_id, mode); await load(); }
    catch (e) { setError(apiError(e, "Could not change the switch.")); }
    setBusy(null);
  };
  const pick = (row: api.SwitchRow, mode: api.SwitchMode) => {
    if (mode === row.mode) return;
    if (mode === "on") setConfirm({ row, mode });
    else void set(row, mode);
  };

  return (
    <Card>
      <div className="border-b border-slate-100 px-5 py-3">
        <p className="font-semibold text-ink">Which list jobs use</p>
        <p className="text-xs text-slate-500">
          Per Shipment Type. Shadow: jobs use the dump and the Product Master's answer is recorded beside it. On: the Product Master answers first, the dump only for a part the Product Master does not know; lines are still recorded.
          Changes on the CTH Master page and dump uploads are loaded into the Product Master by themselves.
        </p>
      </div>
      <div className="grid gap-3 p-5">
        {error && <Alert>{error}</Alert>}
        {!rows ? (!error && <p className="text-sm text-slate-400">Loading…</p>) : (
          <div className="rounded-xl border border-slate-200">
            <DataTable<api.SwitchRow>
              rows={rows}
              keyFor={(r) => r.group_id}
              emptyMessage="This company has no Shipment Types."
              columns={[
                { header: "Shipment Type", render: (r) => (
                  <span className="block whitespace-normal break-words min-w-32 max-w-48"><span className="block font-semibold text-ink">{r.name}</span>
                    {r.changed_at && <span className="block text-xs text-slate-500">changed {formatDateTime(r.changed_at)}{r.changed_by_name ? ` by ${r.changed_by_name}` : ""}</span>}</span>) },
                { header: "Jobs read", render: (r) => (
                  <span className="flex w-56 items-center gap-2">
                    <FilterSelect value={r.mode} disabled={busy === r.group_id} onChange={(e) => pick(r, e.target.value as api.SwitchMode)}>
                      {(["off", "shadow", "on"] as api.SwitchMode[]).map((m) => <option key={m} value={m} disabled={!modes.includes(m)}>{MODE_TEXT[m]}</option>)}
                    </FilterSelect>
                    {busy === r.group_id && <Loader2 className="h-4 w-4 animate-spin text-slate-400" />}
                  </span>) },
                { header: `Last ${SHADOW_DAYS} days`, render: (r) => <ShadowCounts g={shadow[r.group_id]} /> },
                { header: "Actions", className: "text-right", render: (r) => (
                  shadow[r.group_id]?.lines
                    ? <Button size="sm" variant="secondary" className="whitespace-nowrap" onClick={() => setLinesOf(r)}><Search className="h-4 w-4" />Lines that differ</Button>
                    : null) },
              ]}
            />
          </div>
        )}
      </div>
      {confirm && (
        <Modal open title={`Switch ${confirm.row.name} On?`} onClose={() => setConfirm(null)} maxWidth="max-w-lg">
          <div className="grid gap-4">
            <p className="text-sm text-slate-700">
              From the next job, a CTH line is answered from the Product Master first. The dump answers only a part or description the Product Master does not know.
              Shadow results keep being recorded, and you can switch back to Shadow at any time.
            </p>
            <ShadowCounts g={shadow[confirm.row.group_id]} />
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setConfirm(null)}>Cancel</Button>
              <Button onClick={() => void set(confirm.row, confirm.mode)}><CheckCircle2 className="h-4 w-4" />Switch On</Button>
            </div>
          </div>
        </Modal>
      )}
      {linesOf && <ShadowLinesModal tenantId={tenantId} row={linesOf} onClose={() => setLinesOf(null)} />}
    </Card>
  );
}

function ShadowLinesModal({ tenantId, row, onClose }: { tenantId: string; row: api.SwitchRow; onClose: () => void }) {
  const [lines, setLines] = useState<api.ShadowLine[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    void api.shadowResults(tenantId, SHADOW_DAYS, row.group_id).then((r) => setLines(r.lines ?? []))
      .catch((e) => setError(apiError(e, "Could not load the lines.")));
  }, [tenantId, row.group_id]);
  const label = (o: api.ShadowOutcome) => SHADOW_OUTCOMES.find((x) => x.key === o);
  return (
    <Modal open title={`${row.name} - lines where the two lists differ`} onClose={onClose} maxWidth="max-w-5xl">
      <div className="grid gap-3">
        <p className="text-xs text-slate-500">The newest 50 job lines of the last {SHADOW_DAYS} days where the dump and the Product Master did not give the same answer.</p>
        {error && <Alert>{error}</Alert>}
        {!lines ? (!error && <p className="text-sm text-slate-400">Loading…</p>) : (
          <div className="max-h-[60vh] overflow-auto rounded-xl border border-slate-200">
            <DataTable<api.ShadowLine>
              rows={lines}
              keyFor={(l) => `${l.job_id}:${l.field}:${l.line}`}
              emptyMessage="No differences - every line gave the same answer both ways."
              columns={[
                { header: "Job", render: (l) => <span><span className="block font-medium text-ink">{l.job || "—"}</span>{l.at && <span className="block text-xs text-slate-500">{formatDateTime(l.at)}</span>}</span> },
                { header: "Part / description", render: (l) => <span className="block w-72 whitespace-normal"><span className="block text-slate-800">{l.part || "—"}</span><span className="block text-xs text-slate-500">{l.description}</span></span> },
                { header: "Dump", render: (l) => <span className="font-mono text-slate-800">{l.dump_cth || "—"}</span> },
                { header: "Product Master", render: (l) => <span className="font-mono text-slate-800">{l.master_cth || "—"}</span> },
                { header: "Result", render: (l) => { const o = label(l.outcome); return <span className={`rounded-md px-2 py-0.5 text-xs font-medium ${o?.cls ?? ""}`}>{o?.label ?? l.outcome}</span>; } },
              ]}
            />
          </div>
        )}
      </div>
    </Modal>
  );
}
