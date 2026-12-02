/** Production Support -> User Job Summary (2026-12-03): the Tenant Admin report, across
 *  customers - pick one customer, or see all of them with each user's customer. Read-only. */
import { AppShell } from "../../components/AppShell";
import { ChartBarIcon } from "../../components/ui/icons";
import * as reportsApi from "../../api/reports";
import { UserJobSummaryReport } from "../tenant-admin/UserJobSummaryPage";

export function SupportUserJobSummaryPage() {
  return (
    <AppShell title="User Job Summary" icon={<ChartBarIcon className="h-6 w-6" />}
      subtitle="User-wise job progress for each customer, by operation, branch and period.">
      <UserJobSummaryReport load={reportsApi.getSupportUserJobSummary} download={reportsApi.downloadSupportUserJobSummary} withCustomer />
    </AppShell>
  );
}
