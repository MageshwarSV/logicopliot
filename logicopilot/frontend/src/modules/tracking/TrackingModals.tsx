import { useEffect, useState } from "react";
import axios from "axios";
import { Container, RefreshCw, CircleStop, FileCheck } from "lucide-react";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill } from "../../components/ui/StatusBadge";
import * as api from "./api";
import { BE, EVENT, FIELD, SITE, STAGE, WRITEBACK, fmtDate } from "./trackingText";

const WB_STATUS: Record<string, string> = {
  pending: "to fill", filled: "filled, waits for Save", done: "in the ERP", mismatch: "ERP has another value", skipped: "skipped",
  failed: "failed",
};

const errText = (e: unknown, fallback: string) =>
  axios.isAxiosError(e) ? (typeof e.response?.data?.detail === "string" ? e.response.data.detail : fallback) : fallback;

/** One shipment: where each container is, its events, and what goes back into the ERP. */
export function ShipmentDetailModal({ id, canStop, onClose, onChanged }: {
  id: string; canStop: boolean; onClose: () => void; onChanged: () => void;
}) {
  const [d, setD] = useState<api.ShipmentDetail | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { api.getShipment(id).then(setD).catch((e) => setError(errText(e, "Could not load."))); }, [id]);

  const act = (what: "check" | "stop") => {
    setBusy(what);
    (what === "check" ? api.checkNow(id) : api.stopTracking(id))
      .then((x) => { setD(x); onChanged(); })
      .catch((e) => setError(errText(e, "Could not do that.")))
      .finally(() => setBusy(""));
  };

  return (
    <Modal open onClose={onClose} title={d ? `Shipment ${d.erp_job_no || d.mbl_no || d.hbl_no}` : "Shipment"} maxWidth="max-w-3xl">
      {error && <Alert>{error}</Alert>}
      {!d ? <p className="py-8 text-center text-sm text-slate-500">Loading…</p> : (
        <div className="flex max-h-[70vh] flex-col gap-4 overflow-y-auto">
          <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm md:grid-cols-3">
            {[["Party", d.party_name], ["MBL", d.mbl_no], ["HBL", d.hbl_no], ["Port", d.pod_code], ["Vessel", d.vessel],
              ["ETA", d.eta ? `${fmtDate(d.eta)}${d.eta_source ? ` (${d.eta_source})` : ""}` : ""],
              ["IGM", d.igm_no ? `${d.igm_no}${d.line_no ? ` / line ${d.line_no}` : ""} · ${fmtDate(d.igm_date)}` : d.igm_note],
              ["BE", d.be_no ? `${d.be_no}${d.be_date ? ` · ${fmtDate(d.be_date)}` : ""}` : d.needs_be ? "Inward done, no BE in the ERP yet" : ""],
              ["Added from", d.source.replace("_", " ")]].map(([k, v]) => (
              <div key={k}><p className="text-xs font-medium text-slate-600">{k}</p><p className="text-slate-700">{v || "—"}</p></div>
            ))}
          </div>

          {d.containers.map((c) => (
            <Card key={c.container_no || "bl"} className="p-4">
              <SectionHeading icon={<Container />} title={c.container_no || "Container not known yet (tracked by the BL)"}
                actions={<Pill tone={STAGE[c.stage]?.tone ?? "slate"}>{STAGE[c.stage]?.label ?? c.stage}</Pill>} />
              {c.events.length === 0 ? (
                <p className="text-sm text-slate-500">Nothing found yet.</p>
              ) : (
                <ol className="flex flex-col gap-2 border-l border-slate-200 pl-4">
                  {c.events.map((e, i) => (
                    <li key={i} className="text-sm">
                      <span className="font-medium text-ink">{EVENT[e.type] ?? e.type}</span>
                      <span className="text-slate-700"> · {fmtDate(e.at, e.type !== "IGM" && e.type !== "INWARD")}</span>
                      <span className="text-xs text-slate-500">
                        {e.igm_no ? ` · IGM ${e.igm_no}` : ""}{e.line_no ? ` / line ${e.line_no}` : ""}
                        {e.cfs_name || e.cfs_code ? ` · ${e.cfs_name || e.cfs_code}` : ""}
                        {` · ${SITE[e.site] ?? e.site}`}
                      </span>
                    </li>
                  ))}
                </ol>
              )}
              <p className="mt-3 text-xs text-slate-500">
                Last checked {fmtDate(c.last_checked_at, true)}
                {c.next_check_at ? ` · next check ${fmtDate(c.next_check_at, true)}` : ""}
                {c.terminal ? ` · terminal ${SITE[c.terminal] ?? c.terminal}` : ""}
                {c.fail_count > 0 ? ` · the site did not answer ${c.fail_count} time(s), trying again` : ""}
              </p>
            </Card>
          ))}

          <Card className="p-4">
            <SectionHeading icon={<FileCheck />} title="Bill of Entry"
              actions={d.be_status ? <Pill tone={BE[d.be_status]?.tone ?? "slate"}>{BE[d.be_status]?.label ?? d.be_status}</Pill> : undefined} />
            {d.be_events.length === 0 ? (
              <p className="text-sm text-slate-500">
                {d.erp_status ? `The ERP shows: ${d.erp_status}. ` : ""}No ICEGATE messages read from the ERP yet.
              </p>
            ) : (
              <ol className="flex flex-col gap-2 border-l border-slate-200 pl-4">
                {d.be_events.map((e, i) => (
                  <li key={i} className="text-sm">
                    <span className={e.kind === "query" || e.kind === "rejected" ? "font-medium text-rose-700" : "font-medium text-ink"}>
                      {BE[e.kind]?.label ?? e.transaction}
                    </span>
                    <span className="text-slate-700"> · {fmtDate(e.at, true)}</span>
                    {e.text && <p className="text-xs text-slate-500">{e.text}{e.error_code ? ` (code ${e.error_code})` : ""}</p>}
                  </li>
                ))}
              </ol>
            )}
            {d.erp_status && d.be_events.length > 0 && <p className="mt-2 text-xs text-slate-500">The ERP job list shows: {d.erp_status}</p>}
          </Card>

          <Card className="p-4">
            <SectionHeading icon={<FileCheck />} title="Into the ERP" />
            {d.writebacks.length === 0 ? (
              <p className="text-sm text-slate-500">{d.erp_job_no ? "Nothing found yet to fill in the ERP." : "No ERP job no. yet - found values wait for it."}</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {d.writebacks.map((w) => (
                  <Pill key={`${w.field}-${w.value}`} tone={w.status === "done" ? "emerald" : w.status === "pending" || w.status === "filled" ? "amber" : w.status === "mismatch" || w.status === "failed" ? "rose" : "slate"}>
                    {WRITEBACK[w.field] ?? w.field}: {w.value} · {WB_STATUS[w.status] ?? w.status}
                  </Pill>
                ))}
              </div>
            )}
          </Card>

          <div className="flex justify-end gap-2">
            {canStop && d.group !== "stopped" && (
              <Button variant="ghost" size="sm" isLoading={busy === "stop"} onClick={() => act("stop")}><CircleStop size={16} /> Stop tracking</Button>
            )}
            <Button variant="secondary" size="sm" onClick={onClose}>Close</Button>
            {d.stage !== "DONE" && (
              <Button size="sm" isLoading={busy === "check"} onClick={() => act("check")}><RefreshCw size={16} /> Check now</Button>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}

/** A person adds one shipment: the BL and / or container numbers are enough. */
export function AddShipmentModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ erp_job_no: "", mbl_no: "", hbl_no: "", containers: "", eta: "", pod_code: "", party_name: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const save = () => {
    setBusy(true);
    api.addShipment({ ...f, containers: f.containers.split(/[\s,;]+/).filter(Boolean) })
      .then(onSaved).catch((e) => setError(errText(e, "Could not add."))).finally(() => setBusy(false));
  };
  return (
    <Modal open onClose={onClose} title="Add shipment" maxWidth="max-w-lg">
      <div className="flex flex-col gap-4">
        {error && <Alert>{error}</Alert>}
        <div className="grid grid-cols-2 gap-4">
          <Input label="ERP job no." value={f.erp_job_no} onChange={set("erp_job_no")} placeholder="MAA/SI/04084/26-27" />
          <Input label="Party" value={f.party_name} onChange={set("party_name")} />
          <Input label="MBL" value={f.mbl_no} onChange={set("mbl_no")} />
          <Input label="HBL" value={f.hbl_no} onChange={set("hbl_no")} />
        </div>
        <Input label="Container numbers" value={f.containers} onChange={set("containers")} placeholder="CSNU5843116, TGHU1234567" />
        <div className="grid grid-cols-2 gap-4">
          <Input label="ETA" type="date" value={f.eta} onChange={set("eta")} />
          <Input label="Port of discharge" value={f.pod_code} onChange={set("pod_code")} placeholder="INMAA" />
        </div>
        <p className="text-xs text-slate-500">The MBL / HBL or one container number is enough. The same job or BL added twice stays one shipment.</p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button isLoading={busy} onClick={save}>Add</Button>
        </div>
      </div>
    </Modal>
  );
}

/** A person uploads an Excel / CSV list of shipments. */
export function UploadListModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{ added: number; skipped: number; errors: string[] } | null>(null);
  const send = () => {
    if (!file) return;
    setBusy(true);
    api.uploadList(file).then((r) => { setResult(r); onDone(); }).catch((e) => setError(errText(e, "Could not read the file.")))
      .finally(() => setBusy(false));
  };
  return (
    <Modal open onClose={onClose} title="Upload a list" maxWidth="max-w-lg">
      <div className="flex flex-col gap-4">
        {error && <Alert>{error}</Alert>}
        <p className="text-sm text-slate-700">
          An Excel (.xlsx) or CSV file, one row per shipment or per container. Columns are found by their headings:
          Job No, MBL, HBL, Container No, Size, ETA, POD, Party.
        </p>
        <input type="file" accept=".xlsx,.csv" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }}
          className="text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-brand-50 file:px-3 file:py-2 file:text-sm file:font-medium file:text-brand-700" />
        {result && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
            <p><span className="font-semibold text-ink">{result.added.toLocaleString("en-IN")}</span> rows added
              {result.skipped ? `, ${result.skipped.toLocaleString("en-IN")} left out` : ""}.</p>
            {result.errors.slice(0, 8).map((x) => <p key={x} className="text-xs text-slate-500">{x}</p>)}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>{result ? "Close" : "Cancel"}</Button>
          {!result && <Button isLoading={busy} disabled={!file} onClick={send}>Upload</Button>}
        </div>
      </div>
    </Modal>
  );
}

/** Tenant Admin: which template labels are read for each tracking field (first filled one wins), and
 *  which ERP box each found value is filled into by the ERP extension. */
export function FieldLabelsModal({ onClose }: { onClose: () => void }) {
  const [d, setD] = useState<api.JobFields | null>(null);
  const [wb, setWb] = useState<api.WritebackSettings | null>(null);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [boxes, setBoxes] = useState<Record<string, string>>({});
  const [dateFormat, setDateFormat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const join = (m: Record<string, string[]>) => Object.fromEntries(Object.entries(m).map(([k, v]) => [k, v.join(", ")]));
  const split = (m: Record<string, string>) =>
    Object.fromEntries(Object.entries(m).map(([k, v]) => [k, v.split(",").map((x) => x.trim()).filter(Boolean)]));
  useEffect(() => {
    api.getJobFields().then((x) => { setD(x); setEdit(join(x.job_fields)); }).catch((e) => setError(errText(e, "Could not load.")));
    api.getWriteback().then((x) => { setWb(x); setBoxes(join(x.targets)); setDateFormat(x.date_format); }).catch(() => {});
  }, []);
  const save = (reset = false) => {
    setBusy(true);
    Promise.all([
      api.setJobFields(reset ? null : split(edit)),
      wb ? api.setWriteback(reset ? null : split(boxes), reset ? "" : dateFormat) : Promise.resolve(null),
    ]).then(onClose).catch((e) => setError(errText(e, "Could not save."))).finally(() => setBusy(false));
  };
  return (
    <Modal open onClose={onClose} title="Field labels" maxWidth="max-w-xl">
      <div className="flex flex-col gap-4">
        {error && <Alert>{error}</Alert>}
        {!d ? <p className="text-sm text-slate-500">Loading…</p> : (
          <div className="flex max-h-[60vh] flex-col gap-3 overflow-y-auto">
            <p className="text-sm text-slate-700">
              The labels your templates use for each value, read from Sea Import jobs and ERP extension saves.
              The first label with a value wins. Separate labels with commas.
            </p>
            {Object.keys(d.defaults).map((k) => (
              <Input key={k} label={FIELD[k] ?? k} value={edit[k] ?? ""} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} />
            ))}
            {wb && (
              <>
                <SectionHeading icon={<FileCheck />} title="Boxes in the ERP" className="mt-2" />
                <p className="text-sm text-slate-700">
                  Where the ERP extension fills each found value: the label the ERP script uses for the box, or the
                  box's id written as #id. Only empty boxes are filled; the operator presses Save.
                </p>
                {Object.keys(wb.defaults.targets).map((k) => (
                  <Input key={k} label={WRITEBACK[k] ?? k} value={boxes[k] ?? ""} onChange={(e) => setBoxes({ ...boxes, [k]: e.target.value })} />
                ))}
                <Input label="ERP date format" value={dateFormat} onChange={(e) => setDateFormat(e.target.value)}
                  placeholder="%d-%b-%Y (26-Nov-2026)" />
              </>
            )}
          </div>
        )}
        <div className="flex justify-end gap-2">
          {(d?.customised || wb?.customised) && <Button variant="ghost" onClick={() => save(true)}>Back to defaults</Button>}
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button isLoading={busy} disabled={!d} onClick={() => save()}>Save</Button>
        </div>
      </div>
    </Modal>
  );
}
