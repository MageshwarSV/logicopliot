/** Super Admin > Customers > BI Snapshot Library (2026-12-23, Cargora BI Snapshots).
 *
 *  A customer asks for a report -> log the request -> a developer builds it (a code template) ->
 *  pick that template here (Draft) -> Test with the customer's real numbers, send to our own number
 *  -> Approve for chosen customers. Only approved snapshots appear on the customer's BI Snapshots
 *  page; Off takes it away from everyone. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { BarChart3, FlaskConical, Pencil, Plus } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import * as api from "../../api/biWhatsapp";
import type { Library, LibraryInput, LibraryItem, LibraryStatus } from "../../api/biWhatsapp";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Modal } from "../../components/ui/Modal";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import { formatDateTime } from "../../utils/dateTime";

const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100";
const STATUS: Record<LibraryStatus, { label: string; tone: Tone; help: string }> = {
  requested: { label: "Requested", tone: "amber", help: "Asked for by a customer - not built yet." },
  draft: { label: "Draft", tone: "slate", help: "Built - being shaped." },
  testing: { label: "Testing", tone: "violet", help: "Being tested with real numbers." },
  approved: { label: "Approved", tone: "emerald", help: "Available to the chosen customers." },
  off: { label: "Off", tone: "rose", help: "Available to nobody." },
};

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

const EMPTY: LibraryInput = { name: "", description: "", request: "", requested_tenant_id: null, template_key: null,
  status: "requested", tenant_ids: [], notes: "" };

export function BiSnapshotLibraryPage() {
  const [lib, setLib] = useState<Library | null>(null);
  const [show, setShow] = useState<string>("all");
  const [edit, setEdit] = useState<{ id: string | null; form: LibraryInput } | null>(null);
  const [test, setTest] = useState<{ item: LibraryItem; tenantId: string; phone: string } | null>(null);
  const [result, setResult] = useState<{ url: string | null; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setLib(await api.getLibrary()); } catch (e) { setError(errText(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function save() {
    if (!edit) return;
    setBusy("save"); setError(null);
    try {
      setLib(edit.id ? await api.editLibraryItem(edit.id, edit.form) : await api.addLibraryItem(edit.form));
      setEdit(null);
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  async function runTest(send: boolean) {
    if (!test) return;
    setBusy(send ? "send" : "build"); setError(null); setResult(null);
    try {
      const r = await api.testLibraryItem(test.item.id, test.tenantId, send ? test.phone : undefined);
      setResult({ url: r.render_id ? await api.renderUrl(r.render_id) : null,
        text: r.message ?? `${r.label}${r.sent_to ? ` · sent to ${r.sent_to}` : " · nothing sent"}` });
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  const f = edit?.form;
  const setF = (patch: Partial<LibraryInput>) => edit && setEdit({ ...edit, form: { ...edit.form, ...patch } });
  const items = (lib?.items ?? []).filter((i) => show === "all" || i.status === show);
  // A draft can point at an unused template, or keep the one it has.
  const templateChoices = edit && lib ? [
    ...(lib.items.find((i) => i.id === edit.id)?.template_key ? [{ key: lib.items.find((i) => i.id === edit.id)!.template_key!, name: "(current)" }] : []),
    ...lib.free_templates] : [];

  return (
    <AppShell title="BI Snapshot Library" icon={<BarChart3 className="h-6 w-6" />}
      subtitle="Customer report requests: build, test with their numbers, approve for chosen customers.">
      <div className="max-w-5xl space-y-5">
        {error && <p className="rounded-xl bg-rose-50 px-4 py-2.5 text-sm text-rose-700">{error}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs value={show} onChange={setShow} items={[{ key: "all", label: "All" },
            ...(lib?.statuses ?? []).map((k) => ({ key: k, label: `${STATUS[k].label} (${(lib?.items ?? []).filter((i) => i.status === k).length})` }))]} />
          <Button size="sm" onClick={() => setEdit({ id: null, form: { ...EMPTY } })}><Plus className="h-4 w-4" /> New request</Button>
        </div>
        <Card className="p-5">
          <SectionHeading icon={<BarChart3 className="h-5 w-5" />} title="Snapshots" />
          {!lib ? <p className="py-4 text-sm text-slate-500">Loading…</p> : items.length === 0 ? (
            <p className="py-4 text-sm text-slate-500">Nothing here.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {items.map((i) => (
                <li key={i.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
                  <div className="min-w-0 text-sm">
                    <p className="font-semibold text-slate-900">{i.name} <Pill tone={STATUS[i.status].tone} className="ml-1">{STATUS[i.status].label}</Pill></p>
                    {i.description && <p className="text-xs text-slate-600">{i.description}</p>}
                    {i.request && <p className="mt-1 text-xs text-slate-500">Request{i.requested_tenant_name ? ` from ${i.requested_tenant_name}` : ""}: {i.request}</p>}
                    <p className="mt-1 text-xs text-slate-500">
                      {i.built ? `Template: ${i.template_key}` : "Not built yet"}
                      {i.tenants.length ? ` · for ${i.tenants.join(", ")}` : ""}
                      {i.approved_by ? ` · approved by ${i.approved_by}${i.approved_at ? ` ${formatDateTime(i.approved_at)}` : ""}` : ""}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <Button variant="secondary" size="sm" disabled={!i.built}
                      onClick={() => { setResult(null); setTest({ item: i, tenantId: i.requested_tenant_id ?? i.tenant_ids[0] ?? lib.customers[0]?.id ?? "", phone: "" }); }}>
                      <FlaskConical className="h-4 w-4" /> Test</Button>
                    <Button variant="ghost" size="sm" onClick={() => setEdit({ id: i.id, form: { name: i.name, description: i.description, request: i.request,
                      requested_tenant_id: i.requested_tenant_id, template_key: i.template_key, status: i.status, tenant_ids: i.tenant_ids, notes: i.notes } })}>
                      <Pencil className="h-4 w-4" /></Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? "Edit snapshot" : "New request"} maxWidth="max-w-lg">
        {f && lib && (
          <div className="space-y-4">
            <label className="block text-sm font-medium text-slate-700">Name
              <input className={`${field} mt-1`} value={f.name} maxLength={120} placeholder="Shipment delay" onChange={(e) => setF({ name: e.target.value })} />
            </label>
            <label className="block text-sm font-medium text-slate-700">Customer's request
              <textarea className={`${field} mt-1`} rows={3} value={f.request} placeholder="What they asked for, how often, for whom" onChange={(e) => setF({ request: e.target.value })} />
            </label>
            <label className="block text-sm font-medium text-slate-700">Requested by
              <select className={`${field} mt-1`} value={f.requested_tenant_id ?? ""} onChange={(e) => setF({ requested_tenant_id: e.target.value || null })}>
                <option value="">(our idea)</option>
                {lib.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">Description (shown to the customer)
              <textarea className={`${field} mt-1`} rows={2} value={f.description} onChange={(e) => setF({ description: e.target.value })} />
            </label>
            <label className="block text-sm font-medium text-slate-700">Built template
              <select className={`${field} mt-1`} value={f.template_key ?? ""} onChange={(e) => setF({ template_key: e.target.value || null })}>
                <option value="">(not built yet)</option>
                {templateChoices.map((t) => <option key={t.key} value={t.key}>{t.key} {t.name}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">Status
              <select className={`${field} mt-1`} value={f.status} onChange={(e) => setF({ status: e.target.value as LibraryStatus })}>
                {lib.statuses.map((k) => <option key={k} value={k}>{STATUS[k].label} - {STATUS[k].help}</option>)}
              </select>
            </label>
            <div>
              <p className="text-sm font-medium text-slate-700">Approved for</p>
              <ul className="mt-1 max-h-48 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                {lib.customers.map((c) => {
                  const on = f.tenant_ids.includes(c.id);
                  return (
                    <li key={c.id} className="flex items-center gap-3 px-3 py-2 text-sm">
                      <input type="checkbox" checked={on} className="h-4 w-4 accent-brand-600"
                        onChange={() => setF({ tenant_ids: on ? f.tenant_ids.filter((x) => x !== c.id) : [...f.tenant_ids, c.id] })} />
                      <span className="truncate">{c.name}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
            <label className="block text-sm font-medium text-slate-700">Notes (internal)
              <textarea className={`${field} mt-1`} rows={2} value={f.notes} onChange={(e) => setF({ notes: e.target.value })} />
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
              <Button isLoading={busy === "save"} disabled={!f.name.trim()} onClick={() => void save()}>Save</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!test} onClose={() => setTest(null)} title={`Test · ${test?.item.name ?? ""}`} maxWidth="max-w-3xl">
        {test && lib && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-sm font-medium text-slate-700">With the numbers of
                <select className={`${field} mt-1`} value={test.tenantId} onChange={(e) => setTest({ ...test, tenantId: e.target.value })}>
                  {lib.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
              <label className="block text-sm font-medium text-slate-700">Send to our number (optional)
                <input className={`${field} mt-1`} value={test.phone} placeholder="+91 …" onChange={(e) => setTest({ ...test, phone: e.target.value })} />
              </label>
            </div>
            <p className="text-xs text-slate-500">Uses yesterday's real numbers. Nothing goes to the customer.</p>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" isLoading={busy === "build"} disabled={!test.tenantId} onClick={() => void runTest(false)}>Build picture</Button>
              <Button isLoading={busy === "send"} disabled={!test.tenantId || !test.phone.trim()} onClick={() => void runTest(true)}>Build and send to this number</Button>
            </div>
            {result && <p className="text-sm text-slate-700">{result.text}</p>}
            {result?.url && <img src={result.url} alt="Snapshot test" className="w-full rounded-xl border border-slate-200" />}
          </div>
        )}
      </Modal>
    </AppShell>
  );
}
