/** Leads (2026-12-22 redesign): saved-view tabs, one row of filter chips (ERP fit first), the score / next step
 * table, and a bulk bar for the ticked rows (owner, next step, stage, send to my phone, export). */
import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, List, Map as MapIcon, Plus, Search, Smartphone, Upload, X } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import {
  BUSINESS_LABEL, ErpPicker, ErpPill, ErrorText, FIT_LABEL, LeadActions, SOURCE_LABEL, STAGE_LABEL, StagePill, StreamPicker, TextArea, apiError,
  num, useLoad, useSales,
} from "./crm";
import { Chip, INTEREST_LABEL, NextStepCell, NextStepModal, ScoreBadge, lastContact } from "./leadParts";

const LeadMap = lazy(() => import("./LeadMap"));       // the map library loads only when the map is opened

const FILTER_KEYS = ["q", "fit", "stage", "owner", "city", "source", "stream", "erp", "created_from", "created_to",
  "interest", "area", "contact", "sort", "due"] as const;
type View = { key: string; label: string; params: Record<string, string>; count?: keyof S.ViewCounts };
const BUILT_IN: View[] = [
  { key: "best", label: "Best to call", params: { stage: "open", fit: "ready", sort: "best" }, count: "best" },
  { key: "due", label: "Due today", params: { due: "today", sort: "best" }, count: "due" },
  { key: "never", label: "Never called", params: { stage: "open", contact: "never", sort: "best" }, count: "never" },
  { key: "mine", label: "My leads", params: { owner: "me", sort: "best" }, count: "mine" },
  { key: "parrys", label: "Parrys visit", params: { stage: "open", area: "Parrys", sort: "best" }, count: "parrys" },
  { key: "all", label: "All", params: {}, count: "all" },
];
const VIEWS_KEY = (uid: string) => `sales_views_${uid}`;
const sameParams = (a: Record<string, string>, b: URLSearchParams) =>
  FILTER_KEYS.every((k) => (a[k] ?? "") === (k === "q" ? (a.q ?? "") : (b.get(k) ?? "")));

function csv(rows: S.Lead[]): string {
  const cols: [string, (l: S.Lead) => string | number | null][] = [
    ["Company", (l) => l.company], ["Contact", (l) => l.contact_name], ["Mobile", (l) => l.phone], ["Area", (l) => l.area],
    ["City", (l) => l.city], ["ERP", (l) => l.erp], ["ERP fit", (l) => FIT_LABEL[l.erp_fit]], ["Stage", (l) => STAGE_LABEL[l.stage]],
    ["Score", (l) => l.score], ["Next step", (l) => l.next_step_at ?? ""], ["Last contact", (l) => l.last_contact_at ?? ""],
    ["Owner", (l) => l.owner_name], ["Jobs / month", (l) => l.jobs_month],
  ];
  const q = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  return [cols.map(([h]) => q(h)).join(","), ...rows.map((l) => cols.map(([, f]) => q(f(l))).join(","))].join("\n");
}

