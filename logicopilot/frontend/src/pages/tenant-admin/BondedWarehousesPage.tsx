import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";
import { Modal } from "../../components/ui/Modal";
import { DatabaseIcon, PencilIcon, PlusIcon } from "../../components/ui/icons";
import { FIELD_CLASS, OUTLINE_BTN, StatusToggle } from "../../components/tenant-admin/masterDataUi";
import * as bondApi from "../../api/bond";
import type { BondProfile, BondProfileInput } from "../../api/bond";

function errorText(err: unknown, fallback: string): string {
  return axios.isAxiosError(err) ? err.response?.data?.detail ?? fallback : fallback;
}

const BLANK: BondProfileInput = {
  consignee_key: "", warehouse_code: "", branch_label: "", erp_branch: "", importer_name: "",
  warehouse_address: "", licence_no: "", licence_date: "", iec_no: "", permission_text: "",
  bond_no: "", bond_date: "", bond_section: "59(2)", request_section: "65",
  transfer_section: "65", bond_year: "",
  cfs_name: "", insurance_policy: "", insurance_valid_to: "",
  space_cert_style: "block", space_cert_to: "", letterhead_footer: "", cha_name: "",
  letterhead_at_top: false,
  is_active: true,
};

/** Tenant Admin -> Master Data -> Bonded Warehouses.
 *
 *  One row per customer AND warehouse, because one customer has several: Foxconn Hon Hai files
 *  against CDL1R019 at Sriperumbudur and against Plot 133 at Devanahalli, each on its own
 *  general bond. Everything here is printed, unchanged, onto a job's Bond Documents pack. */
