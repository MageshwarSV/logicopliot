// The Product Master upload window (map the columns -> count what it would do -> Load), shared by the
// Super Admin (Product Master setup, any company) and the Tenant Admin (Master Data > Product Master,
// their own company) - ops says which API it talks to. Nothing is loaded until Load is pressed.
import { useEffect, useState } from "react";
import { AlertTriangle, Building2, CheckCircle2, Database, Loader2 } from "lucide-react";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { FilterSelect } from "../ui/FilterBar";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { Tabs } from "../ui/Tabs";
import { Toggle } from "../ui/Toggle";
import * as api from "../../api/productMaster";
import type { DutyOutcome, ImportField, ImportOutcome, ImportSample, ProductImport, PreviewBody } from "../../api/productMaster";
import { apiError } from "../../api/onboardingTemplate";

export type ImportOps = {
  get: (id: string) => Promise<ProductImport>;
  preview: (id: string, body: PreviewBody) => Promise<ProductImport>;
  apply: (id: string) => Promise<ProductImport>;
};
const SUPER_ADMIN_OPS: ImportOps = { get: api.getImport, preview: api.previewImport, apply: api.applyImport };
export const MY_OPS: ImportOps = { get: api.myGetImport, preview: api.myPreviewImport, apply: api.myApplyImport };

export const OUTCOMES: { key: ImportOutcome; label: string; cls: string }[] = [
  { key: "add", label: "New", cls: "bg-emerald-50 text-emerald-800" },
  { key: "update", label: "Changed", cls: "bg-cyan-50 text-cyan-800" },
  { key: "same", label: "Already the same", cls: "bg-slate-100 text-slate-700" },
  { key: "conflict", label: "Conflicts", cls: "bg-amber-50 text-amber-800" },
  { key: "switch_off", label: "Switched off", cls: "bg-rose-50 text-rose-800" },
  { key: "skip", label: "Skipped", cls: "bg-slate-100 text-slate-700" },
  { key: "repeat", label: "Repeated in file", cls: "bg-slate-100 text-slate-700" },
];
export const DUTY_OUTCOMES: { key: DutyOutcome; label: string; cls: string }[] = [
  { key: "duty_add", label: "New duty values", cls: "bg-emerald-50 text-emerald-800" },
  { key: "duty_update", label: "Duty values replaced", cls: "bg-cyan-50 text-cyan-800" },
  { key: "duty_same", label: "Duty values the same", cls: "bg-slate-100 text-slate-700" },
  { key: "duty_conflict", label: "Duty conflicts", cls: "bg-amber-50 text-amber-800" },
  { key: "duty_skip", label: "Duty values skipped", cls: "bg-slate-100 text-slate-700" },
  { key: "duty_to_check", label: "Notification to check", cls: "bg-violet-50 text-violet-800" },
];
type AnyOutcome = ImportOutcome | DutyOutcome;
const n = (v: number | undefined) => (v ?? 0).toLocaleString();

