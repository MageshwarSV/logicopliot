// Settings > Combined Descriptions (14 Dec 2026): every Combined Description format the company has
// saved, in one list - which ERP importer / exporter, which branch, which Shipment Type, the format,
// a sample of it, and who saved it last. Add and Edit open the same Combined Description
// Configuration screen the job screen uses (so there is one editor); Delete is for the Tenant Admin
// and Manager only. Each person sees only the templates they work on (the server decides).
import { useEffect, useMemo, useState } from "react";
import { Box, Building2, CalendarDays, Layers, MoreHorizontal, Pencil, Plane, Plus, Search, Ship, Trash2, Type } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
import { Pagination } from "../../components/ui/Pagination";
import { SearchSelect } from "../../components/ui/SearchSelect";
import * as api from "../../api/combinedDescriptions";
import type { CombinedFormat, CombinedTemplate } from "../../api/combinedDescriptions";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";
import { CombinedDescriptionConfigModal } from "../jobs/CombinedDescriptionConfigModal";

/** A field's label_name as people read it: "product_description" -> "Product description". */
const nice = (label: string) => {
  const t = label.replace(/_/g, " ").trim();
  return t ? t[0].toUpperCase() + t.slice(1) : label;
};
const typeOf = (f: CombinedFormat) => f.shipment_type || f.template;
const TypeIcon = ({ t, className }: { t: string; className?: string }) =>
  (/air/i.test(t) ? <Plane className={className} /> : <Ship className={className} />);
const PAGE_SIZES = [10, 25, 50];

/** The format, one piece under the other: a field (box) or fixed text (T), and the text put
 *  between two pieces (a space is not shown). */
function FormatStack({ f }: { f: CombinedFormat }) {
  return (
    <span className="flex w-56 flex-col items-start gap-1">
      {f.pieces.map((p, i) => (
        <span key={i} className="flex items-center gap-1.5">
          {i > 0 && f.separators[i] && f.separators[i] !== " " && (
            <span className="rounded-md border border-slate-200 bg-white px-1.5 font-mono text-xs text-slate-600" title="Put between the two pieces">{f.separators[i].trim() || "␣"}</span>
          )}
          {typeof p === "string"
            ? <span className="flex items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-ink"><Box className="h-3.5 w-3.5 text-brand-600" />{nice(p)}</span>
            : <span className="flex items-center gap-1.5 rounded-lg bg-violet-50 px-2.5 py-1 font-mono text-xs text-violet-800"><Type className="h-3.5 w-3.5" />"{p.fixed}"</span>}
        </span>
      ))}
    </span>
  );
}

