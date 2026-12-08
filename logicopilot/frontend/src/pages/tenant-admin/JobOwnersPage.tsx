/** Job Owners: which operator owns a job that arrives with no owner (auto-forwarded pre-alerts) - by
 *  client, branch and shipment type, several of each; the most specific rule wins. Jobs no rule
 *  matched wait in Unassigned. Tenant Admin and Manager. Backend: app/api/v1/job_owners.py. */
import { useEffect, useState } from "react";
import { Inbox, Sparkles, UserCheck, X } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { FilterSelect } from "../../components/ui/FilterBar";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as api from "../../api/jobOwners";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";

const EMPTY: api.OwnerRule = { clients: [], branches: [], streams: [] };
const chip = "inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium";
const any = (xs: string[], word: string) => (xs.length ? xs.join(", ") : `All ${word}`);

function Toggles({ options, chosen, onChange }: { options: string[]; chosen: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      {options.map((o) => {
        const on = chosen.includes(o);
        return (
          <button key={o} type="button" onClick={() => onChange(on ? chosen.filter((x) => x !== o) : [...chosen, o])}
            className={`${chip} border ${on ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-700 hover:border-brand-300"}`}>
            {o}
          </button>
        );
      })}
      {options.length === 0 && <span className="text-xs text-slate-500">None set up yet.</span>}
    </div>
  );
}

function RuleEditor({ op, data, suggestion, onClose, onSaved }: {
  op: api.OwnerOperator; data: api.JobOwners; suggestion?: api.OwnerRule; onClose: () => void; onSaved: () => void;
}) {
  const [rule, setRule] = useState<api.OwnerRule>(op.rule);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<{ name: string; jobs: number }[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => { api.getOwnerClients(q).then(setFound).catch(() => setFound([])); }, 250);
    return () => clearTimeout(t);
  }, [q]);
  const save = async () => {
    setBusy(true);
    try { await api.saveOwnerRule(op.id, rule); onSaved(); } catch (e) { setError(apiError(e, "Could not save.")); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title={`Jobs for ${op.name}`} maxWidth="max-w-2xl">
      <div className="grid gap-5 text-sm">
        <p className="text-slate-600">A job with no owner goes to {op.name} when it matches all three. Leave a part empty for "all".</p>
        {suggestion && (
          <button type="button" onClick={() => setRule(suggestion)} className="flex items-center gap-2 rounded-lg border border-brand-100 bg-brand-50 px-3 py-2 text-left text-brand-700 hover:bg-brand-100">
            <Sparkles className="h-4 w-4 shrink-0" />
            <span>Use what {op.name} handled before: {any(suggestion.clients.slice(0, 4), "clients")}{suggestion.clients.length > 4 ? ` +${suggestion.clients.length - 4}` : ""} · {any(suggestion.branches, "branches")} · {any(suggestion.streams, "types")}</span>
          </button>
        )}
        <div>
          <p className="mb-2 font-semibold text-ink">Shipment types</p>
          <Toggles options={data.streams} chosen={rule.streams} onChange={(streams) => setRule({ ...rule, streams })} />
        </div>
        <div>
          <p className="mb-2 font-semibold text-ink">Branches</p>
          <Toggles options={data.branches} chosen={rule.branches} onChange={(branches) => setRule({ ...rule, branches })} />
        </div>
        <div>
          <p className="mb-2 font-semibold text-ink">Clients <span className="font-normal text-slate-500">(importer on an import, exporter on an export)</span></p>
          <div className="mb-2 flex flex-wrap gap-2">
            {rule.clients.map((c) => (
              <span key={c} className={`${chip} bg-brand-50 text-brand-700`}>{c}
                <button type="button" aria-label={`Remove ${c}`} onClick={() => setRule({ ...rule, clients: rule.clients.filter((x) => x !== c) })}><X className="h-3 w-3" /></button>
              </span>
            ))}
            {rule.clients.length === 0 && <span className="text-xs text-slate-500">All clients</span>}
          </div>
          <Input label="Add a client" id="owner-client-search" placeholder="Search by name…" value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="mt-2 flex max-h-40 flex-wrap gap-2 overflow-y-auto">
            {found.filter((c) => !rule.clients.includes(c.name)).map((c) => (
              <button key={c.name} type="button" onClick={() => setRule({ ...rule, clients: [...rule.clients, c.name] })}
                className={`${chip} border border-slate-200 bg-white text-slate-700 hover:border-brand-300`}>
                + {c.name} <span className="text-slate-400">{c.jobs}</span>
              </button>
            ))}
          </div>
        </div>
        {error && <p className="text-rose-600">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setRule(EMPTY)}>Clear</Button>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={save} isLoading={busy}>Save</Button>
        </div>
      </div>
    </Modal>
  );
}

