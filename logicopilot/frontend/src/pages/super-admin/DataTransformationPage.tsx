import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";
import { Select } from "../../components/ui/Input";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import * as jobsApi from "../../api/jobs";
import * as tenantsApi from "../../api/tenants";
import type { Tenant } from "../../types/tenant";

/** How a template's status reads, and whether its operators can actually run it. */
const STATUS_LOOK: Record<string, { tone: Tone; label: string }> = {
  approved: { tone: "emerald", label: "Approved" },
  ready: { tone: "amber", label: "Ready - needs approval" },
  changes_requested: { tone: "rose", label: "Changes requested" },
};

export function DataTransformationPage() {
  const navigate = useNavigate();
  const [groups, setGroups] = useState<jobsApi.AvailableGroup[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  // "" means every customer. A Super Admin sees them all, and on a platform with a dozen
  // customers the templates of the one being worked on are what matter.
  const [tenantId, setTenantId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([jobsApi.listAvailableGroups(), tenantsApi.listTenants()])
      .then(([g, t]) => {
        setGroups(g);
        setTenants(t);
      })
      .catch(() => setError("Failed to load templates. Is the backend running?"))
      .finally(() => setLoading(false));
  }, []);

  const nameOf = useMemo(
    () => new Map(tenants.map((t) => [t.id, t.name])),
    [tenants],
  );

  // Only customers that actually HAVE a template are offered. A dropdown listing companies
  // that can only ever show an empty page is a list of dead ends.
  const withTemplates = useMemo(() => {
    const ids = new Set(groups.map((g) => g.tenant_id));
    return tenants
      .filter((t) => ids.has(t.id))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [tenants, groups]);

  const shown = useMemo(
    () => (tenantId ? groups.filter((g) => g.tenant_id === tenantId) : groups),
    [groups, tenantId],
  );

  const open = (g: jobsApi.AvailableGroup) => navigate(`/super-admin/data-transformation/${g.id}`);
  const columns: Column<jobsApi.AvailableGroup>[] = [
    { header: "Template", render: (g) => <span className="font-semibold text-ink">{g.name}</span> },
    // Whose template it is: two customers can have similarly named templates.
    { header: "Customer", render: (g) => nameOf.get(g.tenant_id) ?? "-" },
    { header: "Status", render: (g) => <Pill tone={STATUS_LOOK[g.status]?.tone ?? "slate"}>{STATUS_LOOK[g.status]?.label ?? g.status}</Pill> },
    { header: "", className: "text-right", render: (g) => (
      <Button size="sm" variant="secondary" onClick={(e) => { e.stopPropagation(); open(g); }}>Open</Button>
    ) },
  ];

  return (
    <AppShell
      title="Data Transformation"
      subtitle="Review each template's fields and transformations, then approve it for the operators."
    >
      {error && <div className="mb-6"><Alert>{error}</Alert></div>}

      <Card>
        <div className="flex flex-wrap items-end justify-between gap-3 px-5 py-4">
          <div>
            <h2 className="font-semibold text-ink">Templates</h2>
            <p className="mt-0.5 text-sm text-slate-500">{loading ? "Loading…" : `${shown.length} template${shown.length === 1 ? "" : "s"}`}</p>
          </div>
          {withTemplates.length > 0 && (
            <div className="w-64">
              <Select label="Customer" value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
                <option value="">All customers</option>
                {withTemplates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </Select>
            </div>
          )}
        </div>
        {!loading && (
          <DataTable columns={columns} rows={shown} keyFor={(g) => g.id} onRowClick={open}
            emptyMessage={tenantId ? "This customer has no templates yet." : "No templates yet. Finish a \"Customer with Template Creation\" first."} />
        )}
      </Card>
    </AppShell>
  );
}