export function BondedWarehousesPage() {
  const [profiles, setProfiles] = useState<BondProfile[] | null>(null);
  const [customers, setCustomers] = useState<string[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [switching, setSwitching] = useState(false);
  /** Which row is mid-flight: a profile id, or "all". */
  const [busyId, setBusyId] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; form: BondProfileInput } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function load() {
    bondApi.listBondProfiles()
      .then((d) => { setProfiles(d.profiles); setCustomers(d.customers); setEnabled(d.enabled); })
      .catch((err) => setError(errorText(err, "Could not load the bonded warehouses.")));
  }
  useEffect(load, []);

  const byCustomer = useMemo(() => {
    const out = new Map<string, BondProfile[]>();
    for (const p of profiles ?? []) {
      const list = out.get(p.consignee_key) ?? [];
      list.push(p);
      out.set(p.consignee_key, list);
    }
    return [...out.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [profiles]);

  async function save() {
    if (!editing) return;
    setSaving(true);
    setError(null);
    try {
      if (editing.id) await bondApi.updateBondProfile(editing.id, editing.form);
      else await bondApi.createBondProfile(editing.form);
      setNotice(`Saved ${editing.form.branch_label || editing.form.warehouse_code}.`);
      setEditing(null);
      load();
    } catch (err) {
      setError(errorText(err, "Could not save."));
    } finally {
      setSaving(false);
    }
  }

  async function flip(next: boolean) {
    setSwitching(true);
    setError(null);
    try {
      setEnabled(await bondApi.setBondDocumentsEnabled(next));
      setNotice(next
        ? "Bond documents are on. The button shows on a job whose customer has a bonded warehouse here."
        : "Bond documents are off. The button is gone from every job, and the pack itself is refused.");
    } catch (err) {
      setError(errorText(err, "Could not change the switch."));
    } finally {
      setSwitching(false);
    }
  }

  async function flipOne(p: BondProfile, next: boolean) {
    setBusyId(p.id);
    setError(null);
    try {
      await bondApi.setBondProfileActive(p.id, next);
      setProfiles((list) => list?.map((x) => (x.id === p.id ? { ...x, is_active: next } : x)) ?? null);
    } catch (err) {
      setError(errorText(err, "Could not change that warehouse."));
    } finally {
      setBusyId(null);
    }
  }

  async function flipAll(next: boolean) {
    setBusyId("all");
    setError(null);
    try {
      const changed = await bondApi.setAllBondProfilesActive(next);
      setProfiles((list) => list?.map((x) => ({ ...x, is_active: next })) ?? null);
      setNotice(`${changed} warehouse${changed === 1 ? "" : "s"} switched ${next ? "on" : "off"}.`);
    } catch (err) {
      setError(errorText(err, "Could not change them."));
    } finally {
      setBusyId(null);
    }
  }

  const f = editing?.form;
  const set = (k: keyof BondProfileInput, v: string | boolean) =>
    setEditing((e) => (e ? { ...e, form: { ...e.form, [k]: v } } : e));

  return (
    <AppShell
      title="Bonded Warehouses"
      subtitle="What a customer's bond paperwork repeats on every shipment. One entry per warehouse - a customer with two warehouses files on two different bonds."
      icon={<DatabaseIcon className="h-6 w-6" />}
    >
      <div className="space-y-5">
        {error && <Alert>{error}</Alert>}
        {notice && (
          <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-300">
            {notice}
          </div>
        )}

        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-slate-50 px-6 py-4 dark:border-slate-700 dark:bg-slate-800/40">
            <StatusToggle
              active={enabled}
              busy={switching}
              label="Bond documents"
              onChange={(next) => void flip(next)}
            />
            <div className="text-sm">
              <span className="font-medium text-slate-700 dark:text-slate-200">
                Bond documents {enabled ? "on" : "off"}
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {enabled
                  ? "Shown on a job whose customer has a bonded warehouse below."
                  : "Hidden from every job, and the pack itself is refused even with a kept link."}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3 border-b border-slate-200 px-6 py-4 dark:border-slate-700">
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Printed onto the Bond Documents pack on a job — Note for Order, transfer FORM and Space Certificate.
            </p>
            <div className="ml-auto flex items-center gap-2">
              {(profiles?.length ?? 0) > 1 && (
                <>
                  <button type="button" className={OUTLINE_BTN} disabled={busyId !== null}
                          onClick={() => void flipAll(true)}>All on</button>
                  <button type="button" className={OUTLINE_BTN} disabled={busyId !== null}
                          onClick={() => void flipAll(false)}>All off</button>
                </>
              )}
              <Button onClick={() => setEditing({ id: null, form: { ...BLANK } })}>
                <PlusIcon className="h-4 w-4" /> Add a warehouse
              </Button>
            </div>
          </div>

          <div className="px-6 py-5">
            {profiles === null ? (
              <p className="text-sm text-slate-500 dark:text-slate-400">Loading…</p>
            ) : profiles.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-300 px-4 py-8 text-center text-sm text-slate-500 dark:border-slate-600 dark:text-slate-400">
                No bonded warehouse yet. A job's Bond Documents pack prints its bond number, warehouse code
                and licence blank until one is added here.
              </p>
            ) : (
              <div className="space-y-6">
                {byCustomer.map(([customer, list]) => (
                  <div key={customer}>
                    <h3 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">{customer}</h3>
                    <div className="grid gap-3 sm:grid-cols-2">
                      {list.map((p) => (
                        <div key={p.id} className={`rounded-lg border p-3 text-sm ${p.is_active ? "border-slate-200 dark:border-slate-700" : "border-slate-200 opacity-50 dark:border-slate-700"}`}>
                          <div className="flex items-center gap-2">
                            <StatusToggle
                              active={p.is_active}
                              busy={busyId === p.id || busyId === "all"}
                              label={p.branch_label || p.warehouse_code}
                              onChange={(next) => void flipOne(p, next)}
                            />
                            <span className="font-medium text-slate-800 dark:text-slate-100">
                              {p.branch_label || "(no name)"}
                            </span>
                            <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs dark:bg-slate-800">
                              {p.warehouse_code || "no code"}
                            </code>
                            <button
                              type="button"
                              className="ml-auto text-slate-400 hover:text-brand-600"
                              onClick={() => setEditing({ id: p.id, form: { ...(p as BondProfileInput) } })}
                              aria-label={`Edit ${p.branch_label || p.warehouse_code}`}
                            >
                              <PencilIcon className="h-4 w-4" />
                            </button>
                          </div>
                          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                            Bond {p.bond_no || "—"}{p.bond_date ? ` · ${p.bond_date}` : ""} · u/s {p.transfer_section || "65"}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Card>
      </div>

      <Modal open={!!editing} onClose={() => setEditing(null)}
             title={editing?.id ? "Edit bonded warehouse" : "Add a bonded warehouse"} maxWidth="max-w-3xl">
        {f && (
          <form onSubmit={(e) => { e.preventDefault(); void save(); }} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <L label="Customer (consignee)">
                <input list="bond-customers" value={f.consignee_key} required
                       onChange={(e) => set("consignee_key", e.target.value)} className={`${FIELD_CLASS} w-full`} />
                <datalist id="bond-customers">
                  {customers.map((c) => <option key={c} value={c} />)}
                </datalist>
              </L>
              <L label="Warehouse code"><input value={f.warehouse_code} onChange={(e) => set("warehouse_code", e.target.value)} className={`${FIELD_CLASS} w-full font-mono`} placeholder="CDL1R036" /></L>
              <L label="Branch name (shown on screen)"><input value={f.branch_label} onChange={(e) => set("branch_label", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="Kancheepuram" /></L>
              <L label="Importer name as printed"><input value={f.importer_name} onChange={(e) => set("importer_name", e.target.value)} className={`${FIELD_CLASS} w-full`} /></L>
              <div className="sm:col-span-2">
                <L label="Importer's ERP branch (BoE first copy fills this pack; several: comma-separated)"><input value={f.erp_branch ?? ""} onChange={(e) => set("erp_branch", e.target.value)} className={`${FIELD_CLASS} w-full font-mono`} placeholder="WH-7" /></L>
              </div>
            </div>
            <L label="Permission sentence on the Space Certificate (who granted it, under which file)">
              <textarea value={f.permission_text} rows={2} onChange={(e) => set("permission_text", e.target.value)} className={`${FIELD_CLASS} w-full`}
                        placeholder="have been accorded permission by the Principal Commissioner of Customs, … vide C.No … dt. …" />
            </L>
            <L label="Warehouse address (form field 2)">
              <textarea value={f.warehouse_address} rows={2} onChange={(e) => set("warehouse_address", e.target.value)} className={`${FIELD_CLASS} w-full`} />
            </L>
            <div className="grid gap-3 sm:grid-cols-3">
              <L label="Licence no"><input value={f.licence_no} onChange={(e) => set("licence_no", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="MOOWR LIC NO 26/2023" /></L>
              <L label="Licence date"><input value={f.licence_date} onChange={(e) => set("licence_date", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="15.09.2023" /></L>
              <L label="IEC no"><input value={f.iec_no} onChange={(e) => set("iec_no", e.target.value)} className={`${FIELD_CLASS} w-full font-mono`} /></L>
              <L label="Bond no"><input value={f.bond_no} onChange={(e) => set("bond_no", e.target.value)} className={`${FIELD_CLASS} w-full font-mono`} /></L>
              <L label="Bond date"><input value={f.bond_date} onChange={(e) => set("bond_date", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="08.09.2026" /></L>
              <L label="Bond year"><input value={f.bond_year} onChange={(e) => set("bond_year", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="2025-2026" /></L>
              <L label="General bond under Sec."><input value={f.bond_section} onChange={(e) => set("bond_section", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="59(2)" /></L>
              <L label="Request line Sec. (Hindi)"><input value={f.request_section} onChange={(e) => set("request_section", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="67" /></L>
              <L label="Footer Sec. (u/s)"><input value={f.transfer_section} onChange={(e) => set("transfer_section", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="65" /></L>
              <L label="CFS where goods lie"><input value={f.cfs_name} onChange={(e) => set("cfs_name", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="DPD" /></L>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <L label="Transit insurance policy"><input value={f.insurance_policy} onChange={(e) => set("insurance_policy", e.target.value)} className={`${FIELD_CLASS} w-full`} /></L>
              <L label="Insurance valid to"><input value={f.insurance_valid_to} onChange={(e) => set("insurance_valid_to", e.target.value)} className={`${FIELD_CLASS} w-full`} /></L>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <L label="Space certificate layout">
                <select value={f.space_cert_style} onChange={(e) => set("space_cert_style", e.target.value)} className={`${FIELD_CLASS} w-full`}>
                  <option value="block">Label / value list (Flextronics style)</option>
                  <option value="table">One-row table with CHA name (Yuzhan style)</option>
                </select>
              </L>
              <L label="CHA name on the certificate"><input value={f.cha_name} onChange={(e) => set("cha_name", e.target.value)} className={`${FIELD_CLASS} w-full`} placeholder="4S LOGISTIC SOLUTIONS PVT LTD" /></L>
            </div>
            <L label="Space certificate addressed to">
              <textarea value={f.space_cert_to} rows={3} onChange={(e) => set("space_cert_to", e.target.value)} className={`${FIELD_CLASS} w-full`}
                        placeholder={"The Dy./ Asst. Commissioner of Customs,\nBond department, Chennai Customs\nNew customs House Chennai-600001."} />
            </L>
            <L label="Importer letterhead footer (printed under the certificate)">
              <textarea value={f.letterhead_footer} rows={2} onChange={(e) => set("letterhead_footer", e.target.value)} className={`${FIELD_CLASS} w-full`} />
            </L>
            <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
              <input type="checkbox" checked={f.letterhead_at_top} onChange={(e) => set("letterhead_at_top", e.target.checked)} />
              Letterhead prints at the TOP of the certificate (Flextronics does; Yuzhan has it at the foot)
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
              <input type="checkbox" checked={f.is_active} onChange={(e) => set("is_active", e.target.checked)} />
              Active
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" className={OUTLINE_BTN} onClick={() => setEditing(null)}>Cancel</button>
              <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
            </div>
          </form>
        )}
      </Modal>
    </AppShell>
  );
}

function L({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">{label}</span>
      {children}
    </label>
  );
}
