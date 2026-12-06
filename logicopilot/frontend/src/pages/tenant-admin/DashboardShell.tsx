import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { ArrowRight, Clock, Target, Users } from "lucide-react";
import { DashboardFilterBar, defaultDashboardRange, type DashboardRange } from "../../components/tenant-admin/DashboardFilterBar";
import { useAuth } from "../../auth/useAuth";
import * as tenantsApi from "../../api/tenants";
import type { AccuracyDashboard, ProcessingTimeDashboard, WorkforceDashboard } from "../../api/tenants";

function fmtMinutes(m: number | null | undefined): string {
  if (m == null) return "—";
  if (m < 60) return `${Math.round(m * 10) / 10} mins`;
  const h = Math.floor(m / 60);
  const rem = Math.round(m % 60);
  return `${h}h ${rem}m`;
}

/** The Overview's three summary sections - real numbers for all three, computed in
 *  app/core/dashboard_metrics.py. */
function ExecutiveOverview() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [range, setRange] = useState<DashboardRange>(defaultDashboardRange());
  const [accuracy, setAccuracy] = useState<AccuracyDashboard | null>(null);
  const [processing, setProcessing] = useState<ProcessingTimeDashboard | null>(null);
  const [workforce, setWorkforce] = useState<WorkforceDashboard | null>(null);

  useEffect(() => {
    if (!user?.tenant_id) return;
    const filters = { dateFrom: range.dateFrom, dateTo: range.dateTo, mode: range.mode };
    tenantsApi.getAccuracyDashboard(user.tenant_id, filters).then(setAccuracy).catch(() => setAccuracy(null));
    tenantsApi.getProcessingTimeDashboard(user.tenant_id, filters).then(setProcessing).catch(() => setProcessing(null));
    tenantsApi.getWorkforceDashboard(user.tenant_id, filters).then(setWorkforce).catch(() => setWorkforce(null));
  }, [user?.tenant_id, range.dateFrom, range.dateTo, range.mode]);

  return (
    <div className="mb-8">
      <DashboardFilterBar value={range} onChange={setRange} tenantId={user?.tenant_id ?? ""} />
      <div className="flex flex-col gap-4">
        <MetricRow icon={<Target className="h-6 w-6" />} title="Data Accuracy" tone="emerald"
          headline="AI Data Accuracy" headValue={accuracy?.accuracy_pct != null ? `${accuracy.accuracy_pct}%` : "—"}
          stats={[
            ["Total Completed Jobs", (accuracy?.jobs_completed ?? 0).toLocaleString()],
            ["Documents Processed", (accuracy?.documents_processed ?? 0).toLocaleString()],
            ["Fields Extracted by AI", (accuracy?.fields_extracted_by_ai ?? 0).toLocaleString()],
            ["Fields Manually Edited", (accuracy?.fields_manually_edited ?? 0).toLocaleString()],
          ]}
          onMore={() => navigate("/tenant-admin/dashboard/accuracy")} />
        <MetricRow icon={<Users className="h-6 w-6" />} title="Workforce Productivity" tone="violet"
          headline="Employee Requirement (FTE)" headValue={workforce?.employee_requirement_fte != null ? `${workforce.employee_requirement_fte} FTE` : "—"}
          stats={[
            ["Total Human Review Hours", `${(workforce?.human_review_hours ?? 0).toLocaleString()} hrs`],
            ["Avg. Review Time per Job", fmtMinutes(workforce?.avg_review_minutes_per_job)],
            ["Total Completed Jobs", (workforce?.total_jobs ?? 0).toLocaleString()],
          ]}
          onMore={() => navigate("/tenant-admin/dashboard/workforce")} />
        <MetricRow icon={<Clock className="h-6 w-6" />} title="Job Processing Time" tone="cyan"
          headline="Avg. Total TAT (End-to-End)" headValue={fmtMinutes(processing?.avg_total_tat_minutes)}
          stats={[
            ["Total Completed Jobs", (processing?.total_jobs ?? 0).toLocaleString()],
            ["Avg. Extraction", fmtMinutes(processing?.avg_extraction_minutes)],
            ["Avg. Review", fmtMinutes(processing?.avg_review_minutes)],
            ["Avg. ERP Submission", fmtMinutes(processing?.avg_erp_submission_minutes)],
          ]}
          onMore={() => navigate("/tenant-admin/dashboard/processing-time")} />
      </div>
    </div>
  );
}

const ROW_TONE = {
  emerald: { tile: "bg-emerald-50 text-emerald-600", head: "bg-emerald-50 text-emerald-700" },
  violet: { tile: "bg-violet-50 text-violet-600", head: "bg-violet-50 text-violet-700" },
  cyan: { tile: "bg-cyan-50 text-cyan-600", head: "bg-cyan-50 text-cyan-700" },
} as const;

/** One summary row of the Executive Dashboard: icon + title, the headline number, the supporting
 *  numbers and a link to the full dashboard (design system: Card, tokens, Lucide). */
function MetricRow({ icon, title, tone, headline, headValue, stats, onMore }: {
  icon: React.ReactNode; title: string; tone: keyof typeof ROW_TONE; headline: string; headValue: string;
  stats: [string, string][]; onMore: () => void;
}) {
  const t = ROW_TONE[tone];
  return (
    <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
      <div className="flex items-center gap-3 sm:w-52 sm:shrink-0">
        <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full ${t.tile}`}>{icon}</span>
        <span className="font-semibold text-ink">{title}</span>
      </div>
      <div className={`flex min-w-[150px] flex-col items-start rounded-xl px-4 py-2.5 ${t.head}`}>
        <span className="text-xs font-medium">{headline}</span>
        <span className="text-xl font-bold tabular-nums">{headValue}</span>
      </div>
      <div className={`grid flex-1 gap-4 ${stats.length === 4 ? "grid-cols-2 lg:grid-cols-4" : "grid-cols-3"}`}>
        {stats.map(([l, v]) => (
          <div key={l}><p className="text-xs text-slate-500">{l}</p><p className="font-semibold tabular-nums text-ink">{v}</p></div>
        ))}
      </div>
      <Button variant="secondary" size="sm" onClick={onMore}>See More Details <ArrowRight className="h-4 w-4" /></Button>
    </Card>
  );
}

/** Tenant Admin's landing page - just the Executive Dashboard overview. The old per-role user
 *  counts, mode-filtered job throughput boxes, and this-month billing summary that used to
 *  live below it were removed by request - Users & Access, Jobs and Billing & Usage are each
 *  one click away in the sidebar now, so this page no longer needs to repeat them. */
export function TenantAdminDashboard() {
  return (
    <AppShell title="Executive Dashboard" subtitle="Your organization's jobs, users, and billing, at a glance.">
      <ExecutiveOverview />
    </AppShell>
  );
}
