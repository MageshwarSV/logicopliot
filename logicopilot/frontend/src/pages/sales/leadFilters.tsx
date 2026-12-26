/** The leads' filters (2026-12-26): one row - Search, Area, Stage, ERP, Owner - and everything else under More filters.
 *  Used by the Leads page and the map window; the filters live in the address, so one opens with the other's. */
import { type ReactNode, type SelectHTMLAttributes, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Search, SlidersHorizontal, X } from "lucide-react";
import * as S from "../../api/sales";
import { FIT_LABEL, SOURCE_LABEL, STAGE_LABEL, useSales } from "./crm";
import { INTEREST_LABEL } from "./leadParts";

export const FILTER_KEYS = ["q", "fit", "stage", "owner", "city", "source", "stream", "erp", "created_from", "created_to",
  "interest", "area", "contact", "sort", "due"] as const;
const MORE_KEYS = ["interest", "source", "contact", "stream", "city", "created_from", "created_to"] as const;
export type View = { key: string; label: string; params: Record<string, string>; count?: keyof S.ViewCounts };
const BUILT_IN: View[] = [
  { key: "best", label: "Best to call", params: { stage: "open", fit: "ready", sort: "best" }, count: "best" },
  { key: "due", label: "Due today", params: { due: "today", sort: "best" }, count: "due" },
  { key: "never", label: "Never called", params: { stage: "open", contact: "never", sort: "best" }, count: "never" },
  { key: "mine", label: "My leads", params: { owner: "me", sort: "best" }, count: "mine" },
  { key: "parrys", label: "Parrys visit", params: { stage: "open", area: "Parrys", sort: "best" }, count: "parrys" },
  { key: "all", label: "All", params: {}, count: "all" },
];
const VIEWS_KEY = (uid: string) => `sales_views_${uid}`;
type Data = Awaited<ReturnType<typeof S.listLeads>> | null;

/** The filters in the address, the search box, and the views (built in + the person's own, kept in this browser). */
export function useLeadFilters() {
  const [params, setParams] = useSearchParams();
  const { me } = useSales();
  const filters = useMemo(() => Object.fromEntries(FILTER_KEYS.map((k) => [k, params.get(k) ?? ""])) as Record<(typeof FILTER_KEYS)[number], string>, [params]);
  const [q, setQ] = useState(filters.q);
  useEffect(() => { setQ(filters.q); }, [filters.q]);
  const put = (b: Record<string, string>) => {
    const p = new URLSearchParams(params);
    Object.entries(b).forEach(([k, v]) => { if (v) p.set(k, v); else p.delete(k); });
    setParams(p, { replace: true });
  };
  useEffect(() => { const t = setTimeout(() => { if (q.trim() !== filters.q) put({ q: q.trim() }); }, 350); return () => clearTimeout(t); }); // eslint-disable-line react-hooks/exhaustive-deps
  const [mine, setMine] = useState<View[]>([]);
  useEffect(() => {
    if (!me) return;
    try { setMine(JSON.parse(localStorage.getItem(VIEWS_KEY(me.id)) || "[]")); } catch { setMine([]); }
  }, [me]);
  const views = [...BUILT_IN, ...mine];
  const current = views.find((v) => FILTER_KEYS.every((k) => (v.params[k] ?? "") === filters[k]));
  const keep = (next: View[]) => { setMine(next); if (me) localStorage.setItem(VIEWS_KEY(me.id), JSON.stringify(next)); };
  return {
    filters, q, setQ, put, views, current,
    goView: (v: View) => setParams(new URLSearchParams(v.params), { replace: true }),
    clear: () => setParams(new URLSearchParams(), { replace: true }),
    saveView: () => {
      const label = window.prompt("Name this view", "")?.trim();
      if (!label) return;
      const p = Object.fromEntries(Object.entries(filters).filter(([k, v]) => v && k !== "q"));
      keep([...mine.filter((v) => v.label !== label), { key: `mine-${Date.now()}`, label, params: p }]);
    },
    dropView: (v: View) => { if (window.confirm(`Remove the view "${v.label}"?`)) keep(mine.filter((x) => x.key !== v.key)); },
  };
}
export type LeadFilterState = ReturnType<typeof useLeadFilters>;