export function JobOwnersPage() {
  const [data, setData] = useState<api.JobOwners | null>(null);
  const [suggest, setSuggest] = useState<Record<string, api.OwnerRule>>({});
  const [editing, setEditing] = useState<api.OwnerOperator | null>(null);
  const [pick, setPick] = useState<Record<string, string>>({});
  const [addClient, setAddClient] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const load = () => api.getJobOwners().then(setData).catch((e) => setError(apiError(e, "Could not load job owners.")));
  useEffect(() => { void load(); api.getOwnerSuggestions().then(setSuggest).catch(() => undefined); }, []);

  const give = async (job: api.UnassignedJob) => {
    const uid = pick[job.id];
    if (!uid) return;
    try {
      const r = await api.assignJob(job.id, uid, addClient);
      const who = data?.operators.find((o) => o.id === uid)?.name ?? "";
      setNote(`${job.reference} given to ${who}${r.client_added ? `; ${r.client_added} added to ${who}'s clients` : ""}.`);
      void load();
    } catch (e) { setError(apiError(e, "Could not assign.")); }
  };

  return (
    <AppShell title="Job Owners" subtitle="Which operator gets a job that arrives on its own (auto-forwarded pre-alerts) - by client, branch and shipment type.">
      <div className="grid gap-6">
        {error && <p className="text-sm text-rose-600">{error}</p>}
        {note && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{note}</p>}
        <Card className="p-5">
          <SectionHeading icon={<UserCheck />} title="Operators" />
          <p className="mb-3 text-sm text-slate-600">When several operators match a job, the most specific wins: a named client beats "all clients", a branch beats "all branches". A job an operator forwarded from their own address stays theirs.</p>
          <DataTable rows={data?.operators ?? []} keyFor={(o) => o.id} emptyMessage="No active operators."
            columns={[
              { header: "Operator", render: (o) => <span className="font-medium text-ink">{o.name}</span> },
              { header: "Clients", render: (o) => <span className="text-slate-600">{any(o.rule.clients, "clients")}</span> },
              { header: "Branches", render: (o) => <span className="text-slate-600">{any(o.rule.branches, "branches")}</span> },
              { header: "Shipment types", render: (o) => <span className="text-slate-600">{any(o.rule.streams, "types")}</span> },
              { header: "", render: (o) => (
                <div className="flex items-center justify-end gap-2">
                  {!o.rule.clients.length && !o.rule.branches.length && !o.rule.streams.length && <span className="text-xs text-amber-700">Gets no jobs</span>}
                  <Button size="sm" variant="secondary" onClick={() => setEditing(o)}>Edit</Button>
                </div>) },
            ]} />
        </Card>

        <Card className="p-5">
          <SectionHeading icon={<Inbox />} title={`Unassigned (${data?.unassigned.length ?? 0})`}
            actions={<label className="flex items-center gap-2 text-xs text-slate-600"><input type="checkbox" checked={addClient} onChange={(e) => setAddClient(e.target.checked)} className="h-3.5 w-3.5 rounded border-slate-300 text-brand-600" />Also add the client to that operator</label>} />
          <p className="mb-3 text-sm text-slate-600">Jobs of the last 7 days that no rule matched (a new client, or no rule yet).</p>
          <DataTable rows={data?.unassigned ?? []} keyFor={(j) => j.id} emptyMessage="Every job has an owner."
            columns={[
              { header: "Job", render: (j) => <span className="font-mono text-xs">{j.reference}</span> },
              { header: "Came in", render: (j) => <span className="text-slate-600">{j.created_at ? formatDateTime(j.created_at) : ""}</span> },
              { header: "Client", render: (j) => j.client || <span className="text-slate-400">not read yet</span> },
              { header: "Branch · type", render: (j) => <span className="text-slate-600">{[j.branch, j.stream].filter(Boolean).join(" · ")}</span> },
              { header: "Give to", render: (j) => (
                <div className="flex items-center justify-end gap-2">
                  <FilterSelect className="w-44" value={pick[j.id] ?? ""} onChange={(e) => setPick({ ...pick, [j.id]: e.target.value })} aria-label="Operator">
                    <option value="">Choose…</option>
                    {(data?.operators ?? []).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                  </FilterSelect>
                  <Button size="sm" disabled={!pick[j.id]} onClick={() => give(j)}>Give</Button>
                </div>) },
            ]} />
        </Card>
      </div>
      {editing && data && (
        <RuleEditor op={editing} data={data} suggestion={suggest[editing.id]} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); setNote(`Saved ${editing.name}'s jobs.`); void load(); }} />
      )}
    </AppShell>
  );
}
