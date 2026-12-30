/** Leads (2026-12-22, filters tidied 2026-12-26): saved-view tabs, one row of filters, the score / next step
 * table, the map in its own window, and a bulk bar for the ticked rows (owner, next step, stage, send to my phone, export). */
import { type MouseEvent, useEffect, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, Map as MapIcon, Plus, Smartphone, Upload, X } from "lucide-react";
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
import { LeadFilterBar, useLeadFilters } from "./leadFilters";
import { NextStepCell, NextStepModal, STEP_LABEL, ScoreBadge, dueText, lastContact } from "./leadParts";
import { RoleSelect } from "./RoleSelect";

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

const mapUrl = (p: URLSearchParams) => `/sales/map${p.size ? `?${p}` : ""}`;
/** The map gets a window of its own, with the filters that are on; a phone (or a blocked window) opens it in place. */
function openMap(e: MouseEvent, p: URLSearchParams) {
  if (e.metaKey || e.ctrlKey || window.innerWidth < 768) return;
  const w = window.open(mapUrl(p), "cargora-leads-map", `popup,left=0,top=0,width=${window.screen.availWidth},height=${window.screen.availHeight}`);
  if (w) { e.preventDefault(); w.focus(); }
}

export function LeadsPage() {
  const [params] = useSearchParams();
  const { me, team } = useSales();
  const nav = useNavigate();
  const f = useLeadFilters();
  const { filters } = f;
  const { data, error, reload } = useLoad(() => S.listLeads(filters), [JSON.stringify(filters)]);
  const [adding, setAdding] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [nextFor, setNextFor] = useState<string[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setPicked(new Set()); }, [JSON.stringify(filters)]); // eslint-disable-line react-hooks/exhaustive-deps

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

  if (params.get("view") === "map") {                       // the first map's address
    const p = new URLSearchParams(params); p.delete("view");
    return <Navigate to={mapUrl(p)} replace />;
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex max-w-full gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white p-1" role="group" aria-label="Views">
          {f.views.map((v) => {
            const on = f.current?.key === v.key;
            const n = v.count && data?.views ? data.views[v.count] : undefined;
            return (
              <span key={v.key} className={`inline-flex shrink-0 items-center rounded-lg text-sm font-semibold ${on ? "bg-ink text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                <button type="button" aria-pressed={on} className="px-3 py-1.5" onClick={() => f.goView(v)}>
                  {v.label}{n !== undefined && <span className={`ml-1.5 font-normal ${on ? "text-slate-300" : "text-slate-500"}`}>{n}</span>}
                </button>
                {!v.count && <button type="button" aria-label={`Remove ${v.label}`} className="pr-2" onClick={() => f.dropView(v)}><X className="h-3.5 w-3.5" /></button>}
              </span>
            );
          })}
        </div>
        <div className="flex items-center gap-2">
          <a href={mapUrl(params)} onClick={(e) => openMap(e, params)}><Button variant="secondary" tabIndex={-1}><MapIcon className="h-4 w-4" />Map</Button></a>
          <Link to="/sales/import"><Button variant="secondary" tabIndex={-1}><Upload className="h-4 w-4" />Import</Button></Link>
          <Button variant="accent" onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Add lead</Button>
        </div>
      </div>

      <ErrorText msg={error || err} />
      {msg && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{msg}</p>}
      <Card>
        <div className="flex items-center border-b border-slate-100 p-3"><LeadFilterBar f={f} data={data} /></div>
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
          <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-2 text-sm text-slate-500">
            <span>{data ? `${data.total} lead${data.total === 1 ? "" : "s"}${data.total > rows.length ? ` (first ${rows.length} shown)` : ""}` : "Loading…"}</span>
            <span className="flex items-center gap-2">
              {!f.current && <button type="button" className="font-medium text-brand-700 hover:underline" onClick={f.saveView}>Save as a view</button>}
              <select aria-label="Sort" value={filters.sort} onChange={(e) => f.put({ sort: e.target.value })} className="cursor-pointer rounded-lg bg-transparent px-2 py-1.5 font-medium text-slate-700 outline-none hover:bg-slate-50 focus:ring-2 focus:ring-brand-500/30">
                <option value="best">Sort: Best to call</option>
                <option value="">Sort: Recent</option>
                <option value="az">Sort: A-Z</option>
              </select>
            </span>
          </div>
        )}
        {data && (
          <ul className="space-y-2.5 bg-brand-50 p-3 md:hidden">
            {rows.length === 0 && <li className="py-6 text-center text-sm text-slate-500">No leads match these filters.</li>}
            {rows.map((l) => {
              const due = dueText(l.next_step_at);
              return (
                <li key={l.id} className={`border-l-4 bg-white shadow-sm ${STAGE_LINE[l.stage]}`}>
                  <Link to={`/sales/lead/${l.id}`} className="block px-3.5 pt-3">
                    <span className="flex items-start justify-between gap-2"><span className="font-semibold text-ink">{l.company}</span><span className="shrink-0"><StagePill stage={l.stage} /></span></span>
                    <span className="mt-0.5 block text-xs text-slate-500">{[l.contact_name, l.area || l.city, l.jobs_month ? `${l.jobs_month} jobs/mo` : "", l.erp].filter(Boolean).join(" · ")}</span>
                  </Link>
                  <div className="flex items-center justify-between gap-2 px-3.5 pb-1.5">
                    <span className={`text-sm ${due.late ? "font-semibold text-rose-600" : "text-slate-600"}`}>{l.next_step_at ? `${l.next_step_type ? `${STEP_LABEL[l.next_step_type]}: ` : ""}${due.text}` : "No next step"}</span>
                    <LeadActions lead={l} />
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {data && (
          <div className="hidden md:block">
          <DataTable rows={rows} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)} emptyMessage="No leads match these filters."
            columns={[
              { header: "S.No", headerNode: <span className="flex items-center gap-2"><input type="checkbox" aria-label="Select all" className="h-4 w-4 accent-brand-600" checked={allOn}
                  onChange={() => setPicked(allOn ? new Set() : new Set(rows.map((l) => l.id)))} />S.No</span>,
                render: (l, i) => <span className="flex items-center gap-2"><input type="checkbox" aria-label={`Select ${l.company}`} className="h-4 w-4 accent-brand-600" checked={picked.has(l.id)}
                  onClick={(e) => e.stopPropagation()} onChange={() => toggle(l.id)} /><span className="tabular-nums text-slate-500">{i + 1}</span></span> },
              { header: "Score", render: (l) => <span title={l.why.join(", ")}><ScoreBadge score={l.score} /></span> },
              { header: "Company", render: (l) => (
                <div className="w-[11rem] 2xl:w-[22rem]" title={l.company}>
                  <div className="truncate font-semibold text-ink">{l.company}</div>
                  <div className="mt-0.5 truncate text-xs text-slate-500">{[l.contact_name, l.area || l.city, l.jobs_month ? `${l.jobs_month} jobs/mo` : "",
                    l.business_type ? BUSINESS_LABEL[l.business_type] : ""].filter(Boolean).join(" · ") || l.phone}</div>
                </div>) },
              { header: "ERP", render: (l) => <ErpPill erp={l.erp} fit={l.erp_fit} /> },
              { header: "Stage", render: (l) => <div className="w-32 truncate" title={STAGE_LABEL[l.stage]}><StagePill stage={l.stage} /></div> },
              { header: "Next step", render: (l) => <NextStepCell lead={l} onSet={() => setNextFor([l.id])} /> },
              { header: "Owner", render: (l) => (
                <div className="w-28"><div className="truncate text-sm font-medium text-slate-700">{l.owner_name || "Nobody yet"}</div>
                  <div className="mt-0.5 truncate text-xs text-slate-500">{l.last_contact_at ? `Contact: ${lastContact(l.last_contact_at)}` : "No contact yet"}</div></div>) },
              { header: "", render: (l) => <LeadActions lead={l} /> },
            ]} />
          </div>
        )}
      </Card>
      {adding && <LeadFormModal onClose={() => setAdding(false)} onSaved={(id) => { setAdding(false); reload(); nav(`/sales/lead/${id}`); }} />}
      {nextFor && <NextStepModal ids={nextFor} onClose={() => setNextFor(null)}
        onDone={(text) => { setNextFor(null); setMsg(text); setPicked(new Set()); reload(); }} />}
    </div>
  );
}

/** The line beside a lead's card on a phone, in its stage's colour. */
const STAGE_LINE: Record<S.Stage, string> = {
  new: "border-l-slate-300", trying: "border-l-orange-500", discussion: "border-l-brand-600", demo_scheduled: "border-l-cyan-600", decision_pending: "border-l-rose-500",
  on_hold: "border-l-slate-400", implementation_pending: "border-l-accent-700", won: "border-l-emerald-600", lost: "border-l-rose-300",
};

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
          <RoleSelect value={f.contact_role} onChange={(contact_role) => setF({ ...f, contact_role })} />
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
