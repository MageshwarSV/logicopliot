import { AppShell } from "../../components/AppShell";
import { ExecutiveOverview } from "./ExecutiveOverview";

/** Tenant Admin's landing page: the Executive Dashboard - one view of jobs in the ERP (what used to
 *  be the separate Productivity & Growth page), AI performance, processing time, by branch /
 *  Shipment Type and the month's billing (2026-12-23). The detail pages (accuracy, processing
 *  time, the full ERP job report) stay and are linked from it. */
export function TenantAdminDashboard() {
  return (
    <AppShell title="Executive Dashboard" subtitle="Jobs, AI performance, productivity and billing - one view.">
      <ExecutiveOverview />
    </AppShell>
  );
}
