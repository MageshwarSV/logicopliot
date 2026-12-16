import { useEffect, useState, type FormEvent } from "react";
import axios from "axios";
import { Modal } from "../../components/ui/Modal";
import * as tenantsApi from "../../api/tenants";
import { GST_STATES } from "../../api/saasFinance";
import type { Tenant } from "../../types/tenant";

const field = "mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm shadow-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-brand-500/20";
const label = "block text-sm font-medium text-slate-700 dark:text-slate-200";

/** Super Admin > Tenants > Edit tenant: the name, head office city, and the address and state.
 *  The address and state are the same ones printed on the customer's tax invoice (SaaS Finance
 *  edits them too), so there is only ever one value. Also where the tenant's importer / exporter
 *  master lives: one list for the tenant, or one per template (backend app/core/party_master.py). */
export function EditTenantModal({ tenant, onClose, onSaved }: {
  tenant: Tenant | null; onClose: () => void; onSaved: (t: Tenant) => void;
}) {
  const [name, setName] = useState("");
  const [city, setCity] = useState("");
  const [state, setState] = useState("");
  const [address, setAddress] = useState("");
  const [partyScope, setPartyScope] = useState<"template" | "tenant">("template");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!tenant) return;
    setName(tenant.name);
    setCity(tenant.hq_city ?? "");
    setState(tenant.billing_state_code ?? "");
    setAddress(tenant.billing_address ?? "");
    setPartyScope(tenant.party_master_scope === "tenant" ? "tenant" : "template");
    setError(null);
  }, [tenant]);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!tenant) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await tenantsApi.updateTenant(tenant.id, {
        name: name.trim(), hq_city: city.trim(), billing_state_code: state, billing_address: address.trim(),
        party_master_scope: partyScope,
      });
      onSaved(saved);
    } catch (err) {
      setError(axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={tenant !== null} onClose={onClose} title={`Edit tenant${tenant ? ` · ${tenant.name}` : ""}`} maxWidth="max-w-lg">
      <form className="space-y-4" onSubmit={save}>
        <label className={label}>Tenant name
          <input className={field} required maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <label className={label}>Headquarters city
            <input className={field} maxLength={120} value={city} placeholder="e.g. Chennai" onChange={(e) => setCity(e.target.value)} />
          </label>
          <label className={label}>State
            <select className={field} value={state} onChange={(e) => setState(e.target.value)}>
              <option value="">— choose —</option>
              {GST_STATES.map(([code, n]) => <option key={code} value={code}>{n}</option>)}
            </select>
          </label>
        </div>
        <label className={label}>Address
          <textarea className={`${field} min-h-[88px]`} value={address} placeholder="Door no, street, area, city - PIN"
            onChange={(e) => setAddress(e.target.value)} />
          <span className="mt-1 block text-xs font-normal text-slate-500">The address and state are also printed on this customer&apos;s tax invoice.</span>
        </label>
        <label className={label}>Party &amp; quotation master
          <select className={field} value={partyScope} onChange={(e) => setPartyScope(e.target.value as "template" | "tenant")}>
            <option value="tenant">One list for the whole tenant</option>
            <option value="template">A separate list per template</option>
          </select>
          <span className="mt-1 block text-xs font-normal text-slate-500">
            One list: every template uses the same party list (importers, exporters ... with roles) and the same quotation list. Switching keeps every row; it only changes which list jobs read.
          </span>
        </label>
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose}
            className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">Cancel</button>
          <button type="submit" disabled={busy || !name.trim()}
            className="rounded-xl bg-gradient-to-r from-brand-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:from-brand-700 hover:to-violet-700 disabled:opacity-50">
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
