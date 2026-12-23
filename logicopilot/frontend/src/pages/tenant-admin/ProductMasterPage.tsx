// Tenant Admin > Master Data > Product Master (Product Master phase 4, 13 Dec 2026).
// The company's products in one list - part code, description, CTH, General Description, End Use,
// company-wide or for one importer - and each product's duty values (IGST levy, BCD, SWS ...: the
// notification, serial no., flag, type, for which importer / Shipment Type / origin, from when to when).
// Checked against Cargora's Notifications list and the Indian Customs Tariff. Every change is kept in
// the product's history. "Replace notification" ends every value on X the day before a date and
// starts the same value on Y. Which list jobs take the CTH from is set per Shipment Type by Cargora
// (SaaS Admin > Product Master setup): On = this list first, the CTH Master only for parts not here;
// otherwise the CTH Master (docs/knowledge/modules/product-master.md).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, Boxes, Building2, CheckCircle2, CircleSlash, Download, FileSpreadsheet, History, Info, Pencil, Plus, Replace, Search,
  ShieldCheck, Upload, UserRound, Route,
} from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pagination } from "../../components/ui/Pagination";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import * as api from "../../api/productMaster";
import { ImportModal, MY_OPS } from "../../components/productMaster/ProductImportModal";
import type {
  DutyInput, MyOverview, ProductImport, NotificationUse, NotnCheck, ProductDuty, ProductInput, ProductRow, ProductShow, ReplaceResult,
} from "../../api/productMaster";
import { apiError } from "../../api/onboardingTemplate";
import { formatDate, formatDateTime } from "../../utils/dateTime";

const PAGE_SIZES = [25, 50, 100];
const SHOW_LABELS: Record<Exclude<ProductShow, "">, string> = {
  company: "Company-wide", importer: "For one importer", with_duties: "With duty values", no_duties: "Without duty values",
  not_in_tariff: "CTH not in the Customs Tariff", notification_problem: "Notification to check", inactive: "Switched off",
};
const CHECK: Record<NotnCheck, { text: string; cls: string }> = {
  ok: { text: "", cls: "bg-brand-50 text-brand-700" },
  not_listed: { text: "Not in Cargora's Notifications list", cls: "bg-amber-50 text-amber-800" },
  ended: { text: "This notification has ended", cls: "bg-rose-50 text-rose-700" },
  not_yet: { text: "This notification starts later", cls: "bg-amber-50 text-amber-800" },
  other_duty: { text: "Listed for another duty type", cls: "bg-amber-50 text-amber-800" },
};
const SOURCE: Record<string, string> = { dump: "CTH dump", upload: "Upload", manual: "Added by hand" };
const day = (v: string | null) => (v ? formatDate(v, { year: true }) : "");
const today = () => new Date().toISOString().slice(0, 10);
/** "050/2017-Customs" -> "50/2017", as the server spells it. */
const numKey = (s: string) => {
  const m = s.toUpperCase().replace(/\s/g, "").split("-")[0].match(/\d+/g);
  return m ? m.slice(0, 2).map((x) => String(parseInt(x, 10))).join("/") : "";
};

function DutyChip({ d, names, short = false }: { d: ProductDuty; names: Record<string, string>; short?: boolean }) {
  const c = CHECK[d.notification_check];
  return (
    <span title={c.text || undefined} className={`inline-flex max-w-full items-center gap-1 truncate rounded-md px-2 py-0.5 text-xs font-medium ${c.cls}`}>
      {d.notification_check !== "ok" && <AlertTriangle className="h-3 w-3 shrink-0" />}
      {short ? d.duty_type.replace(/_/g, " ") : names[d.duty_type] || d.duty_type} · {d.notification}{d.serial ? ` #${d.serial}` : ""}
    </span>
  );
}

const conditionText = (d: ProductDuty) => {
  const parts = [d.importer_key && `Importer ${d.importer_key}`, d.shipment_type, d.origin_country && `Origin ${d.origin_country}`].filter(Boolean);
  return parts.length ? parts.join(" · ") : "All jobs";
};