export function LeadsPage() {
  const [params, setParams] = useSearchParams();
  const { me, team } = useSales();
  const nav = useNavigate();
  const filters = useMemo(() => Object.fromEntries(FILTER_KEYS.map((k) => [k, params.get(k) ?? ""])) as S.LeadFilters, [params]);
  const [q, setQ] = useState(filters.q ?? "");
  useEffect(() => { setQ(filters.q ?? ""); }, [filters.q]);
  const { data, error, reload } = useLoad(() => S.listLeads(filters), [JSON.stringify(filters)]);
  const [adding, setAdding] = useState(false);
  const [more, setMore] = useState(!!(filters.stream || filters.created_from || filters.created_to || filters.city || filters.erp));
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [nextFor, setNextFor] = useState<string[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [mine, setMine] = useState<View[]>([]);
  useEffect(() => {
    if (!me) return;
    try { setMine(JSON.parse(localStorage.getItem(VIEWS_KEY(me.id)) || "[]")); } catch { setMine([]); }
  }, [me]);
  useEffect(() => { setPicked(new Set()); }, [JSON.stringify(filters)]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };
  const onMap = params.get("view") === "map";
  const goView = (v: View) => setParams(new URLSearchParams({ ...v.params, ...(onMap ? { view: "map" } : {}) }), { replace: true });
  useEffect(() => { const t = setTimeout(() => { if ((q.trim()) !== (filters.q ?? "")) set("q", q.trim()); }, 350); return () => clearTimeout(t); }); // eslint-disable-line react-hooks/exhaustive-deps
  const views = [...BUILT_IN, ...mine];
  const current = views.find((v) => sameParams(v.params, params));

  const saveView = () => {
    if (!me) return;
    const label = window.prompt("Name this view", "")?.trim();
    if (!label) return;
    const p: Record<string, string> = {};
    FILTER_KEYS.forEach((k) => { const v = params.get(k); if (v && k !== "q") p[k] = v; });
    const next = [...mine.filter((v) => v.label !== label), { key: `mine-${Date.now()}`, label, params: p }];
    setMine(next);
    localStorage.setItem(VIEWS_KEY(me.id), JSON.stringify(next));
  };
  const dropView = (v: View) => {
    if (!me || !window.confirm(`Remove the view "${v.label}"?`)) return;
    const next = mine.filter((x) => x.key !== v.key);
    setMine(next);
    localStorage.setItem(VIEWS_KEY(me.id), JSON.stringify(next));
  };

  const rows = data?.leads ?? [];
  const ids = [...picked];
  const allOn = rows.length > 0 && rows.every((l) => picked.has(l.id));
  const toggle = (id: string) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const bulk = async (b: Omit<S.BulkIn, "ids">, said: (r: Awaited<ReturnType<typeof S.bulkLeads>>) => string) => {
    setBusy(true); setErr(null); setMsg(null);
    try { const r = await S.bulkLeads({ ids, ...b }); setMsg(said(r)); setPicked(new Set()); reload(); }
    catch (e) { setErr(apiError(e, "Could not save.")); } finally { setBusy(false); }
  };
  const exportRows = () => {
    const blob = new Blob([csv(rows.filter((l) => picked.has(l.id)))], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `leads-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[16rem] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Company, mobile, person, ERP…"
                 className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-9 pr-3 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
        </div>
        <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1" role="group" aria-label="Show as">
          {([["", "List", List], ["map", "Map", MapIcon]] as const).map(([k, label, Icon]) => (
            <button key={k} type="button" aria-pressed={onMap === (k === "map")} onClick={() => { setPicked(new Set()); set("view", k); }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold ${onMap === (k === "map") ? "bg-ink text-white" : "text-slate-600 hover:bg-slate-50"}`}><Icon className="h-4 w-4" />{label}</button>))}
        </div>
        <Link to="/sales/import"><Button variant="secondary"><span className="inline-flex items-center gap-2"><Upload className="h-4 w-4" />Import</span></Button></Link>
        <Button variant="accent" onClick={() => setAdding(true)}><span className="inline-flex items-center gap-2"><Plus className="h-4 w-4" />Add lead</span></Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {views.map((v) => {
          const on = current?.key === v.key;
          const n = v.count && data?.views ? data.views[v.count] : undefined;
          return (
            <span key={v.key} className={`inline-flex items-center rounded-lg border text-sm font-semibold ${on ? "border-ink bg-ink text-white" : "border-slate-200 bg-white text-ink hover:bg-slate-50"}`}>
              <button type="button" className="px-3 py-1.5" onClick={() => goView(v)}>
                {v.label}{n !== undefined && <span className={`ml-1.5 font-normal ${on ? "text-slate-300" : "text-slate-500"}`}>{n}</span>}
              </button>
              {!v.count && <button type="button" aria-label={`Remove ${v.label}`} className="pr-2" onClick={() => dropView(v)}><X className="h-3.5 w-3.5" /></button>}
            </span>
          );
        })}
        <button type="button" className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-brand-700 hover:bg-slate-50" onClick={saveView}>+ Save view</button>
      </div>

      {/* on a phone the map comes first: the chips show only when a filter outside the tabs is on */}
      <div className={`flex-wrap items-center gap-2 ${onMap && current ? "hidden md:flex" : "flex"}`}>
        <Chip label="ERP fit" value={filters.fit} onChange={(e) => set("fit", e.target.value)}>
          <option value="">ERP fit: any</option>
          {(["ready", "coming", "other", "unknown"] as const).map((k) => (
            <option key={k} value={k}>ERP fit: {FIT_LABEL[k]}{data?.fits ? ` (${data.fits[k] ?? 0})` : ""}</option>))}
        </Chip>
        <Chip label="Stage" value={filters.stage} onChange={(e) => set("stage", e.target.value)}>
          <option value="">Stage: any</option>
          <option value="open">Stage: open</option>
          {S.STAGES.map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}{data ? ` (${data.stages[s] ?? 0})` : ""}</option>)}
        </Chip>
        <Chip label="Interest" value={filters.interest} onChange={(e) => set("interest", e.target.value)}>
          <option value="">Interest: any</option>
          {Object.entries(INTEREST_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Chip>
        <Chip label="Area" value={filters.area} onChange={(e) => set("area", e.target.value)}>
          <option value="">Area: any</option>
          {(data?.areas ?? []).map((a) => <option key={a.name} value={a.name}>{a.name} ({a.count})</option>)}
          {filters.area && !(data?.areas ?? []).some((a) => a.name === filters.area) && <option value={filters.area}>{filters.area}</option>}
        </Chip>
        <Chip label="Owner" value={filters.owner} onChange={(e) => set("owner", e.target.value)}>
          <option value="">Owner: anyone</option>
          <option value="me">Mine</option>
          <option value="none">Nobody yet</option>
          {me?.sees_all && team.filter((m) => m.id !== me.id).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </Chip>
        <Chip label="Source" value={filters.source} onChange={(e) => set("source", e.target.value)}>
          <option value="">Source: any</option>
          {(data?.sources ?? []).map((s) => <option key={s.key} value={s.key}>{SOURCE_LABEL[s.key] ?? s.key} ({s.count})</option>)}
        </Chip>
        <Chip label="Last contact" value={filters.contact} onChange={(e) => set("contact", e.target.value)}>
          <option value="">Last contact: any</option>
          <option value="never">Never contacted</option>
          <option value="7">Not in 7 days</option>
          <option value="30">Not in 30 days</option>
        </Chip>
        <button type="button" onClick={() => setMore((m) => !m)}
          className={`rounded-full border px-3 py-1.5 text-sm font-medium ${more ? "border-brand-300 bg-brand-50 text-brand-700" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>More</button>
        <div className="ml-auto flex items-center gap-2 text-sm text-slate-600">
          Sort
          <Chip label="Sort" value={filters.sort} active={false} onChange={(e) => set("sort", e.target.value)}>
            <option value="best">Best to call</option>
            <option value="">Recent</option>
            <option value="az">A-Z</option>
          </Chip>
        </div>
      </div>
      {more && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3">
          <Chip label="Shipment type" value={filters.stream} onChange={(e) => set("stream", e.target.value)}>
            <option value="">Shipment type: any</option>
            {S.STREAMS.map((s) => <option key={s} value={s}>{s}</option>)}
          </Chip>
          <Chip label="City" value={filters.city} onChange={(e) => set("city", e.target.value)}>
            <option value="">City: any</option>
            {(data?.cities ?? []).map((c) => <option key={c} value={c}>{c}</option>)}
          </Chip>
          <Chip label="ERP" value={filters.erp} onChange={(e) => set("erp", e.target.value)}>
            <option value="">ERP: any</option>
            <option value="none">Not known</option>
            {(data?.erps ?? []).map((x) => <option key={x} value={x}>{x}</option>)}
          </Chip>
          <label className="text-sm text-slate-600">Created from</label>
          <input type="date" value={filters.created_from} onChange={(e) => set("created_from", e.target.value)} aria-label="Created from"
                 className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-brand-500" />
          <label className="text-sm text-slate-600">to</label>
          <input type="date" value={filters.created_to} min={filters.created_from} onChange={(e) => set("created_to", e.target.value)} aria-label="Created to"
                 className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-brand-500" />
          <button type="button" className="ml-auto text-sm font-medium text-brand-700 hover:underline" onClick={() => goView(BUILT_IN[5])}>Clear all</button>
        </div>
      )}

      <ErrorText msg={error || err} />
      {msg && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{msg}</p>}
      {onMap && data && <Suspense fallback={<p className="text-sm text-slate-500">Loading the map…</p>}><LeadMap leads={rows} onChanged={reload} /></Suspense>}
      {!onMap && <Card className="overflow-hidden">
        {picked.size > 0 ? (
          <div className="flex flex-wrap items-center gap-2 bg-ink px-4 py-2.5 text-sm text-white">
            <span className="mr-auto font-semibold">{picked.size} selected</span>
            {me?.sees_all && (
              <select aria-label="Owner" disabled={busy} value="" onChange={(e) => e.target.value && void bulk({ owner_id: e.target.value }, (r) => `${r.assigned} lead(s) given to ${team.find((m) => m.id === e.target.value)?.name ?? "them"}.`)}
                className="rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 text-sm font-medium text-white">
                <option value="" className="text-ink">Owner…</option>
                {team.map((m) => <option key={m.id} value={m.id} className="text-ink">{m.name}</option>)}
              </select>
            )}
            <button type="button" disabled={busy} className="rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 font-medium hover:bg-white/20" onClick={() => setNextFor(ids)}>Set next step</button>
            <select aria-label="Change stage" disabled={busy} value="" onChange={(e) => e.target.value && void bulk({ stage: e.target.value }, (r) => `${r.moved} lead(s) moved to ${STAGE_LABEL[e.target.value as S.Stage]}.`)}
              className="rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 text-sm font-medium text-white">
              <option value="" className="text-ink">Change stage…</option>
              {S.OPEN_STAGES.filter((s) => s !== "implementation_pending").map((s) => <option key={s} value={s} className="text-ink">{STAGE_LABEL[s]}</option>)}
            </select>
            <button type="button" disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 font-medium hover:bg-white/20"
              onClick={() => void bulk({ to_phone: true }, (r) => `${r.to_phone} lead(s) on your phone's Today list.`)}><Smartphone className="h-4 w-4" />Send to my phone</button>
            <button type="button" className="rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 font-medium hover:bg-white/20" onClick={exportRows}>Export</button>
            <button type="button" aria-label="Clear the selection" className="rounded-lg p-1.5 hover:bg-white/20" onClick={() => setPicked(new Set())}><X className="h-4 w-4" /></button>
          </div>
        ) : (
          <div className="border-b border-slate-100 px-5 py-3 text-sm text-slate-500">
            {data ? `${data.total} lead${data.total === 1 ? "" : "s"}${data.total > rows.length ? ` (first ${rows.length} shown)` : ""}` : "Loading…"}
          </div>
        )}
        {data && (
          <DataTable rows={rows} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)} emptyMessage="No leads match these filters."
            columns={[
              { header: "", headerNode: <input type="checkbox" aria-label="Select all" className="h-4 w-4 accent-brand-600" checked={allOn}
                  onChange={() => setPicked(allOn ? new Set() : new Set(rows.map((l) => l.id)))} />,
                render: (l) => <input type="checkbox" aria-label={`Select ${l.company}`} className="h-4 w-4 accent-brand-600" checked={picked.has(l.id)}
                  onClick={(e) => e.stopPropagation()} onChange={() => toggle(l.id)} /> },
              { header: "Score", render: (l) => <span title={l.why.join(", ")}><ScoreBadge score={l.score} /></span> },
              { header: "Company", render: (l) => (
                <div className="min-w-[14rem]">
                  <div className="font-semibold text-ink">{l.company}</div>
                  <div className="text-xs text-slate-500">{[l.contact_name, l.area || l.city, l.jobs_month ? `${l.jobs_month} jobs/mo` : "",
                    l.business_type ? BUSINESS_LABEL[l.business_type] : ""].filter(Boolean).join(" · ") || l.phone}</div>
                </div>) },
              { header: "ERP", render: (l) => <ErpPill erp={l.erp} fit={l.erp_fit} /> },
              { header: "Stage", render: (l) => <StagePill stage={l.stage} /> },
              { header: "Next step", render: (l) => <NextStepCell lead={l} onSet={() => setNextFor([l.id])} /> },
              { header: "Last contact", render: (l) => <span className="text-sm text-slate-600">{lastContact(l.last_contact_at)}</span> },
              { header: "Owner", render: (l) => l.owner_name || <span className="text-slate-400">-</span> },
              { header: "", render: (l) => <LeadActions lead={l} /> },
            ]} />
        )}
      </Card>}
      {adding && <LeadFormModal onClose={() => setAdding(false)} onSaved={(id) => { setAdding(false); reload(); nav(`/sales/lead/${id}`); }} />}
      {nextFor && <NextStepModal ids={nextFor} onClose={() => setNextFor(null)}
        onDone={(text) => { setNextFor(null); setMsg(text); setPicked(new Set()); reload(); }} />}
    </div>
  );
}

