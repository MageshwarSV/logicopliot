/** Productivity & Growth (was "ERP Coverage") - Production Support (pick a customer), Tenant Admin
 *  and Manager (their own company). */
import { useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import * as api from "../../api/coverage";
import { CoverageReport } from "./CoverageReport";

const SUB = "Every job in the ERP against the jobs Cargora created - by branch, shipment type and client. Read from the ERP every morning and midday.";

export function SupportCoveragePage() {
  const [tenants, setTenants] = useState<{ id: string; name: string; rows: number }[]>([]);
  const [tenant, setTenant] = useState("");
  useEffect(() => { api.getCoverageTenants().then((t) => { setTenants(t); if (t[0]) setTenant(t[0].id); }).catch(() => undefined); }, []);
  return (
    <AppShell title="Productivity & Growth" subtitle={SUB}>
      <div className="mb-4 flex items-center gap-2 text-sm">
        <span className="font-semibold">Customer</span>
        <select value={tenant} onChange={(e) => setTenant(e.target.value)} aria-label="Customer"
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900">
          {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        {tenants.length === 0 && <span className="text-slate-500">No customer has ERP jobs read yet.</span>}
      </div>
      {tenant && <CoverageReport tenantId={tenant} />}
    </AppShell>
  );
}

export function TenantCoveragePage() {
  return (
    <AppShell title="Productivity & Growth" subtitle={SUB}>
      <CoverageReport />
    </AppShell>
  );
}