export function ProductMasterPage() {
  const [ov, setOv] = useState<MyOverview | null>(null);
  const [rows, setRows] = useState<ProductRow[] | null>(null);
  const [total, setTotal] = useState(0);
  const [show, setShow] = useState<ProductShow>("");
  const [duty, setDuty] = useState("");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [per, setPer] = useState(25);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [open, setOpen] = useState<{ id?: string } | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [excel, setExcel] = useState(false);
  const [importId, setImportId] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    try { setOv(await api.myOverview()); } catch (e) { setError(apiError(e, "Could not load the Product Master.")); }
  }, []);
  const loadRows = useCallback(async () => {
    try {
      const r = await api.listProducts({ q: q || undefined, show, duty_type: duty || undefined, page, page_size: per });
      setRows(r.rows); setTotal(r.total);
    } catch (e) { setError(apiError(e, "Could not load the products.")); }
  }, [q, show, duty, page, per]);
  useEffect(() => { void loadOverview(); }, [loadOverview]);
  useEffect(() => { void loadRows(); }, [loadRows]);
  useEffect(() => { const t = window.setTimeout(() => { setQ(search.trim()); setPage(1); }, 300); return () => window.clearTimeout(t); }, [search]);
  useEffect(() => { setPage(1); }, [show, duty, per]);

  const names = useMemo(() => Object.fromEntries((ov?.duty_types ?? []).map((d) => [d.code, d.name])), [ov]);
  const c = ov?.counts ?? {};
  const refresh = (text?: string) => { if (text) setDone(text); void loadOverview(); void loadRows(); };
  const pick = (s: ProductShow) => setShow(show === s ? "" : s);
  const onTypes = (ov?.shipment_types ?? []).filter((g) => g.mode === "on").map((g) => g.name);

  return (
    <AppShell title="Product Master" icon={<Boxes className="h-5 w-5" />}
      subtitle="Your products in one list: CTH, descriptions and the duty notifications that go with each product."
      actions={<>
        <Button variant="secondary" className="whitespace-nowrap" onClick={() => setExcel(true)}><FileSpreadsheet className="h-4 w-4" />Excel</Button>
        <Button variant="secondary" className="whitespace-nowrap" onClick={() => setReplacing(true)}><Replace className="h-4 w-4" />Replace notification</Button>
        <Button className="whitespace-nowrap" onClick={() => setOpen({})}><Plus className="h-4 w-4" />Add product</Button>
      </>}>
      <div className="grid gap-4">
        <p className="flex items-start gap-2 rounded-lg border border-cyan-200 bg-cyan-50 px-3.5 py-2.5 text-sm text-cyan-800">
          <Info className="mt-0.5 h-4 w-4 shrink-0" />
          {onTypes.length === 0
            ? <span>Being set up. Jobs still take the CTH from the CTH Master (your dump file) until Cargora switches your Shipment Types over.</span>
            : <span><b>{onTypes.join(", ")}</b>: jobs take the CTH from this Product Master first, and from the CTH Master only for a part that is not here. Other Shipment Types still use the CTH Master. A change in the CTH Master is copied here automatically.</span>}
        </p>
        {error && <Alert>{error}</Alert>}
        {done && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{done}</p>}

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard tinted tone="brand" label="Products" value={(c.active ?? 0).toLocaleString()} icon={<Boxes className="h-5 w-5" />}
            onClick={() => setShow("")} active={show === ""} />
          <StatCard tinted tone="cyan" label="For one importer" value={(c.importer ?? 0).toLocaleString()} icon={<UserRound className="h-5 w-5" />}
            onClick={() => pick("importer")} active={show === "importer"} />
          <StatCard tinted tone="emerald" label="With duty values" value={(c.with_duties ?? 0).toLocaleString()} icon={<ShieldCheck className="h-5 w-5" />}
            onClick={() => pick("with_duties")} active={show === "with_duties"} />
          <StatCard tinted tone="amber" label="Notification to check" value={(c.notification_problem ?? 0).toLocaleString()} icon={<AlertTriangle className="h-5 w-5" />}
            valueCaption={ov?.tariff_loaded ? `${(c.not_in_tariff ?? 0).toLocaleString()} CTH not in the tariff` : undefined}
            onClick={() => pick("notification_problem")} active={show === "notification_problem"} />
        </div>

        <FilterBar onReset={show || duty || search ? () => { setShow(""); setDuty(""); setSearch(""); } : undefined}>
          <FilterField label="Show" width="w-60">
            <FilterSelect value={show} onChange={(e) => setShow(e.target.value as ProductShow)}>
              <option value="">All products</option>
              {(Object.keys(SHOW_LABELS) as Exclude<ProductShow, "">[]).filter((k) => k !== "not_in_tariff" || ov?.tariff_loaded)
                .map((k) => <option key={k} value={k}>{SHOW_LABELS[k]}{c[k] != null ? ` (${c[k].toLocaleString()})` : ""}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Duty type" width="w-60">
            <FilterSelect value={duty} onChange={(e) => setDuty(e.target.value)}>
              <option value="">Any duty type</option>
              {(ov?.duty_types ?? []).map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Search" width="w-80">
            <span className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Part code, description, importer or CTH…"
                className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
            </span>
          </FilterField>
        </FilterBar>

        {rows === null ? <p className="text-sm text-slate-400">Loading…</p> : (
          <Card>
            <DataTable<ProductRow>
              rows={rows}
              keyFor={(p) => p.id}
              headClassName="bg-slate-50"
              emptyMessage={q || show || duty ? "No product matches." : "No products yet. Cargora copies your CTH dump in, or add one."}
              onRowClick={(p) => setOpen({ id: p.id })}
              columns={[
                { header: "CTH", render: (p) => (
                  <span className="block w-32 whitespace-normal">
                    <span className="block font-mono text-base font-semibold text-ink">{p.cth}</span>
                    {p.cth_in_tariff === false
                      ? <span className="mt-0.5 inline-block rounded-md bg-amber-50 px-1.5 py-0.5 text-xs text-amber-800">Not in the tariff</span>
                      : p.tariff_description && <span className="line-clamp-2 text-xs text-slate-500" title={p.tariff_description}>{p.tariff_description}</span>}
                  </span>) },
                { header: "Part code", render: (p) => (
                  <span className="block w-36 whitespace-normal">
                    {p.part_code
                      ? <span className="block break-all font-mono text-sm font-semibold text-ink">{p.part_code}</span>
                      : p.part_from_description
                        ? <span className="block" title="No part code in the dump - this is the start of the description. The product is found by its description.">
                            <span className="block break-all font-mono text-sm text-slate-500">{p.part_from_description}</span>
                            <span className="text-xs text-slate-400">from the description</span>
                          </span>
                        : <span className="block text-sm text-slate-400">—</span>}
                    {p.importer
                      ? <span className="mt-1 inline-flex items-center gap-1 rounded-md bg-cyan-50 px-2 py-0.5 text-xs font-medium text-cyan-700"><Building2 className="h-3 w-3" />{p.importer}</span>
                      : <span className="mt-1 inline-block rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">Company-wide</span>}
                  </span>) },
                { header: "Description", render: (p) => (
                  <span className="block w-56 whitespace-normal">
                    {p.description
                      ? <span className="line-clamp-2 text-sm text-slate-800" title={p.description}>{p.description}</span>
                      : <span className="text-sm italic text-slate-400">No description</span>}
                    <span className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                      {SOURCE[p.source] || p.source || "—"}
                      {p.verified && <span className="inline-flex items-center gap-1 text-emerald-700"><CheckCircle2 className="h-3 w-3" />Verified</span>}
                    </span>
                  </span>) },
                { header: "General Description", render: (p) => (
                  <span className="block w-32 whitespace-normal">
                    {p.general_description ? <span className="line-clamp-2 text-xs text-slate-700" title={p.general_description}>{p.general_description}</span> : <span className="text-xs text-slate-400">—</span>}
                  </span>) },
                { header: "End Use", render: (p) => (
                  <span className="block w-28 whitespace-normal">
                    {p.end_use ? <span className="line-clamp-2 text-xs text-slate-700" title={p.end_use}>{p.end_use}</span> : <span className="text-xs text-slate-400">—</span>}
                  </span>) },
                { header: "Duty values", render: (p) => {
                  const live = p.duties.filter((d) => d.in_force);
                  return live.length
                    ? <span className="flex w-40 flex-wrap gap-1">{live.slice(0, 3).map((d) => <DutyChip key={d.id} d={d} names={names} short />)}
                        {live.length > 3 && <span className="text-xs text-slate-500">+{live.length - 3} more</span>}</span>
                    : <span className="text-xs text-slate-400">None</span>;
                } },
              ]}
            />
            {total > 0 && (
              <div className="border-t border-slate-100 px-5 py-3">
                <Pagination page={page} pageSize={per} total={total} onPageChange={setPage} noun="products"
                  extra={<label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
                    <FilterSelect value={per} onChange={(e) => setPer(Number(e.target.value))} className="py-1">
                      {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}</FilterSelect></label>} />
              </div>
            )}
          </Card>
        )}
      </div>

      {open && ov && <ProductModal id={open.id} ov={ov} names={names} onClose={() => { setOpen(null); refresh(); }}
        onCreated={(id) => setOpen({ id })} />}
      {excel && <ExcelModal onClose={() => setExcel(false)} onOpen={(id) => { setExcel(false); setImportId(id); }} />}
      {importId && <ImportModal id={importId} ops={MY_OPS} onClose={() => { setImportId(null); refresh(); }} />}
      {replacing && ov && <ReplaceModal ov={ov} names={names} onClose={() => setReplacing(false)}
        onDone={(r, from, to) => { setReplacing(false); refresh(`${from} replaced by ${to} on ${r.count} duty values (${r.products} products).`); }} />}
    </AppShell>
  );
}

const EMPTY: ProductInput = { part_code: "", description: "", cth: "", general_description: "", end_use: "", importer: "", status: "active", verified: true };

function ProductModal({ id, ov, names, onClose, onCreated }: {
  id?: string; ov: MyOverview; names: Record<string, string>; onClose: () => void; onCreated: (id: string) => void;
}) {
  const [p, setP] = useState<ProductRow | null>(null);
  const [f, setF] = useState<ProductInput>(EMPTY);
  const [tab, setTab] = useState("details");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [dutyEdit, setDutyEdit] = useState<{ d?: ProductDuty } | null>(null);

  const take = (r: ProductRow) => {
    setP(r);
    setF({ part_code: r.part_code, description: r.description, cth: r.cth, general_description: r.general_description,
      end_use: r.end_use, importer: r.importer, status: r.status, verified: r.verified });
  };
  const reload = useCallback(async () => { if (id) take(await api.getProduct(id)); }, [id]);
  useEffect(() => { void reload().catch((e) => setError(apiError(e, "Could not load the product."))); }, [reload]);
  const set = (x: Partial<ProductInput>) => setF((v) => ({ ...v, ...x }));

  const save = async () => {
    setBusy(true); setError(""); setNote("");
    try {
      if (p) { await api.editProduct(p.id, f); await reload(); setNote("Saved."); }
      else { const r = await api.addProduct(f); onCreated(r.id); }
    } catch (e) { setError(apiError(e, "Could not save.")); }
    setBusy(false);
  };
  if (id && !p) return <Modal open onClose={onClose} title="Product">{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-400">Loading…</p>}</Modal>;

  const duties = p?.duties ?? [];
  return (
    <Modal open onClose={busy ? () => undefined : onClose} maxWidth="max-w-5xl"
      title={p ? `${p.part_code || p.description.slice(0, 40)}${p.importer ? ` - ${p.importer}` : ""}` : "Add a product"}>
      <div className="grid gap-4">
        {p && <Tabs value={tab} onChange={setTab} items={[
          { key: "details", label: "Details" },
          { key: "duties", label: "Duty values", count: duties.filter((d) => d.in_force).length },
          { key: "history", label: "History", icon: <History className="h-4 w-4" />, count: p.history?.length },
        ]} />}
        {error && <Alert>{error}</Alert>}
        {note && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-sm text-emerald-800">{note}</p>}

        {tab === "details" && <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Input label="Part code" value={f.part_code} onChange={(e) => set({ part_code: e.target.value })} />
            <Input label="CTH (8 digits)" value={f.cth} onChange={(e) => set({ cth: e.target.value })} />
            <Input label="Importer (empty = company-wide)" value={f.importer} onChange={(e) => set({ importer: e.target.value })} />
          </div>
          <Input label="Description" value={f.description} onChange={(e) => set({ description: e.target.value })} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="General Description" value={f.general_description} onChange={(e) => set({ general_description: e.target.value })} />
            <Input label="End Use" value={f.end_use} onChange={(e) => set({ end_use: e.target.value })} />
          </div>
          {p?.cth_in_tariff === false && <p className="flex items-center gap-2 text-sm text-amber-800"><AlertTriangle className="h-4 w-4" />{p.cth} is not in the Indian Customs Tariff.</p>}
          {p?.tariff_description && <p className="rounded-lg bg-slate-50 px-3.5 py-2.5 text-sm text-slate-700"><span className="font-mono font-semibold text-ink">{p.cth}</span> in the Customs Tariff: {p.tariff_description}</p>}
          {(p?.finding?.length ?? 0) > 0 && (
            <div className="rounded-xl border border-slate-200">
              <p className="flex items-center gap-2 border-b border-slate-100 px-4 py-2.5 text-sm font-semibold text-ink"><Route className="h-4 w-4 text-brand-600" />How a job line finds this product</p>
              <ul className="grid gap-2 p-4">
                {p?.finding?.map((x) => (
                  <li key={x.text} className="flex items-start gap-2 text-sm">
                    {x.tone === "ok" ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                      : x.tone === "warn" ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                        : <Info className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />}
                    <span className={x.tone === "warn" ? "text-amber-900" : "text-slate-700"}>{x.text}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex items-center justify-between rounded-lg border border-slate-200 px-3.5 py-2.5">
              <span className="text-sm text-slate-700">Verified<span className="block text-xs text-slate-500">Checked by your team - a verified product's values win over Fixed value skills.</span></span>
              <Toggle checked={f.verified} onChange={() => set({ verified: !f.verified })} label="Verified" />
            </div>
            {p && <div className="flex items-center justify-between rounded-lg border border-slate-200 px-3.5 py-2.5">
              <span className="text-sm text-slate-700">In use<span className="block text-xs text-slate-500">Switched off = kept, but never used.</span></span>
              <Toggle checked={f.status === "active"} onChange={() => set({ status: f.status === "active" ? "inactive" : "active" })} label="In use" />
            </div>}
          </div>
          {p && <p className="text-xs text-slate-500">From {SOURCE[p.source] || p.source}{p.source_ref ? ` (${p.source_ref})` : ""}. Last changed {formatDateTime(p.updated_at)}{p.updated_by_name ? ` by ${p.updated_by_name}` : ""}.
            {p.sources.includes("manual") && p.source === "dump" ? " Changed by hand: a dump re-sync will not overwrite it." : ""}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose} disabled={busy}>Close</Button>
            <Button onClick={save} isLoading={busy}><CheckCircle2 className="h-4 w-4" />{p ? "Save" : "Add product"}</Button>
          </div>
        </>}

        {tab === "duties" && p && <>
          {dutyEdit ? (
            <DutyForm d={dutyEdit.d} productId={p.id} ov={ov} onCancel={() => setDutyEdit(null)}
              onSaved={(r) => { take(r); setDutyEdit(null); setNote("Duty value saved."); }} />
          ) : <>
            <div className="rounded-xl border border-slate-200">
              <DataTable<ProductDuty>
                rows={duties}
                keyFor={(d) => d.id}
                emptyMessage="No duty values yet."
                onRowClick={(d) => setDutyEdit({ d })}
                columns={[
                  { header: "Duty", render: (d) => <span className="font-medium text-ink">{names[d.duty_type] || d.duty_type}</span> },
                  { header: "Notification", render: (d) => (
                    <span className="grid justify-items-start gap-1">
                      <span className="font-mono text-sm">{d.notification}{d.serial ? <span className="text-slate-500"> #{d.serial}</span> : null}</span>
                      {(d.flag || d.treatment_type) && <span className="text-xs text-slate-500">{[d.flag && `Flag ${d.flag}`, d.treatment_type && `Type ${d.treatment_type}`].filter(Boolean).join(" · ")}</span>}
                      {d.notification_check !== "ok" && <span className={`rounded-md px-1.5 py-0.5 text-xs ${CHECK[d.notification_check].cls}`}>{CHECK[d.notification_check].text}</span>}
                    </span>) },
                  { header: "Applies to", render: (d) => <span className="block w-40 whitespace-normal text-xs text-slate-600">{conditionText(d)}</span> },
                  { header: "Valid", render: (d) => <span className="text-xs text-slate-600">{d.valid_from ? `From ${day(d.valid_from)}` : "From the start"}<br />{d.valid_until ? `Until ${day(d.valid_until)}` : "No end date"}</span> },
                  { header: "Status", render: (d) => (d.status === "inactive"
                    ? <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600"><CircleSlash className="h-3 w-3" />Off</span>
                    : d.in_force ? <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">In force</span>
                      : <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">{d.valid_until && d.valid_until < today() ? "Ended" : "Starts later"}</span>) },
                  { header: "Actions", className: "text-right", render: (d) => (
                    <span onClick={(e) => e.stopPropagation()}><Button size="sm" variant="ghost" aria-label="Edit" title="Edit" onClick={() => setDutyEdit({ d })}><Pencil className="h-4 w-4" /></Button></span>) },
                ]}
              />
            </div>
            <div className="flex justify-between gap-2">
              <p className="text-xs text-slate-500">One value per duty for the same importer / Shipment Type / origin and dates. To change a notification on many products at once, use Replace notification.</p>
              <Button className="shrink-0 whitespace-nowrap" onClick={() => setDutyEdit({})}><Plus className="h-4 w-4" />Add duty value</Button>
            </div>
          </>}
        </>}

        {tab === "history" && p && (
          (p.history ?? []).length === 0 ? <p className="text-sm text-slate-500">No changes recorded.</p> : (
            <ol className="grid max-h-[28rem] gap-3 overflow-y-auto">
              {(p.history ?? []).map((h, i) => (
                <li key={i} className="rounded-xl border border-slate-200 px-4 py-3 text-sm">
                  <p className="font-medium text-ink">{h.entity === "treatment" ? "Duty value" : "Product"} {h.action === "created" ? "added" : "changed"}
                    <span className="font-normal text-slate-500"> by {h.by_name || "—"} · {formatDateTime(h.at)}</span></p>
                  {h.note && <p className="mt-1 text-slate-600">{h.note}</p>}
                  <ChangeLines before={h.before} after={h.after} names={names} />
                </li>
              ))}
            </ol>
          )
        )}
      </div>
    </Modal>
  );
}

const LABEL: Record<string, string> = {
  part_code: "Part code", description: "Description", cth: "CTH", general_description: "General Description", end_use: "End Use",
  importer: "Importer", status: "Status", verified: "Verified", duty_type: "Duty", notification: "Notification", serial: "Serial no.",
  flag: "Flag", treatment_type: "Type", importer_key: "Importer", origin_country: "Origin", group_id: "Shipment Type",
  valid_from: "Valid from", valid_until: "Valid until",
};
function ChangeLines({ before, after, names }: { before: Record<string, unknown> | null; after: Record<string, unknown> | null; names: Record<string, string> }) {
  const val = (k: string, v: unknown) => (v === null || v === undefined || v === "" ? "—" : k === "duty_type" ? names[String(v)] || String(v)
    : typeof v === "boolean" ? (v ? "Yes" : "No") : (k === "valid_from" || k === "valid_until") ? day(String(v)) : String(v));
  const keys = Object.keys(after ?? {}).filter((k) => k in LABEL && k !== "notification_key" && (!before || val(k, before[k]) !== val(k, after?.[k])))
    .filter((k) => before || (after?.[k] !== "" && after?.[k] !== null));
  if (!keys.length) return null;
  return (
    <ul className="mt-1.5 grid gap-0.5 text-xs text-slate-600">
      {keys.map((k) => <li key={k}><span className="font-medium text-slate-700">{LABEL[k]}:</span> {before ? <>{val(k, before[k])} → </> : null}{val(k, after?.[k])}</li>)}
    </ul>
  );
}

function DutyForm({ d, productId, ov, onCancel, onSaved }: {
  d?: ProductDuty; productId: string; ov: MyOverview; onCancel: () => void; onSaved: (r: ProductRow) => void;
}) {
  const [f, setF] = useState<DutyInput>({
    duty_type: d?.duty_type ?? ov.duty_types[0]?.code ?? "", notification: d?.notification ?? "", serial: d?.serial ?? "",
    flag: d?.flag ?? "", treatment_type: d?.treatment_type ?? "", importer: d?.importer_key ?? "", origin_country: d?.origin_country ?? "",
    group_id: d?.group_id ?? null, valid_from: d?.valid_from ?? null, valid_until: d?.valid_until ?? null,
    status: d?.status ?? "active", verified: d?.verified ?? true,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (x: Partial<DutyInput>) => setF((v) => ({ ...v, ...x }));
  const duty = ov.duty_types.find((x) => x.code === f.duty_type);
  const has = (part: string) => (duty?.parts ?? []).includes(part as never);
  const listed = ov.notifications.filter((n) => n.duty_types.includes(f.duty_type));
  const key = numKey(f.notification);
  const match = ov.notifications.filter((n) => numKey(n.number) === key);
  const warn = !key ? "" : !match.length ? CHECK.not_listed.text : !match.some((n) => n.duty_types.includes(f.duty_type)) ? CHECK.other_duty.text
    : !match.some((n) => n.duty_types.includes(f.duty_type) && n.status === "in_force") ? "This notification is not in force today" : "";
  const save = async () => {
    setBusy(true); setError("");
    try { onSaved(d ? await api.editDuty(d.id, f) : await api.addDuty(productId, f)); } catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  return (
    <div className="grid gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
      <p className="font-semibold text-ink">{d ? "Edit duty value" : "Add a duty value"}</p>
      <div className="grid gap-4 sm:grid-cols-3">
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-slate-700">Duty</span>
          <FilterSelect value={f.duty_type} onChange={(e) => set({ duty_type: e.target.value })} disabled={!!d}>
            {ov.duty_types.map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}
          </FilterSelect>
        </label>
        <div>
          <Input label="Notification" value={f.notification} onChange={(e) => set({ notification: e.target.value })} placeholder="50/2017" list="pm-notns" />
          <datalist id="pm-notns">{listed.map((n) => <option key={`${n.number}|${n.issued_by}`} value={n.number}>{n.issued_by}</option>)}</datalist>
        </div>
        {has("serial") && <Input label="Serial no." value={f.serial} onChange={(e) => set({ serial: e.target.value })} />}
        {has("flag") && <Input label="Flag" value={f.flag} onChange={(e) => set({ flag: e.target.value })} />}
        {has("type") && <Input label="Exemption type" value={f.treatment_type} onChange={(e) => set({ treatment_type: e.target.value })} />}
      </div>
      {warn && <p className="flex items-center gap-2 text-sm text-amber-800"><AlertTriangle className="h-4 w-4" />{warn}. It can be saved; it is shown as "to check".</p>}
      <div className="grid gap-4 sm:grid-cols-3">
        <Input label="Only for importer (optional)" value={f.importer} onChange={(e) => set({ importer: e.target.value })} placeholder="All importers" />
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-slate-700">Only for Shipment Type</span>
          <FilterSelect value={f.group_id ?? ""} onChange={(e) => set({ group_id: e.target.value || null })}>
            <option value="">All Shipment Types</option>
            {ov.shipment_types.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </FilterSelect>
        </label>
        <Input label="Only for origin country (optional)" value={f.origin_country} onChange={(e) => set({ origin_country: e.target.value })} placeholder="Any origin" />
        <Input label="Valid from" type="date" value={f.valid_from ?? ""} onChange={(e) => set({ valid_from: e.target.value || null })} />
        <Input label="Valid until (empty = no end)" type="date" value={f.valid_until ?? ""} onChange={(e) => set({ valid_until: e.target.value || null })} />
        {d && <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3.5 py-2.5">
          <span className="text-sm text-slate-700">In use</span>
          <Toggle checked={f.status === "active"} onChange={() => set({ status: f.status === "active" ? "inactive" : "active" })} label="In use" />
        </div>}
      </div>
      {error && <Alert>{error}</Alert>}
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button onClick={save} isLoading={busy}><CheckCircle2 className="h-4 w-4" />Save duty value</Button>
      </div>
    </div>
  );
}

function ReplaceModal({ ov, names, onClose, onDone }: {
  ov: MyOverview; names: Record<string, string>; onClose: () => void; onDone: (r: ReplaceResult, from: string, to: string) => void;
}) {
  const [used, setUsed] = useState<NotificationUse[] | null>(null);
  const [from, setFrom] = useState("");
  const [dutyType, setDutyType] = useState("");
  const [to, setTo] = useState("");
  const [serial, setSerial] = useState("");
  const [start, setStart] = useState(today());
  const [plan, setPlan] = useState<ReplaceResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { void api.notificationsUsed().then(setUsed).catch(() => setUsed([])); }, []);
  useEffect(() => { setPlan(null); }, [from, dutyType, to, serial, start]);
  const chosen = used?.find((u) => u.number === from);
  const body = { from_number: from, to_number: to, duty_type: dutyType, new_serial: serial, effective_from: start };
  const run = async (apply: boolean) => {
    setBusy(true); setError("");
    try { const r = await api.replaceNotification({ ...body, apply }); if (apply) onDone(r, from, to); else setPlan(r); }
    catch (e) { setError(apiError(e, "That did not work.")); }
    setBusy(false);
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title="Replace a notification" maxWidth="max-w-2xl">
      <div className="grid gap-4">
        <p className="text-sm text-slate-600">For a Budget or GST change: every duty value on the old notification ends the day before the date, and the same value on the new notification starts that day. Nothing is deleted.</p>
        {used === null ? <p className="text-sm text-slate-400">Loading…</p> : used.length === 0 ? <p className="text-sm text-slate-500">No duty values use a notification yet.</p> : <>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-1.5">
              <span className="text-sm font-medium text-slate-700">Old notification</span>
              <FilterSelect value={from} onChange={(e) => { setFrom(e.target.value); setDutyType(""); }}>
                <option value="">Pick one</option>
                {used.map((u) => <option key={u.number} value={u.number}>{u.number} - on {u.total} duty values</option>)}
              </FilterSelect>
            </label>
            <label className="flex flex-col gap-1.5">
              <span className="text-sm font-medium text-slate-700">For duty</span>
              <FilterSelect value={dutyType} onChange={(e) => setDutyType(e.target.value)} disabled={!chosen}>
                <option value="">Every duty it is used for</option>
                {Object.entries(chosen?.duty_types ?? {}).map(([k, n]) => <option key={k} value={k}>{names[k] || k} ({n})</option>)}
              </FilterSelect>
            </label>
            <div>
              <Input label="New notification" value={to} onChange={(e) => setTo(e.target.value)} placeholder="9/2025" list="pm-replace-notns" />
              <datalist id="pm-replace-notns">{ov.notifications.filter((n) => n.status !== "ended").map((n) => <option key={`${n.number}|${n.issued_by}`} value={n.number}>{n.issued_by}</option>)}</datalist>
            </div>
            <Input label="New serial no. (empty = keep each one's)" value={serial} onChange={(e) => setSerial(e.target.value)} />
            <Input label="Applies from" type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          </div>
          {plan && (
            <div className="grid gap-2 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
              <p className="font-medium text-ink">{plan.count} duty values on {plan.products} products will move to {to}.</p>
              {plan.skipped > 0 && <p className="text-xs text-slate-500">{plan.skipped} start on or after that date - change those by hand.</p>}
              {plan.to_check !== "ok" && <p className="flex items-center gap-2 text-amber-800"><AlertTriangle className="h-4 w-4" />{to}: {CHECK[plan.to_check].text}.</p>}
              {plan.sample.length > 0 && <ul className="grid gap-0.5 text-xs text-slate-600">{plan.sample.slice(0, 8).map((s, i) =>
                <li key={i}><span className="font-mono">{s.part_code || "—"}</span> {s.description} · {names[s.duty_type] || s.duty_type}{s.serial ? ` #${s.serial}` : ""}</li>)}</ul>}
            </div>
          )}
        </>}
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          {!plan ? <Button onClick={() => void run(false)} isLoading={busy} disabled={!from || !to || !start}>Count</Button>
            : <Button onClick={() => void run(true)} isLoading={busy} disabled={!plan.count}><Replace className="h-4 w-4" />Replace on {plan.count}</Button>}
        </div>
      </div>
    </Modal>
  );
}

const UPLOAD_STATUS: Record<ProductImport["status"], string> = {
  mapping: "Columns to check", reading: "Counting…", ready: "Counted - not loaded", applying: "Loading…", done: "Loaded", failed: "Failed",
};

/** Excel in and out: the empty template, the company's products in the same layout, and an upload that
 *  maps its columns, counts what it would do and loads only on "Load". */
function ExcelModal({ onClose, onOpen }: { onClose: () => void; onOpen: (id: string) => void }) {
  const [uploads, setUploads] = useState<ProductImport[] | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const file = useRef<HTMLInputElement | null>(null);
  useEffect(() => { void api.myUploads().then(setUploads).catch(() => setUploads([])); }, []);

  const go = async (key: string, fn: () => Promise<void>) => {
    setBusy(key); setError("");
    try { await fn(); } catch (e) { setError(apiError(e, "That did not work.")); }
    setBusy("");
  };
  const upload = (f: File | undefined) => {
    if (!f) return;
    void go("upload", async () => { const imp = await api.myUploadProducts(f); onOpen(imp.id); });
  };
  const steps = [
    { key: "template", icon: <Download className="h-5 w-5" />, title: "Download the template",
      text: "Empty sheet with every column - part code, CTH and all duty notifications - two examples and how to fill.",
      button: "Template", run: () => go("template", api.downloadTemplate) },
    { key: "mine", icon: <Download className="h-5 w-5" />, title: "Download my products",
      text: "Your products in the same layout. Change them and upload the file again to update.",
      button: "My products", run: () => go("mine", api.downloadMyProducts) },
    { key: "upload", icon: <Upload className="h-5 w-5" />, title: "Upload a file",
      text: "Cargora matches the columns, counts what is new, changed or in conflict. Nothing changes until you press Load.",
      button: "Choose file", run: () => file.current?.click() },
  ];
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title="Excel - template, download, upload" maxWidth="max-w-3xl">
      <div className="grid gap-4">
        <div className="grid gap-3 sm:grid-cols-3">
          {steps.map((st) => (
            <Card key={st.key} className="flex flex-col gap-3 p-4">
              <span className="flex items-center gap-2 font-semibold text-ink"><span className="text-brand-600">{st.icon}</span>{st.title}</span>
              <p className="flex-1 text-sm text-slate-600">{st.text}</p>
              <Button variant={st.key === "upload" ? "primary" : "secondary"} onClick={st.run} isLoading={busy === st.key} disabled={!!busy && busy !== st.key}>
                {st.button}</Button>
            </Card>
          ))}
        </div>
        <input ref={file} type="file" accept=".xlsx,.xlsm,.xls,.csv" className="hidden"
          onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
        {error && <Alert>{error}</Alert>}
        {(uploads?.length ?? 0) > 0 && (
          <div className="rounded-xl border border-slate-200">
            <p className="border-b border-slate-100 px-4 py-2 text-xs font-medium text-slate-500">Latest uploads</p>
            <DataTable<ProductImport>
              rows={uploads ?? []}
              keyFor={(i) => i.id}
              onRowClick={(i) => onOpen(i.id)}
              columns={[
                { header: "File", render: (i) => <span className="block w-56 truncate text-sm">{i.file_name}</span> },
                { header: "Status", render: (i) => <span className="text-xs">{UPLOAD_STATUS[i.status]}</span> },
                { header: "Rows", render: (i) => <span className="text-xs">{i.counts?.rows != null ? i.counts.rows.toLocaleString() : "—"}</span> },
                { header: "By", render: (i) => <span className="text-xs">{i.applied_by_name || i.by_name}</span> },
                { header: "When", render: (i) => <span className="text-xs">{formatDateTime(i.updated_at)}</span> },
              ]}
            />
          </div>
        )}
        <div className="flex justify-end"><Button variant="secondary" onClick={onClose} disabled={!!busy}>Close</Button></div>
      </div>
    </Modal>
  );
}
