/** Productivity & Growth (was "ERP Coverage") - Production Support (pick a customer), Tenant Admin
 *  and Manager (their own company). */
import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { SupportFrame } from "../support/supportUi";
import * as api from "../../api/coverage";
import { CoverageReport } from "./CoverageReport";
import { FilterField, FilterSelect } from "../../components/ui/FilterBar";

const SUB = "Every job in the ERP against the jobs Cargora created - by branch, shipment type and client. Read from the ERP every morning and midday.";

/** "Last synced" in the top bar (design: the page's status sits with its title). */
const Synced = ({ text }: { text: string }) => text
  ? <span className="flex items-center gap-1.5 whitespace-nowrap text-sm text-slate-600"><RefreshCw className="h-4 w-4 text-slate-400" />Last synced: {text}</span> : null;

export function SupportCoveragePage() {
  const [tenants, setTenants] = useState<{ id: string; name: string; rows: number }[]>([]);
  const [tenant, setTenant] = useState("");
  const [synced, setSynced] = useState("");
  useEffect(() => { api.getCoverageTenants().then((t) => { setTenants(t); if (t[0]) setTenant(t[0].id); }).catch(() => undefined); }, []);
  return (
    <SupportFrame title="Productivity & Growth" subtitle={SUB} actions={<Synced text={synced} />}>
      <div className="mb-4 flex items-end gap-3">
        <FilterField label="Customer" width="w-64">
          <FilterSelect value={tenant} onChange={(e) => setTenant(e.target.value)} aria-label="Customer">
            {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </FilterSelect>
        </FilterField>
        {tenants.length === 0 && <span className="pb-2 text-sm text-slate-500">No customer has ERP jobs read yet.</span>}
      </div>
      {tenant && <CoverageReport tenantId={tenant} onSynced={setSynced} />}
    </SupportFrame>
  );
}

export function TenantCoveragePage() {
  const [synced, setSynced] = useState("");
  return (
    <AppShell title="Productivity & Growth" subtitle={SUB} actions={<Synced text={synced} />}>
      <CoverageReport onSynced={setSynced} />
    </AppShell>
  );
}