type Dup = { message: string; lead?: { id?: string; company: string; owner_name: string } };

/** Add a lead (no `lead`) or edit one. Company and mobile are required; a likely duplicate warns first. */
export function LeadFormModal({ lead, onClose, onSaved }: { lead?: S.Lead; onClose: () => void; onSaved: (id: string) => void }) {
  const { me, team } = useSales();
  const [f, setF] = useState({
    company: lead?.company ?? "", website: lead?.website ?? "", city: lead?.city ?? "Chennai", business_type: lead?.business_type ?? "",
    contact_name: lead?.contact_name ?? "", contact_role: lead?.contact_role ?? "", phone: lead?.phone ?? "", email: lead?.email ?? "",
    jobs_month: lead?.jobs_month != null ? String(lead.jobs_month) : "", streams: lead?.streams ?? ([] as string[]), erp: lead?.erp ?? "",
    data_entry_staff: lead?.data_entry_staff != null ? String(lead.data_entry_staff) : "", pain_points: lead?.pain_points ?? "",
    source: lead?.source ?? "", owner_id: lead?.owner_id ?? me?.id ?? "", notes: lead?.notes ?? "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dup, setDup] = useState<Dup | null>(null);
  const up = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function save(force = false) {
    if (!f.company.trim()) return setError("Give the company name.");
    if (f.phone.replace(/\D/g, "").length < 10) return setError("Give a 10-digit mobile number.");
    if (!lead && !f.source) return setError("Pick the lead source.");
    setBusy(true); setError(null);
    const body = {
      company: f.company.trim(), phone: f.phone.trim(), website: f.website.trim(), city: f.city.trim(), business_type: f.business_type,
      contact_name: f.contact_name.trim(), contact_role: f.contact_role.trim(), email: f.email.trim(), jobs_month: num(f.jobs_month),
      streams: f.streams, erp: f.erp.trim(), data_entry_staff: num(f.data_entry_staff), pain_points: f.pain_points.trim(),
      source: f.source || undefined, notes: f.notes.trim(), force,
    };
    try {
      if (lead) {
        const ownerChange = me?.sees_all && f.owner_id && f.owner_id !== lead.owner_id ? { owner_id: f.owner_id } : {};
        const out = await S.patchLead(lead.id, { ...body, ...ownerChange });
        onSaved(out.id);
      } else {
        const out = await S.addLead({ ...body, owner_id: me?.sees_all ? f.owner_id || null : undefined });
        onSaved(out.id);
      }
    } catch (e) {
      const r = (e as { response?: { status?: number; data?: { detail?: Dup } } }).response;
      if (r?.status === 409 && r.data?.detail) setDup(r.data.detail);
      else setError(apiError(e, "Could not save."));
    } finally { setBusy(false); }
  }

  return (
    <Modal open onClose={onClose} title={lead ? `Edit ${lead.company}` : "Add lead"} maxWidth="max-w-3xl">
      <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <Group title="Company">
          <Input label="Company name *" value={f.company} onChange={up("company")} autoFocus={!lead} />
          <Input label="Company website" value={f.website} onChange={up("website")} placeholder="www.example.com" />
          <Input label="City" value={f.city} onChange={up("city")} />
          <Select label="Business type" value={f.business_type} onChange={up("business_type")}>
            <option value="">Choose</option>
            {S.BUSINESS_TYPES.map((b) => <option key={b} value={b}>{BUSINESS_LABEL[b]}</option>)}
          </Select>
        </Group>
        <Group title="Contact">
          <Input label="Contact person" value={f.contact_name} onChange={up("contact_name")} />
          <Input label="Designation" value={f.contact_role} onChange={up("contact_role")} placeholder="MD, Operations head…" />
          <Input label="Mobile number *" value={f.phone} onChange={up("phone")} inputMode="tel" placeholder="98400 12345" />
          <Input label="Email" type="email" value={f.email} onChange={up("email")} />
        </Group>
        <Group title="Business">
          <Input label="Monthly job volume" value={f.jobs_month} onChange={up("jobs_month")} inputMode="numeric" />
          <ErpPicker value={f.erp} onChange={(erp) => setF({ ...f, erp })} />
          <Input label="Documentation operators" value={f.data_entry_staff} onChange={up("data_entry_staff")} inputMode="numeric" />
          <div className="sm:col-span-2"><StreamPicker value={f.streams} onChange={(streams) => setF({ ...f, streams })} /></div>
          <div className="sm:col-span-2"><TextArea label="Current challenges / pain points" value={f.pain_points} onChange={up("pain_points")} /></div>
        </Group>
        <Group title="Lead">
          <Select label={lead ? "Lead source" : "Lead source *"} value={f.source} onChange={up("source")}>
            <option value="">Choose</option>
            {S.SOURCES.map((s) => <option key={s} value={s}>{SOURCE_LABEL[s]}</option>)}
            {lead && !(S.SOURCES as readonly string[]).includes(lead.source) && <option value={lead.source}>{SOURCE_LABEL[lead.source] ?? lead.source}</option>}
          </Select>
          {me?.sees_all ? (
            <Select label="Assigned salesperson *" value={f.owner_id} onChange={up("owner_id")}>
              {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
          ) : (
            <Input label="Assigned salesperson" value={lead?.owner_name || me?.name || ""} disabled />
          )}
          <div className="sm:col-span-2"><TextArea label="Lead notes" value={f.notes} onChange={up("notes")} /></div>
        </Group>
        {dup && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            <p className="flex items-center gap-2 font-semibold"><AlertTriangle className="h-4 w-4" />{dup.message}</p>
            <p className="mt-1">Same company name or mobile. Open that lead instead, or save this one anyway.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {dup.lead?.id && <Link to={`/sales/lead/${dup.lead.id}`} onClick={onClose}><Button type="button" variant="secondary" size="sm">Open {dup.lead.company}</Button></Link>}
              <Button type="button" size="sm" variant="danger" isLoading={busy} onClick={() => void save(true)}>Save anyway</Button>
            </div>
          </div>
        )}
        <ErrorText msg={error} />
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" isLoading={busy}>{lead ? "Save" : "Add lead"}</Button>
        </div>
      </form>
    </Modal>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <fieldset>
      <legend className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</legend>
      <div className="grid gap-4 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}
