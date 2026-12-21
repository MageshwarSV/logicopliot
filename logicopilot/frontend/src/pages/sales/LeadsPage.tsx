/** Leads: search and filters, the table, + Add Lead (with the duplicate warning). */
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, Plus, Search, Upload } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import {
  BUSINESS_LABEL, ErpPicker, ErpPill, ErrorText, FIT_LABEL, LeadActions, SOURCE_LABEL, STAGE_LABEL, StagePill, StreamPicker, TextArea, apiError, istDateTime, isOverdue,
  num, useLoad, useSales,
} from "./crm";

const FILTER_KEYS = ["q", "fit", "stage", "owner", "city", "source", "stream", "erp", "created_from", "created_to"] as const;

export function LeadsPage() {
  const [params, setParams] = useSearchParams();
  const { me, team } = useSales();
  const nav = useNavigate();
  const filters = useMemo(() => Object.fromEntries(FILTER_KEYS.map((k) => [k, params.get(k) ?? ""])) as S.LeadFilters, [params]);
  const [q, setQ] = useState(filters.q ?? "");
  useEffect(() => { setQ(filters.q ?? ""); }, [filters.q]);
  const { data, error, reload } = useLoad(() => S.listLeads(filters), [JSON.stringify(filters)]);
  const [adding, setAdding] = useState(false);
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };
  useEffect(() => { const t = setTimeout(() => { if ((q.trim()) !== (filters.q ?? "")) set("q", q.trim()); }, 350); return () => clearTimeout(t); }); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[16rem] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search company, contact, mobile, email, ERP…"
                 className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-9 pr-3 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
        </div>
        <Link to="/sales/import"><Button variant="secondary"><span className="inline-flex items-center gap-2"><Upload className="h-4 w-4" />Import</span></Button></Link>
        <Button variant="accent" onClick={() => setAdding(true)}><span className="inline-flex items-center gap-2"><Plus className="h-4 w-4" />Add Lead</span></Button>
      </div>

      <FilterBar onReset={() => setParams(new URLSearchParams(), { replace: true })}>
        <FilterField label="Status" width="w-44">
          <FilterSelect value={filters.stage} onChange={(e) => set("stage", e.target.value)}>
            <option value="">All</option>
            <option value="open">All open</option>
            <option value="active">Active opportunities</option>
            {S.STAGES.map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}{data ? ` (${data.stages[s] ?? 0})` : ""}</option>)}
          </FilterSelect>
        </FilterField>
        {me?.sees_all ? (
          <FilterField label="Salesperson" width="w-44">
            <FilterSelect value={filters.owner} onChange={(e) => set("owner", e.target.value)}>
              <option value="">Everyone</option>
              <option value="none">Unassigned</option>
              {team.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </FilterSelect>
          </FilterField>
        ) : (
          <FilterField label="Salesperson" width="w-44">
            <FilterSelect value={filters.owner} onChange={(e) => set("owner", e.target.value)}>
              <option value="">Mine and unassigned</option>
              <option value="me">Mine</option>
              <option value="none">Unassigned</option>
            </FilterSelect>
          </FilterField>
        )}
        <FilterField label="City" width="w-40">
          <FilterSelect value={filters.city} onChange={(e) => set("city", e.target.value)}>
            <option value="">All</option>
            {(data?.cities ?? []).map((c) => <option key={c} value={c}>{c}</option>)}
          </FilterSelect>
        </FilterField>
        <FilterField label="Lead source" width="w-40">
          <FilterSelect value={filters.source} onChange={(e) => set("source", e.target.value)}>
            <option value="">All</option>
            {Object.entries(SOURCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </FilterSelect>
        </FilterField>
        <FilterField label="Shipment type" width="w-40">
          <FilterSelect value={filters.stream} onChange={(e) => set("stream", e.target.value)}>
            <option value="">All</option>
            {S.STREAMS.map((s) => <option key={s} value={s}>{s}</option>)}
          </FilterSelect>
        </FilterField>
        <FilterField label="ERP fit" width="w-40">
          <FilterSelect value={filters.fit} onChange={(e) => set("fit", e.target.value)}>
            <option value="">All</option>
            {(["ready", "coming", "other", "unknown"] as const).map((k) => (
              <option key={k} value={k}>{FIT_LABEL[k]}{data?.fits ? ` (${data.fits[k] ?? 0})` : ""}</option>))}
          </FilterSelect>
        </FilterField>
        <FilterField label="ERP" width="w-40">
          <FilterSelect value={filters.erp} onChange={(e) => set("erp", e.target.value)}>
            <option value="">All</option>
            <option value="none">Not known</option>
            {(data?.erps ?? []).map((x) => <option key={x} value={x}>{x}</option>)}
          </FilterSelect>
        </FilterField>
        <FilterField label="Created from" width="w-40">
          <input type="date" value={filters.created_from} onChange={(e) => set("created_from", e.target.value)}
                 className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500" />
        </FilterField>
        <FilterField label="to" width="w-40">
          <input type="date" value={filters.created_to} min={filters.created_from} onChange={(e) => set("created_to", e.target.value)}
                 className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500" />
        </FilterField>
      </FilterBar>

      <ErrorText msg={error} />
      <Card>
        <div className="border-b border-slate-100 px-5 py-3 text-sm text-slate-500">
          {data ? `${data.total} lead${data.total === 1 ? "" : "s"}${data.total > data.leads.length ? ` (first ${data.leads.length} shown)` : ""}` : "Loading…"}
        </div>
        {data && (
          <DataTable rows={data.leads} keyFor={(l) => l.id} onRowClick={(l) => nav(`/sales/lead/${l.id}`)} emptyMessage="No leads match these filters."
            columns={[
              { header: "Company", render: (l) => <div><div className="font-medium text-ink">{l.company}</div>
                {l.business_type && <div className="text-xs text-slate-500">{BUSINESS_LABEL[l.business_type]}</div>}</div> },
              { header: "Contact", render: (l) => l.contact_name || "-" },
              { header: "Mobile", render: (l) => l.phone || "-" },
              { header: "City", render: (l) => l.city || "-" },
              { header: "ERP", render: (l) => <ErpPill erp={l.erp} fit={l.erp_fit} /> },
              { header: "Jobs / month", render: (l) => l.jobs_month ?? "-" },
              { header: "Shipment types", render: (l) => l.streams.length ? (
                <div className="flex flex-wrap gap-1">{l.streams.map((s) => <span key={s} className="rounded-md bg-brand-50 px-1.5 py-0.5 text-xs font-medium text-brand-700">{s.replace("Import", "Imp").replace("Export", "Exp")}</span>)}</div>
              ) : "-" },
              { header: "Source", render: (l) => SOURCE_LABEL[l.source] ?? l.source },
              { header: "Assigned to", render: (l) => l.owner_name || <span className="text-slate-400">Unassigned</span> },
              { header: "Status", render: (l) => <StagePill stage={l.stage} /> },
              { header: "Next follow-up", render: (l) => l.next_followup
                ? <span className={isOverdue(l.next_followup.due_at) ? "font-semibold text-rose-600" : ""}>{istDateTime(l.next_followup.due_at)}</span>
                : S.OPEN_STAGES.includes(l.stage) && !l.no_followup_reason
                  ? <span className="inline-flex items-center gap-1 text-amber-700"><AlertTriangle className="h-3.5 w-3.5" />None</span>
                  : <span className="text-slate-400">-</span> },
              { header: "Actions", render: (l) => <LeadActions lead={l} /> },
            ]} />
        )}
      </Card>
      {adding && <LeadFormModal onClose={() => setAdding(false)} onSaved={(id) => { setAdding(false); reload(); nav(`/sales/lead/${id}`); }} />}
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
