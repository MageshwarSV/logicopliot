/** Production Support's menu, 10 items -> 4 (18 Dec 2026): Dashboard, Jobs, Tickets,
 *  Reports. Each hub here draws the AppShell and pill tabs; the existing pages are shown inside
 *  as tabs, unchanged (SupportFrame drops their own header there). The tab lives in ?tab=, and
 *  the old addresses (/support/issues, /support/health ...) redirect to their tab. */
import type { ReactNode } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { BarChart3, Briefcase, Monitor } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Tabs } from "../../components/ui/Tabs";
import { SupportCoveragePage } from "../coverage/CoveragePages";
import { SupportActivityPage } from "./SupportActivityPage";
import { SupportCustomersPage } from "./SupportCustomersPage";
import { MailIntakeCard } from "./MailIntakeCard";
import { SupportHealthPage } from "./SupportHealthPage";
import { SupportIssuesPage } from "./SupportIssuesPage";
import { SupportInvoiceChecksPage } from "./SupportInvoiceChecksPage";
import { SupportJobsPage } from "./SupportJobsPage";
import { SupportOverviewPage } from "./SupportOverviewPage";
import { SupportPerformancePage } from "./SupportPerformancePage";
import { SupportUserJobSummaryPage } from "./SupportUserJobSummaryPage";
import { SupportEmbedded } from "./supportUi";

type Tab = { key: string; label: string; page: ReactNode };

function Hub({ title, subtitle, icon, tabs, current }: {
  title: string; subtitle: string; icon: ReactNode; tabs: Tab[]; current: string;
}) {
  const [, setParams] = useSearchParams();
  const tab = tabs.find((t) => t.key === current) ?? tabs[0];
  return (
    <AppShell title={title} subtitle={subtitle} icon={icon}>
      <div className="space-y-5">
        {/* A tab change starts that tab fresh - no filters carried over from another tab. */}
        <Tabs items={tabs.map(({ key, label }) => ({ key, label }))} value={tab.key}
          onChange={(k) => setParams({ tab: k })} />
        <SupportEmbedded.Provider value={true}>
          <div key={tab.key}>{tab.page}</div>
        </SupportEmbedded.Provider>
      </div>
    </AppShell>
  );
}

export function SupportDashboardHub() {
  const [params] = useSearchParams();
  return (
    <Hub title="Production Support" subtitle="Every customer's jobs, mail and systems - what is moving, what failed, what needs action."
      icon={<Monitor className="h-6 w-6" />} current={params.get("tab") ?? "overview"}
      tabs={[
        { key: "overview", label: "Overview", page: <SupportOverviewPage /> },
        { key: "health", label: "Application Health", page: <SupportHealthPage /> },
        { key: "mail", label: "Mail intake", page: <MailIntakeCard /> },
      ]} />
  );
}

export function SupportJobsHub() {
  const [params] = useSearchParams();
  // A link from the Dashboard (?view=failed, ?stage=..., ?customer=...) opens All jobs with
  // that filter; ?view=duplicates opens the Duplicates tab; a bare /support/jobs opens the
  // failed / delayed list - the daily work.
  const view = params.get("view");
  const current = params.get("tab")
    ?? (view === "duplicates" ? "duplicates" : (view || params.get("stage") || params.get("customer") || params.get("period")) ? "all" : "attention");
  return (
    <Hub title="Jobs" subtitle="Failed and delayed jobs with Retry, every customer's jobs, duplicates and invoice checks."
      icon={<Briefcase className="h-6 w-6" />} current={current}
      tabs={[
        { key: "attention", label: "Needs attention", page: <SupportIssuesPage /> },
        { key: "all", label: "All jobs", page: <SupportJobsPage /> },
        { key: "duplicates", label: "Duplicates", page: <DuplicatesTab /> },
        { key: "invoice-checks", label: "Invoice checks", page: <SupportInvoiceChecksPage /> },
      ]} />
  );
}

/** Job Monitoring opened on its Duplicate jobs view (it reads ?view= on start). */
function DuplicatesTab() {
  const [params] = useSearchParams();
  if (params.get("view") !== "duplicates") {
    const next = new URLSearchParams(params);
    next.set("tab", "duplicates");
    next.set("view", "duplicates");
    return <Navigate to={`/support/jobs?${next.toString()}`} replace />;
  }
  return <SupportJobsPage />;
}

export function SupportReportsHub() {
  const [params] = useSearchParams();
  return (
    <Hub title="Reports" subtitle="Customers, processing time, users, growth and the support log."
      icon={<BarChart3 className="h-6 w-6" />} current={params.get("tab") ?? "customers"}
      tabs={[
        { key: "customers", label: "Customers", page: <SupportCustomersPage /> },
        { key: "performance", label: "Performance", page: <SupportPerformancePage /> },
        { key: "users", label: "Users", page: <SupportUserJobSummaryPage /> },
        { key: "growth", label: "Productivity & Growth", page: <SupportCoveragePage /> },
        { key: "log", label: "Support log", page: <SupportActivityPage /> },
      ]} />
  );
}

/** An old menu address -> its tab, keeping any query (e.g. ?period=7d). */
export function SupportRedirect({ to, tab }: { to: string; tab: string }) {
  const { search } = useLocation();
  const next = new URLSearchParams(search);
  next.set("tab", tab);
  return <Navigate to={`${to}?${next.toString()}`} replace />;
}
