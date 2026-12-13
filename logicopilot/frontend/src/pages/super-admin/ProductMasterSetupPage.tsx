// Super Admin > Platform Master Data > Product Master setup (Product Master phase 3, 13 Dec 2026).
// Per company: copy each Shipment Type's CTH dump into the company's Product Master (the dump file is
// only read, never changed) and re-sync it when the dump changes; upload any other product file with
// a column mapping. Every load is counted first (what it will add, change, leave, and the conflicts
// a person must look at) and only loaded on "Load into Product Master". No job reads the Product
// Master yet (docs/knowledge/modules/product-master.md).
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle, Boxes, Building2, CheckCircle2, CircleSlash, Database, FileSpreadsheet, Loader2, Plane, RefreshCw,
  Ship, Upload, UserRound,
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
import type { DumpInfo, ImportOutcome, ImportSample, ImportsOverview, ProductImport } from "../../api/productMaster";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";

const OUTCOMES: { key: ImportOutcome; label: string; cls: string }[] = [
  { key: "add", label: "New", cls: "bg-emerald-50 text-emerald-800" },
  { key: "update", label: "Changed", cls: "bg-cyan-50 text-cyan-800" },
  { key: "same", label: "Already the same", cls: "bg-slate-100 text-slate-700" },
  { key: "conflict", label: "Conflicts", cls: "bg-amber-50 text-amber-800" },
  { key: "switch_off", label: "Switched off", cls: "bg-rose-50 text-rose-800" },
  { key: "skip", label: "Skipped", cls: "bg-slate-100 text-slate-700" },
  { key: "repeat", label: "Repeated in file", cls: "bg-slate-100 text-slate-700" },
];
const STATUS_TEXT: Record<ProductImport["status"], string> = {
  mapping: "Mapping columns", reading: "Counting…", ready: "Counted - not loaded", applying: "Loading…", done: "Loaded", failed: "Failed",
};
const STATUS_CLS: Record<ProductImport["status"], string> = {
  mapping: "bg-slate-100 text-slate-700", reading: "bg-cyan-50 text-cyan-700", ready: "bg-amber-50 text-amber-700",
  applying: "bg-cyan-50 text-cyan-700", done: "bg-emerald-50 text-emerald-700", failed: "bg-rose-50 text-rose-700",
};
const n = (v: number | undefined) => (v ?? 0).toLocaleString();
const TypeIcon = ({ t, className }: { t: string; className?: string }) => (/air/i.test(t) ? <Plane className={className} /> : <Ship className={className} />);

function CountsLine({ c }: { c: ProductImport["counts"] }) {
  const parts = OUTCOMES.filter((o) => (c[o.key] ?? 0) > 0 && o.key !== "same" && o.key !== "repeat");
  if (!parts.length) return <span className="text-xs text-slate-500">{c.rows != null ? `${n(c.rows)} rows, nothing to change` : "—"}</span>;
  return (
    <span className="flex w-64 flex-wrap gap-1 whitespace-normal">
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
    try { setData(await api.importsOverview(tenantId)); setError(""); } catch (e) { setError(apiError(e, "Could not load the Product Master.")); }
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
      subtitle="Load each company's products into its Product Master: copy the CTH dumps (read only) and upload other product files. Jobs do not use it yet."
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
                    <span><span className="block font-semibold text-ink">{d.name}</span><span className="block text-xs text-slate-500">{d.file_name}</span></span>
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
                  <Button size="sm" variant={d.copied_at ? "secondary" : "primary"} isLoading={starting === d.group_id} onClick={() => void copy(d)}>
                    {d.copied_at ? <><RefreshCw className="h-4 w-4" />Re-sync</> : <><Database className="h-4 w-4" />Copy</>}
                  </Button>) },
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
                  <span className="flex w-64 items-start gap-2 whitespace-normal">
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
    </AppShell>
  );
}

