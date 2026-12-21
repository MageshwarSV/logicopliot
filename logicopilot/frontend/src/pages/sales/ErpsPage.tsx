/** Sales > ERP list (2026-12-21): every ERP our leads use, its ERP fit (Ready = we file into it today,
 * Coming, Other), other names people type (aliases), and the pitch the phone app shows. A Sales admin
 * edits it; saving files every lead again by name or alias (app/core/sales_erp.py). */
import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import * as S from "../../api/sales";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { ErpPill, ErrorText, FIT_LABEL, TextArea, apiError, useSales } from "./crm";

const EMPTY: S.ErpIn = { name: "", aliases: [], fit: "other", pitch: "", reference_customer: "", golive_days: null, sort_order: 0, demo_url: "", brochure_url: "" };

export function ErpsPage() {
  const { me, erps, reloadErps } = useSales();
  const admin = me?.level === "admin";
  const [open, setOpen] = useState<S.SalesErp | "new" | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-3xl text-sm text-slate-600">
          <b>ERP fit</b> says how fast Cargora goes live for a customer on that ERP: <b>Ready</b> = we file into it today,
          <b> Coming</b> = being built, <b>Other</b> = not yet. Leads typed with any name or alias below are filed under the ERP,
          so the phone app can list the Ready ones first.{!admin && " Only a Sales admin changes this list."}
        </p>
        {admin && <Button onClick={() => setOpen("new")}><Plus className="h-4 w-4" />Add ERP</Button>}
      </div>
      <ErrorText msg={msg} />
      <Card>
        <DataTable rows={erps} keyFor={(e) => e.id} emptyMessage="No ERPs yet." onRowClick={admin ? (e) => setOpen(e) : undefined}
          columns={[
            { header: "ERP", render: (e) => <ErpPill erp={e.name} fit={e.fit} /> },
            { header: "ERP fit", render: (e) => FIT_LABEL[e.fit] },
            { header: "Also called", render: (e) => e.aliases.length ? <span className="text-sm text-slate-600">{e.aliases.join(", ")}</span> : "-" },
            { header: "Pitch", render: (e) => e.pitch ? <span className="line-clamp-2 max-w-md text-sm text-slate-600">{e.pitch.split("\n").filter(Boolean).join(" · ")}</span> : "-" },
            { header: "Reference customer", render: (e) => e.reference_customer || "-" },
            { header: "Go-live", render: (e) => (e.golive_days != null ? `about ${e.golive_days} days` : "-") },
            { header: "Leads", render: (e) => e.leads },
          ]} />
      </Card>
      {open && <ErpModal erp={open === "new" ? null : open} onClose={() => setOpen(null)}
        onDone={(text) => { setOpen(null); setMsg(null); reloadErps(); if (text) setMsg(text); }} />}
    </div>
  );
}

function ErpModal({ erp, onClose, onDone }: { erp: S.SalesErp | null; onClose: () => void; onDone: (note?: string) => void }) {
  const [f, setF] = useState<S.ErpIn>(erp ? { ...erp } : EMPTY);
  const [aliases, setAliases] = useState((erp?.aliases ?? []).join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true); setError(null);
    const body = { ...f, aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean) };
    try {
      const r = erp ? await S.editErp(erp.id, body) : await S.addErp(body);
      onDone(r.leads_changed ? `${r.leads_changed} lead${r.leads_changed === 1 ? "" : "s"} filed again.` : undefined);
    } catch (e) { setError(apiError(e, "Could not save.")); setBusy(false); }
  };
  const remove = async () => {
    if (!erp || !window.confirm(`Delete ${erp.name}? Its ${erp.leads} lead(s) keep the name as typed text, ERP fit Other.`)) return;
    setBusy(true); setError(null);
    try { await S.deleteErp(erp.id); onDone(); } catch (e) { setError(apiError(e, "Could not delete.")); setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={erp ? erp.name : "Add ERP"} maxWidth="max-w-2xl">
      <div className="grid gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Name *" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Live IMPEX" />
          <Select label="ERP fit" value={f.fit} onChange={(e) => setF({ ...f, fit: e.target.value as S.ErpIn["fit"] })}>
            {(["ready", "coming", "other"] as const).map((k) => <option key={k} value={k}>{FIT_LABEL[k]}</option>)}
          </Select>
        </div>
        <Input label="Also called (comma between names)" value={aliases} onChange={(e) => setAliases(e.target.value)}
          placeholder="Logi-Sys, Logi-Sys Pro, Softlink" />
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Input label="Reference customer" value={f.reference_customer} onChange={(e) => setF({ ...f, reference_customer: e.target.value })} />
          </div>
          <Input label="Go-live in (days)" inputMode="numeric" value={f.golive_days ?? ""}
            onChange={(e) => setF({ ...f, golive_days: e.target.value.trim() ? Math.max(0, Number(e.target.value.replace(/\D/g, "")) || 0) : null })} />
        </div>
        <TextArea label="Pitch (what to say - one point a line; the phone app's Pitch tab)" rows={5} value={f.pitch}
          onChange={(e) => setF({ ...f, pitch: e.target.value })} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Demo video link" value={f.demo_url} onChange={(e) => setF({ ...f, demo_url: e.target.value })} placeholder="https://" />
          <Input label="Brochure link" value={f.brochure_url} onChange={(e) => setF({ ...f, brochure_url: e.target.value })} placeholder="https://" />
        </div>
        <Input label="Order in lists" inputMode="numeric" value={String(f.sort_order)}
          onChange={(e) => setF({ ...f, sort_order: Number(e.target.value.replace(/\D/g, "")) || 0 })} />
        <ErrorText msg={error} />
        <div className="flex justify-between gap-2">
          {erp ? <Button variant="secondary" onClick={() => void remove()} disabled={busy}><Trash2 className="h-4 w-4" />Delete</Button> : <span />}
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button onClick={() => void save()} isLoading={busy} disabled={!f.name.trim()}>Save</Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