export function CombinedDescriptionsPage() {
  const [formats, setFormats] = useState<CombinedFormat[] | null>(null);
  const [templates, setTemplates] = useState<CombinedTemplate[]>([]);
  const [canDelete, setCanDelete] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [type, setType] = useState("");
  const [party, setParty] = useState("");
  const [branch, setBranch] = useState("");      // "" = any, "-" = the All branches formats
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [per, setPer] = useState(10);
  const [menu, setMenu] = useState<string | null>(null);
  // The editor: Add (pick a Shipment Type first) or Edit (opens on that party and branch).
  const [picking, setPicking] = useState(false);
  const [editing, setEditing] = useState<{ groupId: string; party?: string; branch?: string } | null>(null);
  const [deleting, setDeleting] = useState<CombinedFormat | null>(null);

  const load = () => api.listFormats()
    .then((d) => { setFormats(d.formats); setTemplates(d.templates); setCanDelete(d.can_delete); })
    .catch((e) => setError(apiError(e, "Could not load the Combined Descriptions.")));
  useEffect(() => { void load(); }, []);

  // Shipment Types = the templates this person works on (the server sends only those).
  const types = useMemo(() => [...new Set(templates.map((t) => t.shipment_type || t.name))].sort(), [templates]);
  const all = formats ?? [];
  const ofType = all.filter((f) => !type || typeOf(f) === type);
  const parties = useMemo(() => {
    const n = new Map<string, number>();
    ofType.forEach((f) => n.set(f.party, (n.get(f.party) ?? 0) + 1));
    return [...n].sort((a, b) => a[0].localeCompare(b[0]))
      .map(([v, c]) => ({ value: v, label: v, hint: `${c} format${c === 1 ? "" : "s"}` }));
  }, [ofType]);
  const branches = [...new Set(ofType.filter((f) => !party || f.party === party).map((f) => f.branch).filter(Boolean))].sort();
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const rows = ofType.filter((f) => (!party || f.party === party)
    && (!branch || (branch === "-" ? !f.branch : f.branch === branch))
    && words.every((w) => `${f.party} ${f.sample} ${f.pieces.map((p) => (typeof p === "string" ? nice(p) : p.fixed)).join(" ")}`.toLowerCase().includes(w)));
  useEffect(() => { setPage(1); }, [type, party, branch, q, per]);
  const shown = rows.slice((page - 1) * per, page * per);
  const companies = (list: CombinedFormat[]) => new Set(list.map((f) => f.party)).size;
  const reset = () => { setType(""); setParty(""); setBranch(""); setQ(""); };
  const pickType = (t: string) => { setType(t); setParty(""); setBranch(""); };

  const add = () => {
    if (templates.length === 1) setEditing({ groupId: templates[0].id });
    else setPicking(true);
  };
  const edit = (f: CombinedFormat) => setEditing({ groupId: f.template_id, party: f.party, branch: f.branch });

  return (
    <AppShell title="Combined Descriptions" icon={<Layers className="h-5 w-5" />}
      subtitle="How each ERP importer / exporter's product description is put together. Used on every new job of that company."
      actions={templates.length > 0 ? <Button onClick={add}><Plus className="h-4 w-4" />Add Format</Button> : undefined}>
      <div className="grid gap-4">
        {error && <Alert>{error}</Alert>}
        {note && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{note}</p>}

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard tinted tone="brand" label="Total Formats" value={all.length.toLocaleString()} icon={<Layers className="h-5 w-5" />}
            onClick={() => pickType("")} active={!type} />
          {types.slice(0, 2).map((t) => {
            const list = all.filter((f) => typeOf(f) === t);
            const n = companies(list);
            return (
              <StatCard key={t} tinted tone={/air/i.test(t) ? "cyan" : "emerald"} label={t} value={list.length.toLocaleString()}
                icon={<TypeIcon t={t} className="h-5 w-5" />} valueCaption={`${n} ${n === 1 ? "company" : "companies"}`}
                onClick={() => pickType(type === t ? "" : t)} active={type === t} />
            );
          })}
          <StatCard tinted tone="amber" label="Companies" value={companies(all).toLocaleString()} icon={<Building2 className="h-5 w-5" />} />
        </div>

        <FilterBar onReset={type || party || branch || q ? reset : undefined}>
          <FilterField label="Shipment Type">
            <FilterSelect value={type} onChange={(e) => pickType(e.target.value)}>
              <option value="">All Shipment Types</option>
              {types.map((t) => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>
          </FilterField>
          <div className="w-72">
            <SearchSelect label="Importer / Exporter" value={party} options={[{ value: "", label: "All importers / exporters" }, ...parties]}
              onChange={(v) => { setParty(v); setBranch(""); }} placeholder="Type to search" emptyText="No importer / exporter found" />
          </div>
          <FilterField label="Branch">
            <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All Branches</option>
              <option value="-">All branches (one format)</option>
              {branches.map((b) => <option key={b} value={b}>{b}</option>)}
            </FilterSelect>
          </FilterField>
          <FilterField label="Search" width="w-72">
            <span className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Importer, format or sample…"
                className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
            </span>
          </FilterField>
        </FilterBar>

        {formats === null ? <p className="text-sm text-slate-400">Loading…</p> : (
          <Card>
            <DataTable<CombinedFormat>
              rows={shown}
              keyFor={(f) => f.id}
              headClassName="bg-slate-50"
              emptyMessage={all.length ? "No format matches the filters." : "No Combined Description saved yet. Add the first one."}
              onRowClick={edit}
              columns={[
                { header: "Importer / Exporter", render: (f) => (
                  <span className="flex w-64 items-start gap-3 whitespace-normal">
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Building2 className="h-5 w-5" /></span>
                    <span className="min-w-0">
                      <span className="block font-semibold text-ink">{f.party}</span>
                      <span className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs">
                        <span className="flex items-center gap-1 rounded-md bg-cyan-50 px-2 py-0.5 font-medium text-cyan-700"><TypeIcon t={typeOf(f)} className="h-3 w-3" />{typeOf(f)}</span>
                        <span className={`rounded-md px-2 py-0.5 font-medium ${f.branch ? "bg-accent-50 text-accent-700" : "bg-slate-100 text-slate-600"}`}>
                          {f.branch ? `Branch ${f.branch}` : "All Branches"}</span>
                      </span>
                    </span>
                  </span>) },
                { header: "Format", headerNode: <span>Format <span className="block text-xs font-normal text-slate-500">how the description is combined</span></span>,
                  render: (f) => <FormatStack f={f} /> },
                { header: "Sample Output", render: (f) => (f.sample
                  ? <span className="block w-56 whitespace-normal rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm font-medium text-ink shadow-sm" title="The format on this company's latest product line">{f.sample}</span>
                  : <span className="text-sm italic text-slate-400">No job yet</span>) },
                { header: "Last Changed", render: (f) => (f.updated_at ? <span className="flex items-start gap-2">
                    <CalendarDays className="mt-0.5 h-4 w-4 text-slate-400" />
                    <span><span className="block font-medium text-slate-800">{formatDateTime(f.updated_at)}</span>
                      {f.updated_by && <span className="block text-xs text-slate-500">by {f.updated_by}</span>}</span>
                  </span> : <span className="text-slate-400">—</span>) },
                { header: "Actions", className: "relative text-right", render: (f) => (
                  <span onClick={(e) => e.stopPropagation()}>
                    <Button size="sm" variant="ghost" aria-label="Edit" title="Edit" onClick={() => edit(f)}><Pencil className="h-4 w-4" /></Button>
                    {canDelete && <Button size="sm" variant="ghost" aria-label="More actions" title="More" onClick={() => setMenu(menu === f.id ? null : f.id)}><MoreHorizontal className="h-4 w-4" /></Button>}
                    {menu === f.id && <>
                      <button type="button" aria-label="Close menu" className="fixed inset-0 z-30 cursor-default" onClick={() => setMenu(null)} />
                      <span className="absolute right-5 z-40 mt-1 grid w-40 rounded-xl border border-slate-200 bg-white p-1 text-left shadow-lg">
                        <button type="button" className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-slate-700 hover:bg-slate-50" onClick={() => { setMenu(null); edit(f); }}><Pencil className="h-4 w-4" />Edit</button>
                        <button type="button" className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-rose-700 hover:bg-rose-50" onClick={() => { setMenu(null); setDeleting(f); }}><Trash2 className="h-4 w-4" />Delete</button>
                      </span>
                    </>}
                  </span>) },
              ]}
            />
            {rows.length > 0 && (
              <div className="border-t border-slate-100 px-5 py-3">
                <Pagination page={page} pageSize={per} total={rows.length} onPageChange={setPage} noun="formats"
                  extra={<label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
                    <FilterSelect value={per} onChange={(e) => setPer(Number(e.target.value))} className="py-1">
                      {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}</FilterSelect></label>} />
              </div>
            )}
          </Card>
        )}
        <p className="text-xs text-slate-500">
          A job uses the format saved for its importer / exporter and branch, else the one for All branches, else the template's own.
          {!canDelete && " Your Tenant Admin or Manager can delete a format."}
        </p>
      </div>

      <Modal open={picking} onClose={() => setPicking(false)} title="Add a format - which Shipment Type?">
        <div className="grid gap-2">
          {templates.map((t) => (
            <Button key={t.id} variant="secondary" className="justify-start" onClick={() => { setPicking(false); setEditing({ groupId: t.id }); }}>
              <TypeIcon t={t.shipment_type || t.name} className="h-4 w-4" />{t.shipment_type || t.name}<span className="text-xs text-slate-500">{t.name}</span>
            </Button>
          ))}
        </div>
      </Modal>

      {editing && (
        <CombinedDescriptionConfigModal open groupId={editing.groupId} defaultConsignee={editing.party} defaultBranch={editing.branch} searchOnly={!editing.party}
          onClose={() => { setEditing(null); void load(); }} />
      )}

      {deleting && <DeleteModal f={deleting} onClose={() => setDeleting(null)}
        onDone={() => { setDeleting(null); setNote(`Deleted the format for ${deleting.party}${deleting.branch ? `, ${deleting.branch}` : ""}.`); void load(); }} />}
    </AppShell>
  );
}

function DeleteModal({ f, onClose, onDone }: { f: CombinedFormat; onClose: () => void; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async () => {
    setBusy(true); setError("");
    try { await api.deleteFormat(f.id); onDone(); } catch (e) { setError(apiError(e, "Could not delete. Try again.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title="Delete this Combined Description?" maxWidth="max-w-lg">
      <div className="space-y-4">
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm">
          <p className="font-medium text-ink">{f.party}</p>
          <p className="mt-1 text-slate-600">{f.branch || "All branches"} · {f.shipment_type || f.template}</p>
          <div className="mt-2"><FormatStack f={f} /></div>
        </div>
        <p className="text-sm text-slate-600">
          {f.branch
            ? "New jobs of this branch will use the company's All branches format, else the template's own."
            : "New jobs of this company will use the template's own format (a branch with its own format keeps it)."}
          {" "}Jobs already open are not changed.
        </p>
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={run} isLoading={busy}>Delete</Button>
        </div>
      </div>
    </Modal>
  );
}