/** One select of the row: same height everywhere, tinted while it filters. */
export function Pick({ label, on, wide, className = "", children, ...rest }: { label: string; on?: boolean; wide?: boolean } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select aria-label={label} {...rest}
      className={`h-10 cursor-pointer truncate rounded-lg border px-2.5 text-sm font-medium outline-none focus:ring-2 focus:ring-brand-500/30 ${wide ? "w-full" : "w-[8.5rem]"} ${(on ?? !!rest.value) ? "border-brand-300 bg-brand-50 text-brand-800" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"} ${className}`}>
      {children}
    </select>
  );
}

export function LeadFilterBar({ f, data, viewPick }: { f: LeadFilterState; data: Data; viewPick?: boolean }) {
  const { me, team } = useSales();
  const { filters: v, put } = f;
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const areas = data?.areas ?? [], erps = data?.erps ?? [];
  const more = MORE_KEYS.filter((k) => v[k]).length;
  const main = [v.area, v.stage, v.fit || v.erp, v.owner].filter(Boolean).length;
  const any = FILTER_KEYS.some((k) => k !== "sort" && v[k]);

  const view = (wide?: boolean) => (
    <Pick label="View" wide={wide} on={!!f.current && f.current.key !== "all"} value={f.current?.key ?? ""} onChange={(e) => { const x = f.views.find((y) => y.key === e.target.value); if (x) f.goView(x); }}>
      {!f.current && <option value="">View: custom</option>}
      {f.views.map((x) => <option key={x.key} value={x.key}>{x.key === "all" ? "All leads" : x.label}{x.count && data ? ` (${data.views[x.count]})` : ""}</option>)}
    </Pick>);
  const area = (wide?: boolean) => (
    <Pick label="Area" wide={wide} value={v.area} onChange={(e) => put({ area: e.target.value })}>
      <option value="">Area: any</option>
      {areas.map((a) => <option key={a.name} value={a.name}>{a.name} ({a.count})</option>)}
      {v.area && !areas.some((a) => a.name === v.area) && <option value={v.area}>{v.area}</option>}
    </Pick>);
  const stage = (wide?: boolean) => (
    <Pick label="Stage" wide={wide} value={v.stage} onChange={(e) => put({ stage: e.target.value })}>
      <option value="">Stage: any</option>
      <option value="open">All open stages</option>
      {S.STAGES.map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}{data ? ` (${data.stages[s] ?? 0})` : ""}</option>)}
    </Pick>);
  // one box for both ERP questions: how ready it is, and which one
  const erpValue = v.erp && v.fit ? "both" : v.erp ? `erp:${v.erp}` : v.fit ? `fit:${v.fit}` : "";
  const erp = (wide?: boolean) => (
    <Pick label="ERP" wide={wide} value={erpValue}
      onChange={(e) => { const [k, ...r] = e.target.value.split(":"); put({ fit: k === "fit" ? r.join(":") : "", erp: k === "erp" ? r.join(":") : "" }); }}>
      <option value="">ERP: any</option>
      {erpValue === "both" && <option value="both">{v.erp}, {FIT_LABEL[v.fit as S.ErpFit]}</option>}
      <optgroup label="ERP fit">
        {(["ready", "coming", "other", "unknown"] as const).map((k) => <option key={k} value={`fit:${k}`}>{FIT_LABEL[k]}{data ? ` (${data.fits[k] ?? 0})` : ""}</option>)}
      </optgroup>
      <optgroup label="ERP">
        {erps.map((x) => <option key={x} value={`erp:${x}`}>{x}</option>)}
        {v.erp && v.erp !== "none" && !erps.includes(v.erp) && <option value={`erp:${v.erp}`}>{v.erp}</option>}
        <option value="erp:none">Not known</option>
      </optgroup>
    </Pick>);
  const owner = (wide?: boolean) => (
    <Pick label="Owner" wide={wide} value={v.owner} onChange={(e) => put({ owner: e.target.value })}>
      <option value="">Owner: any</option>
      <option value="me">Mine</option>
      <option value="none">Nobody yet</option>
      {me?.sees_all && team.filter((m) => m.id !== me.id).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
    </Pick>);

  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      <div className="relative min-w-0 flex-1">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <input value={f.q} onChange={(e) => f.setQ(e.target.value)} placeholder="Company, mobile, person, ERP…" aria-label="Search leads"
          className="h-10 w-full rounded-lg border border-slate-200 bg-white pl-9 pr-3 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
      </div>
      <div className="hidden items-center gap-2 lg:flex">{viewPick && view()}{area()}{stage()}{erp()}{owner()}</div>
      <div ref={box} className="relative shrink-0">
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}
          className={`inline-flex h-10 items-center gap-2 rounded-lg border px-3 text-sm font-medium ${more || open ? "border-brand-300 bg-brand-50 text-brand-800" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>
          <SlidersHorizontal className="h-4 w-4" /><span className="hidden lg:inline">More filters</span><span className="lg:hidden">Filters</span>
          {more > 0 && <Badge className="hidden lg:grid">{more}</Badge>}
          {more + main > 0 && <Badge className="grid lg:hidden">{more + main}</Badge>}
        </button>
        {open && (
          <div role="dialog" aria-label="More filters" className="absolute right-0 top-12 z-40 max-h-[70vh] w-[min(26rem,calc(100vw-2rem))] overflow-y-auto rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2 grid grid-cols-2 gap-3 border-b border-slate-100 pb-3 lg:hidden">
                {viewPick && <div className="col-span-2">{view(true)}</div>}{area(true)}{stage(true)}{erp(true)}{owner(true)}
              </div>
              <Field label="Interest"><Pick wide label="Interest" value={v.interest} onChange={(e) => put({ interest: e.target.value })}>
                <option value="">Any</option>{Object.entries(INTEREST_LABEL).map(([k, x]) => <option key={k} value={k}>{x}</option>)}</Pick></Field>
              <Field label="Last contact"><Pick wide label="Last contact" value={v.contact} onChange={(e) => put({ contact: e.target.value })}>
                <option value="">Any</option><option value="never">Never contacted</option><option value="7">Not in 7 days</option><option value="30">Not in 30 days</option></Pick></Field>
              <Field label="Source"><Pick wide label="Source" value={v.source} onChange={(e) => put({ source: e.target.value })}>
                <option value="">Any</option>{(data?.sources ?? []).map((s) => <option key={s.key} value={s.key}>{SOURCE_LABEL[s.key] ?? s.key} ({s.count})</option>)}</Pick></Field>
              <Field label="City"><Pick wide label="City" value={v.city} onChange={(e) => put({ city: e.target.value })}>
                <option value="">Any</option>{(data?.cities ?? []).map((c) => <option key={c} value={c}>{c}</option>)}</Pick></Field>
              <div className="col-span-2"><Field label="Shipment type"><Pick wide label="Shipment type" value={v.stream} onChange={(e) => put({ stream: e.target.value })}>
                <option value="">Any</option>{S.STREAMS.map((s) => <option key={s} value={s}>{s}</option>)}</Pick></Field></div>
              <Field label="Created from"><DateBox label="Created from" value={v.created_from} onChange={(x) => put({ created_from: x })} /></Field>
              <Field label="Created to"><DateBox label="Created to" value={v.created_to} min={v.created_from} onChange={(x) => put({ created_to: x })} /></Field>
            </div>
          </div>
        )}
      </div>
      {any && <button type="button" onClick={f.clear} className="inline-flex h-10 shrink-0 items-center gap-1 rounded-lg px-2 text-sm font-medium text-slate-600 hover:bg-slate-100" title="Clear the filters"><X className="h-4 w-4" /><span className="hidden sm:inline">Clear</span></button>}
    </div>
  );
}

const Badge = ({ className, children }: { className: string; children: ReactNode }) =>
  <span className={`${className} h-5 min-w-5 place-items-center rounded-full bg-brand-600 px-1 text-xs font-semibold text-white`}>{children}</span>;
const Field = ({ label, children }: { label: string; children: ReactNode }) =>
  <div className="min-w-0"><span className="mb-1 block text-xs font-medium text-slate-500">{label}</span>{children}</div>;
const DateBox = ({ label, value, min, onChange }: { label: string; value: string; min?: string; onChange: (v: string) => void }) => (
  <input type="date" aria-label={label} value={value} min={min || undefined} onChange={(e) => onChange(e.target.value)}
    className="h-10 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-sm outline-none focus:border-brand-500" />);
