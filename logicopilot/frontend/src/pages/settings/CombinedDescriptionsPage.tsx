// Settings > Combined Descriptions (14 Dec 2026): every Combined Description format the company has
// saved, in one list - which ERP importer / exporter, which branch, which Shipment Type, the format,
// and who saved it last. Add and Edit open the same Combined Description Configuration screen the
// job screen uses (so there is one editor); Delete is for the Tenant Admin and Manager only.
import { useEffect, useMemo, useState } from "react";
import { Layers, Pencil, Plus, Trash2 } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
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

/** The format as one line: each piece, with the text put before it. */
function FormatPreview({ f }: { f: CombinedFormat }) {
  return (
    <span className="flex flex-wrap items-center gap-1">
      {f.pieces.map((p, i) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && f.separators[i] && f.separators[i] !== " " && (
            <span className="font-mono text-xs text-slate-500">{f.separators[i].trim() || "·"}</span>
          )}
          {typeof p === "string"
            ? <span className="rounded-md bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-800">{nice(p)}</span>
            : <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">"{p.fixed}"</span>}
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
  const ofType = (formats ?? []).filter((f) => !type || (f.shipment_type || f.template) === type);
  const parties = useMemo(() => {
    const n = new Map<string, number>();
    ofType.forEach((f) => n.set(f.party, (n.get(f.party) ?? 0) + 1));
    return [...n].sort((a, b) => a[0].localeCompare(b[0]))
      .map(([v, c]) => ({ value: v, label: v, hint: `${c} format${c === 1 ? "" : "s"}` }));
  }, [ofType]);
  const branches = [...new Set(ofType.filter((f) => !party || f.party === party).map((f) => f.branch).filter(Boolean))].sort();
  const rows = ofType.filter((f) => (!party || f.party === party)
    && (!branch || (branch === "-" ? !f.branch : f.branch === branch)));

  const companies = (t: string) => {
    const n = new Set((formats ?? []).filter((f) => (f.shipment_type || f.template) === t).map((f) => f.party)).size;
    return `${n} ${n === 1 ? "company" : "companies"}`;
  };
  const add = () => {
    if (templates.length === 1) setEditing({ groupId: templates[0].id });
    else setPicking(true);
  };

  return (
    <AppShell title="Combined Descriptions" icon={<Layers className="h-5 w-5" />}
      subtitle="How each ERP importer / exporter's product description is put together. Used on every new job of that company."
      actions={templates.length > 0 ? <Button onClick={add}><Plus className="h-4 w-4" />Add</Button> : undefined}>
      <div className="grid gap-4">
        {error && <Alert>{error}</Alert>}
        {note && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">{note}</p>}

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard tinted tone="brand" label="All formats" value={(formats?.length ?? 0).toLocaleString()} icon={<Layers className="h-5 w-5" />}
            onClick={() => { setType(""); setParty(""); setBranch(""); }} active={!type} />
          {types.slice(0, 3).map((t) => (
            <StatCard key={t} tinted tone="accent" label={t} value={(formats ?? []).filter((f) => (f.shipment_type || f.template) === t).length}
              valueCaption={companies(t)}
              onClick={() => { setType(type === t ? "" : t); setParty(""); setBranch(""); }} active={type === t} />
          ))}
        </div>

        <FilterBar onReset={type || party || branch ? () => { setType(""); setParty(""); setBranch(""); } : undefined}>
          <FilterField label="Shipment Type">
            <FilterSelect value={type} onChange={(e) => { setType(e.target.value); setParty(""); setBranch(""); }}>
              <option value="">All Shipment Types</option>
              {types.map((t) => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>
          </FilterField>
          <div className="w-80">
            <SearchSelect label="Importer / Exporter" value={party} options={[{ value: "", label: "All importers / exporters" }, ...parties]}
              onChange={(v) => { setParty(v); setBranch(""); }} placeholder="Type to search" emptyText="No importer / exporter found" />
          </div>
          <FilterField label="Branch">
            <FilterSelect value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All</option>
              <option value="-">All branches (one format)</option>
              {branches.map((b) => <option key={b} value={b}>{b}</option>)}
            </FilterSelect>
          </FilterField>
        </FilterBar>

        {formats === null ? <p className="text-sm text-slate-400">Loading…</p> : (
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm">
            <DataTable<CombinedFormat>
              rows={rows}
              keyFor={(f) => f.id}
              emptyMessage={formats.length ? "No format matches the filters." : "No Combined Description saved yet. Add the first one."}
              onRowClick={(f) => setEditing({ groupId: f.template_id, party: f.party, branch: f.branch })}
              columns={[
                { header: "Importer / Exporter", render: (f) => (
                  <span className="block w-64 whitespace-normal">
                    <span className="block font-medium text-ink">{f.party}</span>
                    <span className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="rounded-md bg-cyan-50 px-2 py-0.5 font-medium text-cyan-700">{f.shipment_type || f.template}</span>
                      <span className={`rounded-md px-2 py-0.5 font-medium ${f.branch ? "bg-accent-50 text-accent-700" : "bg-slate-100 text-slate-600"}`}>
                        {f.branch ? `Branch ${f.branch}` : "All branches"}</span>
                    </span>
                  </span>) },
                { header: "Format", render: (f) => <span className="block w-56 whitespace-normal"><FormatPreview f={f} /></span> },
                { header: "Sample", render: (f) => f.sample
                  ? <span className="block w-56 whitespace-normal rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-800" title="The format on this company's latest product line">{f.sample}</span>
                  : <span className="text-xs text-slate-400">No job yet</span> },
                { header: "Last changed", render: (f) => (
                  <span className="whitespace-nowrap text-slate-700">{f.updated_at ? formatDateTime(f.updated_at) : "—"}
                    {f.updated_by && <span className="block text-xs text-slate-500">by {f.updated_by}</span>}</span>) },
                { header: "Actions", className: "pr-6", render: (f) => (
                  <span className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
                    <Button size="sm" variant="ghost" aria-label="Edit" title="Edit"
                      onClick={() => setEditing({ groupId: f.template_id, party: f.party, branch: f.branch })}><Pencil className="h-4 w-4" /></Button>
                    {canDelete && <Button size="sm" variant="ghost" aria-label="Delete" title="Delete" onClick={() => setDeleting(f)}><Trash2 className="h-4 w-4 text-rose-600" /></Button>}
                  </span>) },
              ]}
            />
          </div>
        )}
        <p className="text-xs text-slate-500">
          A job uses the format saved for its importer / exporter and branch, else the one for All branches, else the template's own.
          {!canDelete && " Your Tenant Admin or Manager can delete a format."}
        </p>
      </div>

      <Modal open={picking} onClose={() => setPicking(false)} title="Add a Combined Description - which Shipment Type?">
        <div className="grid gap-2">
          {templates.map((t) => (
            <Button key={t.id} variant="secondary" className="justify-start" onClick={() => { setPicking(false); setEditing({ groupId: t.id }); }}>
              {t.shipment_type || t.name}<span className="text-xs text-slate-500">{t.name}</span>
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
          <div className="mt-2"><FormatPreview f={f} /></div>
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