function ImportModal({ id, onClose }: { id: string; onClose: () => void }) {
  const [imp, setImp] = useState<ProductImport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [importer, setImporter] = useState("");
  const [onConflict, setOnConflict] = useState<"keep" | "replace">("keep");
  const [remap, setRemap] = useState(false);
  const [tab, setTab] = useState<ImportOutcome>("add");

  const take = (i: ProductImport) => {
    setImp(i);
    if (i.mapping) setMapping(i.mapping);
    setImporter(i.options?.importer ?? "");
    setOnConflict(i.options?.on_conflict ?? "keep");
    const first = OUTCOMES.find((o) => (i.samples?.[o.key]?.length ?? 0) > 0);
    if (first) setTab((cur) => ((i.samples?.[cur]?.length ?? 0) > 0 ? cur : first.key));
  };
  useEffect(() => { void api.getImport(id).then(take).catch((e) => setError(apiError(e, "Could not load it."))); }, [id]);
  useEffect(() => {
    if (!imp || (imp.status !== "reading" && imp.status !== "applying")) return;
    const t = window.setTimeout(() => { void api.getImport(id).then(take).catch(() => undefined); }, 2000);
    return () => window.clearTimeout(t);
  }, [imp, id]);

  const run = async (fn: () => Promise<ProductImport>) => {
    setBusy(true); setError("");
    try { take(await fn()); setRemap(false); } catch (e) { setError(apiError(e, "That did not work.")); }
    setBusy(false);
  };
  if (!imp) return <Modal open onClose={onClose} title="Load">{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-400">Loading…</p>}</Modal>;

  const mappingStep = imp.kind === "upload" && (imp.status === "mapping" || remap || (imp.status === "failed" && !imp.counts?.rows));
  const working = imp.status === "reading" || imp.status === "applying";
  const samples: ImportSample[] = (imp.samples?.[tab] as ImportSample[] | undefined) ?? [];
  return (
    <Modal open onClose={busy ? () => undefined : onClose} maxWidth="max-w-4xl"
      title={`${imp.kind === "dump" ? "Dump copy" : "Upload"} - ${imp.file_name}`}>
      <div className="grid gap-4">
        {mappingStep ? <>
          <p className="text-sm text-slate-600">
            Which column holds what? {imp.options?.mapping_saved ? "This layout was mapped before - the same mapping is filled in." : "A guess is filled in - check it."}
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            {(imp.fields ?? []).map((f) => (
              <label key={f.key} className="flex flex-col gap-1.5">
                <span className="text-sm font-medium text-slate-700">{f.label}{(f.key === "cth") && <span className="text-rose-600"> *</span>}</span>
                <FilterSelect value={mapping[f.key] ?? ""} onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value })}>
                  <option value="">Not in the file</option>
                  {(imp.headers ?? []).filter(Boolean).map((h) => <option key={h} value={h}>{h}</option>)}
                </FilterSelect>
              </label>
            ))}
          </div>
          {(imp.samples?.head?.length ?? 0) > 0 && (
            <div className="rounded-xl border border-slate-200">
              <p className="border-b border-slate-100 px-4 py-2 text-xs font-medium text-slate-500">First rows of the file</p>
              <DataTable<string[]>
                rows={imp.samples?.head ?? []}
                keyFor={(r) => r.join("|")}
                columns={(imp.headers ?? []).slice(0, 8).map((h, i) => ({ header: h || `Column ${i + 1}`, render: (r: string[]) => <span className="text-xs">{r[i] ?? ""}</span> }))}
              />
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <Input label="One importer for the whole file (optional)" value={importer} onChange={(e) => setImporter(e.target.value)}
              placeholder="Empty = company-wide (or the Importer column)" />
            <label className="flex flex-col gap-1.5">
              <span className="text-sm font-medium text-slate-700">A product that already has another CTH</span>
              <FilterSelect value={onConflict} onChange={(e) => setOnConflict(e.target.value as "keep" | "replace")}>
                <option value="keep">Keep the Product Master's CTH - list it as a conflict</option>
                <option value="replace">Take the file's CTH</option>
              </FilterSelect>
            </label>
          </div>
          {error && <Alert>{error}</Alert>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose} disabled={busy}>Close</Button>
            <Button onClick={() => void run(() => api.previewImport(imp.id, { mapping, importer, on_conflict: onConflict }))} isLoading={busy}>
              <CheckCircle2 className="h-4 w-4" />Count what it would do</Button>
          </div>
        </> : working ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center">
            <Loader2 className="h-8 w-8 animate-spin text-brand-600" />
            <p className="font-medium text-ink">{imp.status === "reading" ? "Reading the file and counting…" : "Loading into the Product Master…"}</p>
            <p className="text-sm text-slate-500">A big dump takes about a minute. You can close this - it keeps going.</p>
          </div>
        ) : <>
          {imp.status === "failed" && <Alert>{imp.error || "It failed."}</Alert>}
          {imp.status === "done" && <p className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800"><CheckCircle2 className="h-4 w-4" />Loaded into the Product Master{imp.applied_by_name ? ` by ${imp.applied_by_name}` : ""}.</p>}
          {imp.status === "ready" && <p className="text-sm text-slate-600">Counted against the Product Master as it is now. Nothing is loaded until you press Load.</p>}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <span className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700"><b className="block text-lg text-ink">{n(imp.counts.rows)}</b>rows read</span>
            {OUTCOMES.filter((o) => o.key !== "switch_off" || imp.kind === "dump").map((o) => (
              <span key={o.key} className={`rounded-lg px-3 py-2 text-sm ${o.cls}`}><b className="block text-lg">{n(imp.counts[o.key])}</b>{o.label}</span>
            ))}
          </div>
          {imp.kind === "upload" && imp.options?.importer && <p className="flex items-center gap-2 text-sm text-slate-600"><Building2 className="h-4 w-4" />Every row for importer <b>{imp.options.importer}</b></p>}
          {(imp.counts.conflict ?? 0) > 0 && (
            <p className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />Conflicts keep the Product Master's CTH. Check them with the customer; fix in the dump or upload with "Take the file's CTH".</p>
          )}
          <Tabs value={tab} onChange={(k) => setTab(k as ImportOutcome)}
            items={OUTCOMES.filter((o) => o.key !== "same" && (imp.samples?.[o.key]?.length ?? 0) > 0).map((o) => ({ key: o.key, label: o.label, count: imp.counts[o.key] }))} />
          {samples.length > 0 && (
            <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200">
              <DataTable<ImportSample>
                rows={samples}
                keyFor={(s) => `${s.row ?? ""}|${s.part_code}|${s.description}`}
                columns={[
                  { header: "Row", render: (s) => <span className="text-xs text-slate-500">{s.row ?? "—"}</span> },
                  { header: "Part code", render: (s) => <span className="font-mono text-xs">{s.part_code || "—"}</span> },
                  { header: "Description", render: (s) => <span className="block w-64 whitespace-normal text-xs">{s.description || "—"}</span> },
                  { header: "CTH", render: (s) => <span className="font-mono text-xs">{s.current && s.current !== s.cth ? <>{s.current} → </> : null}{s.cth}</span> },
                  { header: "Why", render: (s) => <span className="block w-48 whitespace-normal text-xs text-slate-600">{s.reason || (s.changed ? `changed: ${s.changed.join(", ").replace(/_/g, " ")}` : "")}</span> },
                ]}
              />
            </div>
          )}
          {samples.length > 0 && <p className="text-xs text-slate-500">The first 25 of each kind are shown.</p>}
          {error && <Alert>{error}</Alert>}
          <div className="flex justify-end gap-2">
            {imp.kind === "upload" && imp.status === "ready" && <Button variant="secondary" onClick={() => setRemap(true)} disabled={busy}>Change mapping</Button>}
            <Button variant="secondary" onClick={onClose} disabled={busy}>Close</Button>
            {imp.status === "ready" && (
              <Button onClick={() => void run(() => api.applyImport(imp.id))} isLoading={busy}
                disabled={!((imp.counts.add ?? 0) + (imp.counts.update ?? 0) + (imp.counts.switch_off ?? 0))}>
                <Database className="h-4 w-4" />Load into Product Master</Button>
            )}
          </div>
        </>}
      </div>
    </Modal>
  );
}