export function ImportModal({ id, onClose, ops = SUPER_ADMIN_OPS }: { id: string; onClose: () => void; ops?: ImportOps }) {
  const [imp, setImp] = useState<ProductImport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [importer, setImporter] = useState("");
  const [onConflict, setOnConflict] = useState<"keep" | "replace">("keep");
  const [dutyVerified, setDutyVerified] = useState(false);
  const [remap, setRemap] = useState(false);
  const [tab, setTab] = useState<AnyOutcome>("add");

  const take = (i: ProductImport) => {
    setImp(i);
    if (i.mapping) setMapping(i.mapping);
    setImporter(i.options?.importer ?? "");
    setOnConflict(i.options?.on_conflict ?? "keep");
    setDutyVerified(!!i.options?.duty_verified);
    const first = [...OUTCOMES, ...DUTY_OUTCOMES].find((o) => (i.samples?.[o.key]?.length ?? 0) > 0);
    if (first) setTab((cur) => ((i.samples?.[cur]?.length ?? 0) > 0 ? cur : first.key));
  };
  useEffect(() => { void ops.get(id).then(take).catch((e) => setError(apiError(e, "Could not load it."))); }, [id]);
  useEffect(() => {
    if (!imp || (imp.status !== "reading" && imp.status !== "applying")) return;
    const t = window.setTimeout(() => { void ops.get(id).then(take).catch(() => undefined); }, 2000);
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
  const dutyTab = tab.startsWith("duty_");
  const productFields = (imp.fields ?? []).filter((f) => f.group !== "duty");
  const dutyByType = new Map<string, ImportField[]>();
  (imp.fields ?? []).filter((f) => f.group === "duty").forEach((f) => {
    const k = f.label.split(" - ")[0];
    dutyByType.set(k, [...(dutyByType.get(k) ?? []), f]);
  });
  const columnSelect = (f: ImportField) => (
    <FilterSelect value={mapping[f.key] ?? ""} onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value })}>
      <option value="">Not in the file</option>
      {(imp.headers ?? []).filter(Boolean).map((h) => <option key={h} value={h}>{h}</option>)}
    </FilterSelect>
  );
  return (
    <Modal open onClose={busy ? () => undefined : onClose} maxWidth="max-w-4xl"
      title={`${imp.kind === "dump" ? "Dump copy" : "Upload"} - ${imp.file_name}`}>
      <div className="grid gap-4">
        {mappingStep ? <>
          <p className="text-sm text-slate-600">
            Which column holds what? {imp.options?.mapping_saved ? "This layout was mapped before - the same mapping is filled in." : "A guess is filled in - check it."}
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            {productFields.map((f) => (
              <label key={f.key} className="flex flex-col gap-1.5">
                <span className="text-sm font-medium text-slate-700">{f.label}{(f.key === "cth") && <span className="text-rose-600"> *</span>}</span>
                {columnSelect(f)}
              </label>
            ))}
          </div>
          {dutyByType.size > 0 && (
            <details className="rounded-xl border border-slate-200" open={Object.keys(mapping).some((k) => k.startsWith("duty."))}>
              <summary className="cursor-pointer px-4 py-2.5 text-sm font-medium text-slate-700">Duty values (optional) - the notification columns, if the file has them</summary>
              <div className="grid gap-3 border-t border-slate-100 p-4">
                {[...dutyByType.entries()].map(([name, fs]) => (
                  <div key={name} className="grid gap-2 sm:grid-cols-[12rem_1fr] sm:items-center">
                    <span className="text-sm font-semibold text-ink">{name}</span>
                    <div className="grid gap-2 sm:grid-cols-4">
                      {fs.map((f) => (
                        <label key={f.key} className="flex flex-col gap-1">
                          <span className="text-xs text-slate-500">{f.label.split(" - ")[1]}</span>
                          {columnSelect(f)}
                        </label>
                      ))}
                    </div>
                  </div>
                ))}
                <p className="text-xs text-slate-500">Each row's values go on that row's product for any importer, Shipment Type, origin and date. A product that already has another value keeps it and is listed, unless "Take the file's values" is chosen below.</p>
                <span className="flex items-center gap-3">
                  <Toggle checked={dutyVerified} onChange={() => setDutyVerified(!dutyVerified)} label="Mark these duty values verified" />
                  <span className="text-sm text-slate-700">Mark these duty values verified (the customer confirmed them)</span>
                </span>
              </div>
            </details>
          )}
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
              <span className="text-sm font-medium text-slate-700">A product that already has another CTH or duty value</span>
              <FilterSelect value={onConflict} onChange={(e) => setOnConflict(e.target.value as "keep" | "replace")}>
                <option value="keep">Keep the Product Master's CTH / duty value - list it as a conflict</option>
                <option value="replace">Take the file's CTH and duty values</option>
              </FilterSelect>
            </label>
          </div>
          {error && <Alert>{error}</Alert>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose} disabled={busy}>Close</Button>
            <Button onClick={() => void run(() => ops.preview(imp.id, { mapping, importer, on_conflict: onConflict, duty_verified: dutyVerified }))} isLoading={busy}>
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
          {imp.status === "ready" && (imp.counts.reorder ?? 0) > 0 && <p className="text-sm text-slate-600">{n(imp.counts.reorder)} products get this dump's row order (the lookup reads in dump order) - no product changes.</p>}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <span className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700"><b className="block text-lg text-ink">{n(imp.counts.rows)}</b>rows read</span>
            {OUTCOMES.filter((o) => o.key !== "switch_off" || imp.kind === "dump").map((o) => (
              <span key={o.key} className={`rounded-lg px-3 py-2 text-sm ${o.cls}`}><b className="block text-lg">{n(imp.counts[o.key])}</b>{o.label}</span>
            ))}
          </div>
          {imp.counts.duty_add != null && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {DUTY_OUTCOMES.map((o) => <span key={o.key} className={`rounded-lg px-3 py-2 text-sm ${o.cls}`}><b className="block text-lg">{n(imp.counts[o.key])}</b>{o.label}</span>)}
            </div>
          )}
          {imp.kind === "upload" && imp.options?.importer && <p className="flex items-center gap-2 text-sm text-slate-600"><Building2 className="h-4 w-4" />Every row for importer <b>{imp.options.importer}</b></p>}
          {((imp.counts.conflict ?? 0) + (imp.counts.duty_conflict ?? 0)) > 0 && (
            <p className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />Conflicts keep the Product Master's CTH or duty value. Check them with the customer; fix in the dump, or upload again with "Take the file's CTH and duty values".</p>
          )}
          <Tabs value={tab} onChange={(k) => setTab(k as AnyOutcome)}
            items={[...OUTCOMES, ...DUTY_OUTCOMES].filter((o) => o.key !== "same" && (imp.samples?.[o.key]?.length ?? 0) > 0).map((o) => ({ key: o.key, label: o.label, count: imp.counts[o.key] }))} />
          {samples.length > 0 && (
            <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200">
              <DataTable<ImportSample>
                rows={samples}
                keyFor={(s) => `${s.row ?? ""}|${s.part_code}|${s.description}|${s.duty ?? ""}`}
                columns={dutyTab ? [
                  { header: "Part code", render: (s) => <span className="font-mono text-xs">{s.part_code || "—"}</span> },
                  { header: "Description", render: (s) => <span className="block w-32 whitespace-normal text-xs">{s.description || "—"}</span> },
                  { header: "Duty", render: (s) => <span className="text-xs font-medium">{(s.duty ?? "").replace(/_/g, " ")}</span> },
                  { header: "In the file", render: (s) => <span className="block w-28 whitespace-normal font-mono text-xs">{s.new || "—"}</span> },
                  { header: "Now", render: (s) => <span className="block w-32 whitespace-normal font-mono text-xs">{s.current || "—"}</span> },
                  { header: "Why", render: (s) => <span className="block w-36 whitespace-normal text-xs text-slate-600">{s.reason ?? ""}</span> },
                ] : [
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
              <Button onClick={() => void run(() => ops.apply(imp.id))} isLoading={busy}
                disabled={!((imp.counts.add ?? 0) + (imp.counts.update ?? 0) + (imp.counts.switch_off ?? 0)
                  + (imp.counts.duty_add ?? 0) + (imp.counts.duty_update ?? 0) + (imp.counts.reorder ?? 0))}>
                <Database className="h-4 w-4" />Load into Product Master</Button>
            )}
          </div>
        </>}
      </div>
    </Modal>
  );
}
