import { useEffect, useRef, useState, type ReactNode, type SVGProps } from "react";
import { SKILL_STUDIO_ENABLED } from "../features/skillStudio";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/useAuth";
import { RoleBadge } from "./ui/Badge";
import { superAdminFeatures, SUPER_ADMIN_FEATURE_GROUPS } from "../features/registry";
import * as jobsApi from "../api/jobs";
import * as duplicateEmailsApi from "../api/duplicateEmails";
import * as exbondJobsApi from "../api/exbondJobs";
import * as printingApi from "../api/printing";
import { listDue } from "../api/expenses";
import * as waApi from "../api/biWhatsapp";
import * as mySkillsApi from "../api/mySkills";
import { mayUseInbox } from "../api/supportWhatsapp";
import { NotificationBell } from "./NotificationBell";
import { WhatsNew } from "./WhatsNew";
import { UpdateNotice } from "./UpdateNotice";
import { ErpBranchButton } from "./ErpBranchButton";
import { SystemAlertBanner } from "./SystemAlertBanner";
import { ChangePasswordModal } from "./ChangePasswordModal";
import { Avatar } from "./ui/Avatar";
import {
  LayersIcon, DocumentIcon, CreditCardIcon, UsersIcon, DatabaseIcon, GearIcon,
  BriefcaseIcon, ChartBarIcon, ChevronDownIcon, BuildingIcon,
  CheckBadgeIcon, CodeIcon, UserIcon, LockIcon, LogoutIcon,
} from "./ui/icons";
import { BrandLogo } from "./BrandLogo";
import { Archive, Brain, ClipboardList, Combine, Layers, LayoutDashboard, MailCheck, MessageCircle, PanelLeftClose, PanelLeftOpen, Presentation, Send, Ship, UserCheck, Wallet, Warehouse } from "lucide-react";
import * as trackingApi from "../modules/tracking/api";
import { PORTAL_DEFAULT, PORTAL_LABEL, portalFor, shade, usePortalThemes, type Portal } from "../utils/portal";
import { pollWhileVisible } from "../utils/visiblePoll";


function initials(name: string): string {
  return name
    .split(" ")
    .map((part) => part[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
}

const NAV_ACTIVE =
  "flex items-center gap-2 rounded-lg bg-brand-50 px-3 py-2 text-sm font-medium text-brand-700 dark:bg-brand-500/10 dark:text-brand-300";
const NAV_INACTIVE =
  "flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-50";

// One icon per Jobs-list screen, each kept at its own fixed accent colour regardless of
// whether that row is the active one (NAV_ACTIVE/INACTIVE only ever change the row's
// background/text, never these) - a plain page for New, amber document-with-warning for
// Missing Documents, a red warning triangle for ERP Failed, a blue upload for ERP Submitted,
// a green check for ERP Verified.
function NewJobsIcon() {
  return (
    <svg className="h-4 w-4 shrink-0 text-slate-400 dark:text-slate-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M7 3h7l5 5v12a1 1 0 01-1 1H7a1 1 0 01-1-1V4a1 1 0 011-1z" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M14 3v5h5" />
    </svg>
  );
}

function MissingDocumentsIcon() {
  return (
    <svg className="h-4 w-4 shrink-0 text-amber-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M7 3h7l5 5v12a1 1 0 01-1 1H7a1 1 0 01-1-1V4a1 1 0 011-1z" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M14 3v5h5" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M12 11v3" />
      <circle cx="12" cy="16.5" r="0.75" fill="currentColor" stroke="none" />
    </svg>
  );
}

// Two stacked envelopes: the same mail, arriving twice.
function DuplicateEmailsIcon() {
  return (
    <svg className="h-4 w-4 shrink-0 text-amber-600" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <rect x="2" y="7" width="14" height="10" rx="1.5" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M2.5 8l6.5 4.5L15.5 8" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M18 9h3a1 1 0 011 1v7a1 1 0 01-1 1h-9" />
    </svg>
  );
}

function ErpFailedIcon() {
  return (
    <svg className="h-4 w-4 shrink-0 text-rose-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v4m0 4h.01M10.29 3.86L1.9 18.4a1 1 0 00.87 1.6h18.46a1 1 0 00.87-1.6L13.71 3.86a1 1 0 00-1.72 0z" />
    </svg>
  );
}

function ErpSubmittedIcon() {
  return (
    <svg className="h-4 w-4 shrink-0 text-blue-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M4.5 20h15" />
    </svg>
  );
}

function CountBadge({ count, cls }: { count: number; cls: string }) {
  return (
    <span className={`ml-auto inline-flex min-w-[1.375rem] shrink-0 items-center justify-center rounded-full px-1.5 py-0.5 text-[11px] font-semibold leading-none ${cls}`}>
      {count}
    </span>
  );
}

export function AppShell({
  title,
  icon,
  subtitle,
  actions,
  sidebar,
  menu,
  portal: portalOverride,
  portalLabel,
  children,
  categoryCountFilters,
  bare = false,
}: {
  title: string;
  /** Optional tile shown left of the title (e.g. ERP Master Data's database icon). */
  icon?: ReactNode;
  /** ReactNode, not string: the job header puts an icon beside the words. */
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** Extra navigation for the page you are on, shown in the REAL left rail under the app's
   *  own links — the job's stages, for instance. A page-specific list floating in the content
   *  area beside a sidebar reads as a second, competing navigation; there should be one. */
  sidebar?: ReactNode;
  /** A module's own menu (Knowledge Hub, Skill Studio, customer Skills) in place of the role
   *  menu, in the same coloured sidebar - style it with components/sideNav.ts. */
  menu?: ReactNode;
  /** The portal whose colour the sidebar takes, when not the role's own (e.g. "product"). */
  portal?: Portal;
  /** The pill under the logo, when not the portal's name (e.g. "Knowledge Hub"). */
  portalLabel?: string;
  children?: ReactNode;
  /** The Jobs list's OWN currently-applied filters (JobsPage.tsx) - passed down so the five
   *  sidebar badges below count exactly the same filtered population the list itself is
   *  showing, instead of a flat unfiltered total that could disagree with it (found live: a
   *  badge read 7 while its own filtered list, "Last 7 days" + assigned to "malar", showed 1).
   *  undefined on every other page, which keeps counting everything, unchanged. */
  categoryCountFilters?: jobsApi.JobCategoryCountFilters;
  /** The page alone: no menu, no bell or app buttons (Job Buddy's window over the ERP). */
  bare?: boolean;
}) {
  const { user, logout } = useAuth();
  const location = useLocation();
  // The page you are actually on is what should be lit up — a nav rail that always shows
  // "Dashboard" as current, even while you are looking at Jobs, is worse than no highlight
  // at all, because it actively tells you the wrong thing.
  const navClass = (path: string) => (location.pathname === path ? navA : navI);

  // The Jobs list's four screens - New Jobs (Pre-Alert through anything short of the ERP
  // submission actually running), Missing Documents (a mandatory document hasn't arrived yet -
  // see outer_status "Missing Documents"), ERP Failed Jobs (status or gk2_status "failed"),
  // ERP Submitted Jobs (the AI/ERP automation went through, automated or direct - no separate
  // "verified" state any more, that screen was removed 2026-11-10 by explicit request since a
  // submitted entry counts the same whether or not it has also been verified). Every role
  // that sees a plain Jobs link gets all four - see Job.category/_category_condition in
  // api/v1/jobs.py; applies identically whether the tenant/mode requires GK2 review or not.
  const JOB_CATEGORIES: {
    key: "new" | "missing" | "failed" | "submitted";
    label: string;
    icon: () => ReactNode;
    badgeCls: string;
  }[] = [
    { key: "new", label: "New Jobs", icon: NewJobsIcon,
      badgeCls: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300" },
    { key: "missing", label: "Missing Documents", icon: MissingDocumentsIcon,
      badgeCls: "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300" },
    { key: "failed", label: "ERP Failed Jobs", icon: ErpFailedIcon,
      badgeCls: "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300" },
    { key: "submitted", label: "ERP Submitted Jobs", icon: ErpSubmittedIcon,
      badgeCls: "bg-blue-50 text-blue-700 dark:bg-blue-500/10 dark:text-blue-300" },
  ];
  const activeJobCategory = location.pathname === "/jobs"
    ? new URLSearchParams(location.search).get("category")
    : null;

  // Live badge counts for the five links above - fetched once a role that actually shows them
  // logs in, then refreshed every 30s (same interval the operator dashboard's own live counts
  // already poll at) so a job moving between screens updates the sidebar without a reload. Also
  // refetched the moment any of the Jobs list's OWN filters change (categoryCountFilters, from
  // JobsPage.tsx) - destructured into individual primitive deps rather than depending on the
  // object itself, which JobsPage passes as a new reference every render and would otherwise
  // refetch on every keystroke-unrelated re-render too.
  const showsJobCategories =
    user != null && ["operator", "admin", "gk2", "manager", "tenant_admin"].includes(user.role);
  const [categoryCounts, setCategoryCounts] = useState<jobsApi.JobCategoryCounts | null>(null);
  // Pre-alerts held because their BL already came in. Its own fetch rather than another
  // field on the job counts: these are NOT jobs - they were deliberately never created -
  // and the counts endpoint only knows about rows in the jobs table.
  const [duplicateCount, setDuplicateCount] = useState<number | null>(null);
  // Ex-Bond Jobs, under Duplicate Jobs: only for a person the Super Admin switched on
  // (user.exbond_access). Badge = their Ex-Bond mails with a BOE that failed or needs checking.
  const showsExbond = showsJobCategories && !!user?.exbond_access;
  const [exbondCount, setExbondCount] = useState<number | null>(null);
  const ccfDateFrom = categoryCountFilters?.dateFrom;
  const ccfDateTo = categoryCountFilters?.dateTo;
  const ccfAssignedTo = categoryCountFilters?.assignedTo;
  const ccfCustomer = categoryCountFilters?.customer;
  const ccfStatus = categoryCountFilters?.status;
  const ccfShipmentType = categoryCountFilters?.shipmentType;
  const ccfErpBranch = categoryCountFilters?.erpBranch;
  useEffect(() => {
    if (!showsJobCategories) return;
    let alive = true;
    const load = () => {
      jobsApi.getJobCategoryCounts({
        dateFrom: ccfDateFrom, dateTo: ccfDateTo, assignedTo: ccfAssignedTo,
        customer: ccfCustomer, status: ccfStatus, shipmentType: ccfShipmentType, erpBranch: ccfErpBranch,
      }).then((c) => { if (alive) setCategoryCounts(c); }).catch(() => {});
    };
    load();
    const stop = pollWhileVisible(load, 30000);
    return () => { alive = false; stop(); };
  }, [showsJobCategories, ccfDateFrom, ccfDateTo, ccfAssignedTo, ccfCustomer, ccfStatus, ccfShipmentType, ccfErpBranch]);

  // Support WhatsApp inbox: in the menu of the one login it belongs to (the server decides).
  const [inbox, setInbox] = useState(false);
  useEffect(() => {
    if (user?.role !== "support") return;
    let on = true;
    mayUseInbox(user.id).then((ok) => { if (on) setInbox(ok); });
    return () => { on = false; };
  }, [user?.id, user?.role]);

  // "Fix now · Failed jobs (n)" in the top bar: the logged-in user's OWN ERP-failed jobs (the
  // ones assigned to them - same rule as the Jobs list's "Assigned To" filter), all dates, so a
  // failure is never missed whatever screen they are on. Not other people's failures.
  const [myFailed, setMyFailed] = useState(0);
  const myName = user?.full_name ?? "";
  useEffect(() => {
    if (!showsJobCategories || !myName) return;
    let alive = true;
    const load = () => {
      jobsApi.getJobCategoryCounts({ assignedTo: myName })
        .then((c) => { if (alive) setMyFailed(c.failed ?? 0); })
        .catch(() => {});
    };
    load();
    const stop = pollWhileVisible(load, 30000);
    return () => { alive = false; stop(); };
  }, [showsJobCategories, myName]);

  // Held pre-alerts. Deliberately unfiltered by the Jobs list's own filters, unlike the
  // counts above: these are not jobs, so a date or customer filter meant for the jobs table
  // has nothing to say about them, and a badge that went to zero because of a filter
  // elsewhere would read as "nothing to decide" when there is.
  useEffect(() => {
    if (!showsJobCategories) return;
    let alive = true;
    const load = () => {
      duplicateEmailsApi.countDuplicateEmails()
        .then((n) => { if (alive) setDuplicateCount(n); })
        .catch(() => {});
    };
    load();
    const stop = pollWhileVisible(load, 30000);
    return () => { alive = false; stop(); };
  }, [showsJobCategories]);

  useEffect(() => {
    if (!showsExbond) return;
    let alive = true;
    const load = () => {
      exbondJobsApi.exbondAttentionCount()
        .then((n) => { if (alive) setExbondCount(n); })
        .catch(() => {});
    };
    load();
    const stop = pollWhileVisible(load, 30000);
    return () => { alive = false; stop(); };
  }, [showsExbond]);

  // BI Snapshots (was WhatsApp Reports): the Tenant Admin's link only once the SaaS Admin has allowed it.
  const [waAllowed, setWaAllowed] = useState(false);
  useEffect(() => {
    if (user?.role !== "tenant_admin") return;
    let alive = true;
    waApi.getSettings().then((s) => { if (alive) setWaAllowed(s.allowed); }).catch(() => {});
    return () => { alive = false; };
  }, [user?.role]);

  // Container Tracking: the link only once the SaaS Admin has switched it on for the customer.
  const [trackingOn, setTrackingOn] = useState(false);
  useEffect(() => {
    if (user?.role !== "tenant_admin" && user?.role !== "manager" && user?.role !== "operator") return;
    let alive = true;
    trackingApi.getStatus().then((s) => { if (alive) setTrackingOn(s.enabled); }).catch(() => {});
    return () => { alive = false; };
  }, [user?.role]);

  // Office printing: the Tenant Admin's "Printers" link only once the SaaS Admin has allowed it.
  const [printingAllowed, setPrintingAllowed] = useState(false);
  const [printingProblems, setPrintingProblems] = useState(0);
  useEffect(() => {
    if (user?.role !== "tenant_admin") return;
    let alive = true;
    printingApi.getSettings().then((s) => {
      if (!alive) return;
      setPrintingAllowed(s.allowed);
      if (s.allowed) {
        printingApi.getOverview().then((ov) => alive && setPrintingProblems(
          ov.agents.filter((x) => x.problem).length + ov.failed_today)).catch(() => {});
      }
    }).catch(() => {});
    return () => { alive = false; };
  }, [user?.role]);

  // Finance: how many payments are late or due within 7 days (Payment Reminders).
  const [paymentsDue, setPaymentsDue] = useState(0);
  useEffect(() => {
    if (user?.role !== "saas_finance") return;
    let alive = true;
    listDue().then((d) => alive && setPaymentsDue(d.rows.filter((r) => ["overdue", "today", "week"].includes(r.when)).length)).catch(() => {});
    return () => { alive = false; };
  }, [user?.role, location.pathname]);

  // Skills: the Tenant Admin's / Manager's "Skills" link only once the Cargora team has allowed it (My Skills).
  // Not for operators (GK1 / GK2) - 2026-12-08: Skills is for the Tenant Admin, Manager and SaaS Admin only.
  const [mySkills, setMySkills] = useState<{ allowed: boolean; to_check: number; news: number; checklist?: boolean }>({ allowed: false, to_check: 0, news: 0 });
  useEffect(() => {
    if (!["tenant_admin", "manager"].includes(user?.role || "")) return;
    let alive = true;
    mySkillsApi.getMySkillsAllowed().then((s) => alive && setMySkills(s)).catch(() => {});
    return () => { alive = false; };
  }, [user?.role, location.pathname]);

  // The jobs workspace tab (opened from Jobs / "Work as Operator"): an operator's menu, not the admin one.
  const tenantJobsWorkspace =
    (user?.role === "tenant_admin" || user?.role === "manager") &&
    (location.pathname === "/jobs" || location.pathname === "/duplicate-jobs");

  const totalJobsCount = categoryCounts
    ? Object.values(categoryCounts).reduce((a, b) => a + b, 0)
    : null;

  // Skills (My Skills): shown once the Cargora team has switched it on for the company - or Skills from
  // Checklists (its own switch), which lives inside Skills since 13 Dec 2026.
  // Settings, below Workspace (operators, and the jobs tab of a Tenant Admin / Manager): the
  // company's Combined Description formats in one list (14 Dec 2026).
  function settingsGroup() {
    return (
      <div className="mt-8">
        <h3 className={groupHead}>Settings</h3>
        <div className="mt-2 space-y-1">
          <Link to="/combined-descriptions" className={navClass("/combined-descriptions")}>
            <Combine className="h-4 w-4 shrink-0" />
            <span className="min-w-0 flex-1 truncate">Combined Descriptions</span>
          </Link>
          {["operator", "manager", "tenant_admin"].includes(user?.role || "") && (
            <Link to="/fixed-value-skills" className={navClass("/fixed-value-skills")}>
              <Layers className="h-4 w-4 shrink-0" />
              <span className="min-w-0 flex-1 truncate">Fixed value skills</span>
            </Link>
          )}
        </div>
      </div>
    );
  }

  function skillsLink() {
    if (!mySkills.allowed && !mySkills.checklist) return null;
    return (
      <Link to="/my-skills" target="_blank" rel="noopener" title="Opens Skills in a new tab" className={navClass("/my-skills")}>
        <CheckBadgeIcon /> <span className="min-w-0 flex-1 truncate">Skills <span className="text-[10px] opacity-60">↗</span></span>
        {mySkills.to_check + mySkills.news > 0 && (
          <span title={`${mySkills.to_check} waiting for you · ${mySkills.news} new decision${mySkills.news === 1 ? "" : "s"}`}
            className="rounded-full bg-violet-600 px-1.5 text-[10px] font-bold text-white">{mySkills.to_check + mySkills.news}</span>
        )}
      </Link>
    );
  }

  function jobCategoryLinks() {
    const links = JOB_CATEGORIES.map(({ key, label, icon: Icon, badgeCls }) => (
      <Link
        key={key}
        to={`/jobs?category=${key}`}
        className={activeJobCategory === key ? navA : navI}
      >
        <Icon />
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {categoryCounts && <CountBadge count={categoryCounts[key]} cls={badgeCls} />}
      </Link>
    ));
    // Last in the list, after ERP Submitted Jobs (by request): emails held back as duplicates,
    // not jobs yet.
    links.push((
      <Link
        key="duplicates"
        to="/duplicate-jobs"
        className={location.pathname === "/duplicate-jobs" ? navA : navI}
      >
        <DuplicateEmailsIcon />
        <span className="min-w-0 flex-1 truncate">Duplicate Jobs</span>
        {duplicateCount !== null && (
          <CountBadge
            count={duplicateCount}
            cls="bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300"
          />
        )}
      </Link>
    ));
    if (showsExbond) {
      links.push((
        <Link
          key="exbond"
          to="/exbond-jobs"
          className={location.pathname === "/exbond-jobs" ? navA : navI}
        >
          <Warehouse className="h-4 w-4 shrink-0 text-cyan-500" />
          <span className="min-w-0 flex-1 truncate">Ex-Bond Jobs</span>
          {exbondCount !== null && exbondCount > 0 && (
            <CountBadge count={exbondCount} cls="bg-rose-50 text-rose-700" />
          )}
        </Link>
      ));
    }
    return links;
  }
  const dashboardPath =
    user?.role === "super_admin"
      ? "/super-admin"
      : user?.role === "tenant_admin"
        ? "/tenant-admin"
        : user?.role === "manager"
          ? "/tenant-admin/coverage"
          : user?.role === "saas_finance"
            ? "/saas-finance"
            : user?.role === "support"
              ? "/support"
            : user?.role === "sales"
              ? "/sales"
            : user?.role === "developer"
              ? "/support/items"
            : user?.role === "admin" || user?.role === "gk2"
              ? "/jobs"
              : "/operator";

  // Design system Step 3 (2026-12-06): every portal has the same coloured sidebar; only its colour
  // (set by the SaaS Admin, utils/portal.ts) and the portal name differ. A page with its own rail
  // (the job screen) keeps the light rail. `saDark` keeps the Super Admin's breadcrumb.
  const saDark = user?.role === "super_admin" && !sidebar;
  const dark = !sidebar;
  const portal = portalOverride ?? portalFor(user?.role, tenantJobsWorkspace);
  const portalColour = usePortalThemes()[portal] ?? PORTAL_DEFAULT[portal];
  const navA = dark
    ? "flex items-center gap-2 rounded-xl px-3 py-2.5 text-sm font-semibold bg-white/20 text-white shadow-sm"
    : NAV_ACTIVE;
  const navI = dark
    ? "flex items-center gap-2 rounded-xl px-3 py-2.5 text-sm font-medium text-white/85 hover:bg-white/10 hover:text-white"
    : NAV_INACTIVE;
  const groupHead = dark
    ? "px-3 text-xs font-semibold uppercase tracking-wider text-white/60"
    : "px-3 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400";
  // Below lg the dark sidebar is a drawer (the ☰ button in the header), so a phone or tablet gets
  // the whole width for the page. Closes on every navigation.
  const [drawer, setDrawer] = useState(false);
  useEffect(() => { setDrawer(false); }, [location.pathname]);
  // Desktop menu like VS Code (2026-12-06): drag its edge to resize, collapse to an icon rail
  // (button or Ctrl/Cmd+B) - hovering the rail opens the full menu over the page. Remembered per
  // browser. Below lg it stays the drawer.
  const sb = useSidebarSize();
  const isDesk = useMedia("(min-width: 1024px)");
  const [peek, setPeek] = useState(false);
  const compact = dark && isDesk && sb.mini && !peek;
  const asideW = compact ? SB_RAIL : sb.w;
  const crumb = saDark ? superAdminFeatures.find((f) => location.pathname === f.path || location.pathname.startsWith(f.path + "/")) : undefined;

  if (bare) {
    return (
      <div className="h-svh overflow-y-auto bg-slate-50 dark:bg-slate-950">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/95">
          <div className="min-w-0">
            <h1 className="text-lg font-semibold tracking-tight text-slate-900 dark:text-slate-50">{title}</h1>
            {subtitle && <div className="text-sm text-slate-500 dark:text-slate-400">{subtitle}</div>}
          </div>
          {actions}
        </header>
        <main className="p-4">{children}</main>
      </div>
    );
  }

  return (
    <div className="flex h-svh overflow-hidden bg-slate-50 dark:bg-slate-950">
      {dark && drawer && (
        <div className="fixed inset-0 z-40 bg-slate-950/50 lg:hidden" onClick={() => setDrawer(false)} aria-hidden />
      )}
      {dark && (
        <div aria-hidden className={`hidden shrink-0 lg:block ${sb.dragging ? "" : "transition-[width] duration-200"}`}
          style={{ width: sb.mini ? SB_RAIL : sb.w }} />
      )}
      <aside className={dark
        ? `fixed inset-y-0 left-0 z-50 flex h-svh w-64 shrink-0 flex-col overflow-hidden text-white lg:w-[var(--sb-w)] lg:z-40 lg:translate-x-0 ${sb.dragging ? "" : "transition-[transform,width] duration-200"} ${drawer ? "translate-x-0 shadow-2xl" : "-translate-x-full"} ${compact ? "sb-mini" : ""} ${isDesk && sb.mini && peek ? "shadow-2xl" : ""}`
        : "flex h-svh w-64 shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"}
        onMouseEnter={dark && isDesk && sb.mini ? () => setPeek(true) : undefined}
        onMouseLeave={dark && isDesk && sb.mini ? () => setPeek(false) : undefined}
        style={dark ? { background: `linear-gradient(180deg, ${shade(portalColour, 0.08)} 0%, ${portalColour} 45%, ${shade(portalColour, -0.25)} 100%)`,
                        ["--sb-w" as string]: `${asideW}px` } : undefined}>
        {dark && !sb.mini && (
          <div onPointerDown={sb.startDrag} onDoubleClick={sb.reset} title="Drag to resize - double-click to reset"
            className="absolute inset-y-0 right-0 z-10 hidden w-1.5 cursor-col-resize transition-colors hover:bg-white/30 lg:block" />
        )}
        {dark && (
          <button type="button" onClick={() => { sb.toggle(); setPeek(false); }}
            title={sb.mini ? "Keep the menu open (Ctrl+B)" : "Collapse the menu (Ctrl+B)"}
            aria-label={sb.mini ? "Keep the menu open" : "Collapse the menu"}
            className="sb-hide absolute right-3 top-4 z-10 hidden h-8 w-8 items-center justify-center rounded-lg text-white/70 hover:bg-white/10 hover:text-white lg:flex">
            {sb.mini ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        )}
        {dark && (
          <svg className="pointer-events-none absolute bottom-0 left-0 h-48 w-full opacity-40" viewBox="0 0 256 190" preserveAspectRatio="none" aria-hidden>
            <path d="M0 120c50-30 110-20 160-50 40-24 70-60 96-70v190H0z" fill="url(#saw)" />
            <defs><linearGradient id="saw" x1="0" y1="190" x2="256" y2="0" gradientUnits="userSpaceOnUse"><stop stopColor="#ffffff" stopOpacity=".02" /><stop offset="1" stopColor="#ffffff" stopOpacity=".28" /></linearGradient></defs>
          </svg>
        )}
        <div className={`relative pb-2 pt-4 ${compact ? "px-[17px]" : "px-5"}`}>
          <BrandLogo dark={dark} size={dark ? 28 : 38} />
          {dark && (
            <span className="sb-hide mt-3 inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white ring-1 ring-white/20">
              {portalLabel ?? PORTAL_LABEL[portal]}
            </span>
          )}
        </div>

        <nav className={`relative flex-1 overflow-y-auto px-3 py-4 ${dark ? "sa-dark-scroll" : ""}`}>
          {/* A page with its own rail REPLACES the app links rather than adding to them.
              Inside a job the seven stages are the navigation; leaving Dashboard and Jobs
              above them gave two lists doing different jobs in one column, and the way back
              out is the "← All jobs" link at the top of the page itself. */}
          {sidebar ?? menu ?? (
            <>
          {user?.role !== "manager" && !tenantJobsWorkspace && (
          <Link to={dashboardPath} className={dark
            ? `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold transition ${location.pathname === dashboardPath ? "bg-white/20 text-white shadow-sm" : "text-white/85 hover:bg-white/10 hover:text-white"}`
            : navClass(dashboardPath)}>
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
            </svg>
            Dashboard
          </Link>
          )}

          {/* Tenant Admin: Executive Dashboard, then Productivity & Growth and Live Job Monitoring
              (2026-12-23). A Manager has no Dashboard: Productivity & Growth is its first item. */}
          {/* Tenant Admin: folded into the Executive Dashboard (2026-12-23) - the page stays for Managers. */}
          {user?.role === "manager" && !tenantJobsWorkspace && (
            <Link to="/tenant-admin/coverage" className={navClass("/tenant-admin/coverage")}>
              <ChartBarIcon className="h-4 w-4 shrink-0" />
              Productivity &amp; Growth
            </Link>
          )}
          {trackingOn && !tenantJobsWorkspace && user?.role !== "operator" && (
            <Link to="/tracking" className={navClass("/tracking")}>
              <Ship className="h-4 w-4 shrink-0" />
              <span className="min-w-0 flex-1 truncate">Container Tracking</span>
            </Link>
          )}

          {/* Live Job Monitoring (/tenant-admin/live) is no longer in the menu (2026-12-23) - the page stays. */}

          {user?.role === "super_admin" && <SuperAdminNav pathname={location.pathname} dark={dark} />}

          {/* A Tenant Admin's "Jobs" opens in its own tab, and there the jobs screens look
              exactly like an operator's: the Workspace list (New Jobs, Missing Documents, ERP
              Failed, ERP Submitted, Duplicate Jobs) instead of the whole admin menu - so new
              and submitted jobs are one click apart, as they are for the people doing the work. */}
          {tenantJobsWorkspace && (
            <div className="mt-4">
              {/* The jobs workspace tab shows an operator's menu; this goes back to the person's own. */}
              <Link to={dashboardPath}
                className={`mb-6 flex items-center justify-center gap-2 rounded-xl border px-3 py-2.5 text-sm font-semibold transition ${dark
                  ? "border-white/20 bg-white/10 text-white hover:bg-white/20"
                  : "border-brand-200 bg-brand-50 text-brand-700 hover:bg-brand-100 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-300"}`}>
                <span aria-hidden>←</span> {user?.role === "manager" ? "Back to Manager menu" : "Back to Tenant Admin menu"}
              </Link>
              <h3 className={groupHead}>Workspace</h3>
              <div className="mt-2 space-y-1">
                {jobCategoryLinks()}
              </div>
              {settingsGroup()}
            </div>
          )}

          {user?.role === "tenant_admin" && !tenantJobsWorkspace && (
            <TenantAdminNav pathname={location.pathname} dark={dark} groups={[
              { id: "jobs", title: "Jobs & Work", Icon: BriefcaseIcon, items: [
                { label: "Jobs", href: "/jobs?category=new", newTab: true,
                  badge: totalJobsCount ?? undefined, badgeTone: "count" },
                ...((mySkills.allowed || mySkills.checklist) ? [{ label: "Skills", to: "/my-skills", newTab: true,
                  badge: mySkills.to_check + mySkills.news || undefined, badgeTone: "news" as const }] : []),
                // Not in the menu (2026-12-23, no Tenant Admin uses them) - the pages stay:
                // Job Owners /tenant-admin/job-owners, Checklist Approval /tenant-admin/checklist-approval,
                // Reports: Activity & Billing /tenant-admin/reports, User Job Summary /tenant-admin/reports/user-jobs.
              ] },
              { id: "sending", title: "Sending & Printing", Icon: Send, items: [
                { label: "Daily Status Report", to: "/tenant-admin/dsr" },
                { label: "OOC / LEO", to: "/tenant-admin/ooc-forwarding" },
                ...(waAllowed ? [{ label: "BI Snapshots", to: "/tenant-admin/whatsapp-reports" }] : []),
                ...(printingAllowed ? [{ label: "Printers", to: "/tenant-admin/printers",
                  badge: printingProblems || undefined, badgeTone: "alert" as const }] : []),
              ] },
              { id: "master-data", title: "Master Data", Icon: DatabaseIcon, items: [
                { heading: "Parties", label: "Party Master", to: "/tenant-admin/master-data/importer" },
                { label: "Customer Master", to: "/tenant-admin/master-data/quotation" },
                { heading: "Products & CTH", label: "Product Master", to: "/tenant-admin/master-data/product-master" },
                { label: "CTH Master", to: "/tenant-admin/master-data/cth" },
                { label: "Combined Descriptions", to: "/combined-descriptions" },
                { label: "Indian Customs Tariff (ICEGATE)", to: "/tenant-admin/master-data/customs-tariff" },
                { heading: "Other lists", label: "Returnable Packaging", to: "/tenant-admin/master-data/returnable" },
                { label: "Bonded Warehouses", to: "/tenant-admin/master-data/bonded-warehouses" },
                { label: "Zip Passwords", to: "/tenant-admin/master-data/zip-passwords" },
              ] },
              { id: "billing", title: "Billing & Finance", Icon: CreditCardIcon, items: [
                { label: "Usage & Consumption", to: "/tenant-admin/billing" },
                { label: "Invoices", to: "/tenant-admin/invoices" },
                { label: "Subscription & Plans", to: "/tenant-admin/subscription" },
              ] },
              { id: "admin", title: "Administration", Icon: UsersIcon, items: [
                { label: "Users & Access", to: "/tenant-admin/users" },
                // Not in the menu (2026-12-23): the Role rules page /tenant-admin/masters (once listed as
                // "Shipment Type / Ports / Consignees / Others") - one Operator role, nothing to set.
              ] },
              // "Shipments" (/tenant-admin/customers - each Shipment Type's mailbox, operator and
              // transport mode) is onboarding setup done by Cargora: no longer in this menu, the
              // page itself stays (2026-12-23).
            ]} />
          )}

          {user?.role === "operator" && (
            <div className="mt-8">
              <h3 className={groupHead}>Workspace</h3>
              <div className="mt-2 space-y-1">
                {jobCategoryLinks()}
                {skillsLink()}
                {/* GK1 follows its Sea Import shipments (Container Tracking, once switched on for the company). */}
                {trackingOn && (
                  <Link to="/tracking" className={navClass("/tracking")}>
                    <Ship className="h-4 w-4 shrink-0" />
                    <span className="min-w-0 flex-1 truncate">Container Tracking</span>
                  </Link>
                )}
              </div>
              {settingsGroup()}
            </div>
          )}

          {user?.role === "admin" && (
            <div className="mt-8">
              <h3 className={groupHead}>Workspace</h3>
              <div className="mt-2 space-y-1">
                {jobCategoryLinks()}
              </div>
            </div>
          )}

          {user?.role === "gk2" && (
            <div className="mt-8">
              <h3 className={groupHead}>Workspace</h3>
              <div className="mt-2 space-y-1">
                {jobCategoryLinks()}
                {skillsLink()}
              </div>
            </div>
          )}

          {/* Manager (2026-12-06): reports here; the job work opens in its own tab ("Work as
              Operator" at the top, or Jobs below), where the menu is the operator's. */}
          {user?.role === "manager" && !tenantJobsWorkspace && (
            <div className="mt-8">
              <h3 className={groupHead}>Operations</h3>
              <div className="mt-2 space-y-1">
                <a href="/jobs?category=new" target="_blank" rel="noopener" title="Opens the jobs workspace in a new tab" className={navI}>
                  <BriefcaseIcon />
                  <span className="min-w-0 flex-1 truncate">Jobs <span className="text-[10px] opacity-60">↗</span></span>
                  {totalJobsCount != null && (
                    <CountBadge count={totalJobsCount} cls="bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300" />
                  )}
                </a>
                <Link to="/tenant-admin/reports/user-jobs" className={navClass("/tenant-admin/reports/user-jobs")}>
                  <ChartBarIcon /> User Job Summary
                </Link>
                <Link to="/tenant-admin/job-owners" className={navClass("/tenant-admin/job-owners")}>
                  <UserCheck className="h-4 w-4 shrink-0" /> Job Owners
                </Link>
                <Link to="/tenant-admin/checklist-approval" className={navClass("/tenant-admin/checklist-approval")}>
                  <MailCheck className="h-4 w-4 shrink-0" /> Checklist Approval
                </Link>
                {skillsLink()}
                <Link to="/combined-descriptions" className={navClass("/combined-descriptions")}>
                  <Combine className="h-4 w-4 shrink-0" /> Combined Descriptions
                </Link>
              </div>
            </div>
          )}

          {user?.role === "support" && (
            <div className="mt-8">
              <h3 className={groupHead}>Production Support</h3>
              <div className="mt-2 space-y-1">
                {/* The Overview is the Dashboard link above. */}
                {/* 18 Dec 2026: 10 items -> 4. Health is a tab of the Dashboard; Failed / Delayed,
                    Job Monitoring and Duplicates are tabs of Jobs; the reports and the support log
                    are tabs of Reports (pages/support/SupportHubs.tsx). */}
                {[
                  { to: "/support/jobs", label: "Jobs", Icon: BriefcaseIcon },
                  { to: "/support/items/dashboard", label: "Ticket dashboard", Icon: LayoutDashboard },
                  { to: "/support/items", label: "Tickets", Icon: ClipboardList },
                  { to: "/support/items/archived", label: "Archived tickets", Icon: Archive },
                  ...(inbox ? [{ to: "/support/whatsapp", label: "WhatsApp inbox", Icon: MessageCircle }] : []),
                  { to: "/support/reports", label: "Reports", Icon: ChartBarIcon },
                  { to: "/support/brain", label: "Cargora Brain - Team", Icon: Brain },
                  { to: "/support/brain/customer", label: "Cargora Brain - Customer", Icon: Presentation },
                ].map(({ to, label, Icon }) => (
                  <Link key={to} to={to} className={navClass(to)}>
                    <Icon className="h-4 w-4 shrink-0" />
                    {label}
                  </Link>
                ))}
              </div>
            </div>
          )}

          {user?.role === "developer" && (
            <div className="mt-8">
              <h3 className={groupHead}>Production Support</h3>
              <div className="mt-2 space-y-1">
                <Link to="/support/items/dashboard" className={navClass("/support/items/dashboard")}>
                  <LayoutDashboard className="h-4 w-4 shrink-0" />
                  Ticket dashboard
                </Link>
                <Link to="/support/items" className={navClass("/support/items")}>
                  <ClipboardList className="h-4 w-4 shrink-0" />
                  Tickets
                </Link>
                <Link to="/support/items/archived" className={navClass("/support/items/archived")}>
                  <Archive className="h-4 w-4 shrink-0" />
                  Archived tickets
                </Link>
              </div>
            </div>
          )}

          {/* Opens and closes by category (31 Dec 2026), the same menu as the Tenant Admin's. */}
          {user?.role === "saas_finance" && (
            <TenantAdminNav pathname={location.pathname} dark={dark} groups={[
              { id: "fin-billing", title: "Customers & Billing", Icon: BuildingIcon, items: [
                { label: "Customers", to: "/saas-finance/customers" },
                { label: "Usage & Billing", to: "/saas-finance/usage-billing" },
                { label: "Invoices", to: "/saas-finance/invoices" },
                { label: "Payments", to: "/saas-finance/payments" },
              ] },
              { id: "fin-money", title: "Accounts", Icon: Wallet, items: [
                { label: "Income & Expense", to: "/saas-finance/expenses" },
                { label: "Payment Reminders", to: "/saas-finance/payment-reminders", badge: paymentsDue || undefined, badgeTone: "alert" },
                { label: "AI Cost", to: "/saas-finance/ai-cost" },
              ] },
              { id: "fin-reports", title: "Reports", Icon: ChartBarIcon, items: [
                { label: "Profit & Loss", to: "/saas-finance/profit-loss" },
                { label: "Business Performance", to: "/saas-finance/business-performance" },
                { label: "Usage & Invoice Reports", to: "/saas-finance/reports" },
              ] },
              { id: "fin-settings", title: "Settings", Icon: GearIcon, items: [
                { label: "Pricing & Plans", to: "/saas-finance/pricing-plans" },
                { label: "Invoice Settings", to: "/saas-finance/invoice-settings" },
              ] },
            ]} />
          )}
            </>
          )}
        </nav>

        <UserMenu
          dark={dark}
          avatarColour={dark ? shade(portalColour, 0.3) : undefined}
          user={user}
          initials={user ? initials(user.full_name) : ""}
          onLogout={() => logout()}
        />
      </aside>

      <div className={`flex-1 overflow-y-auto ${portal === "sales" ? "sales-look" : ""}`}>
        {/* Sticky: on a long job screen the title, the status and the way back all scrolled
            away, so which job you were in and how it was doing had to be remembered rather
            than read. z-20 keeps it over the pinned document preview underneath. */}
        <header className={`${portal === "sales" ? "sales-top " : ""}sticky top-0 z-20 flex items-center justify-between gap-4 border-b border-slate-200 bg-white/90 py-4 backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/90 ${dark ? "px-4 sm:px-6 lg:px-8" : "px-8"}`}>
          <div className="flex min-w-0 items-center gap-4">
            {dark && (
              <button type="button" onClick={() => setDrawer(true)} aria-label="Open menu"
                className="-ml-1 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50 lg:hidden dark:border-slate-700 dark:text-slate-300">
                <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path strokeLinecap="round" d="M4 7h16M4 12h16M4 17h16" /></svg>
              </button>
            )}
            {icon && (
              <div className={`h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700 ${dark ? "hidden sm:flex" : "flex"}`}>
                {icon}
              </div>
            )}
            <div className="min-w-0">
              {crumb && (
                <nav aria-label="Breadcrumb" className="mb-1 flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
                  <Link to="/super-admin" className="hover:text-brand-600" aria-label="Dashboard">
                    <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path strokeLinecap="round" strokeLinejoin="round" d="M3 12l9-8 9 8M5 10v10h5v-6h4v6h5V10" /></svg>
                  </Link>
                  <span aria-hidden>›</span><span>{crumb.group}</span>
                  <span aria-hidden>›</span><span className="font-semibold text-slate-700 dark:text-slate-200">{crumb.navLabel}</span>
                </nav>
              )}
              <h1 className={`${dark ? "text-2xl font-bold" : "text-xl font-semibold"} tracking-tight text-slate-900 dark:text-slate-50`}>{title}</h1>
              {subtitle && <p className={`mt-0.5 text-sm text-slate-500 dark:text-slate-400 ${dark ? "hidden sm:block" : ""}`}>{subtitle}</p>}
            </div>
          </div>
          {/* The bell lives in the SHELL, not on any one page: an ERP submission finishes
              minutes after the operator left that job, so it has to reach them wherever they
              happen to be. Left of the page's own actions so the primary call to action on
              each screen (+ New Job, Submit Entry) stays furthest right where it is expected. */}
          <div className="flex items-center gap-3">
            {myFailed > 0 && (
              <Link
                to="/jobs?category=failed&assignedTo=me&quick=all"
                className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-3 py-1.5 text-sm font-semibold text-white shadow-sm ring-2 ring-rose-200 hover:bg-rose-700 dark:ring-rose-500/30"
                title="Your jobs that did not reach the ERP - open them to see why and run them again"
              >
                <span className="relative flex h-2 w-2">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-white opacity-75" />
                  <span className="relative inline-flex h-2 w-2 rounded-full bg-white" />
                </span>
                Fix now · Failed jobs ({myFailed})
              </Link>
            )}
            {/* Only for users a Super Admin ticked ERP branch logins for - renders nothing otherwise. */}
            <ErpBranchButton />
            {/* Sales on a phone: no room beside the title */}
            <span className={portal === "sales" ? "hidden sm:contents" : "contents"}><AppLauncher role={user?.role} /></span>
            <WhatsNew />
            <NotificationBell />
            {actions}
          </div>
        </header>
        <UpdateNotice />
        {user?.role === "super_admin" && <SystemAlertBanner />}
        <main className={dark ? "p-4 sm:p-6 lg:p-8" : "p-8"}>{children}</main>
      </div>
    </div>
  );
}


/** The account card at the bottom of the sidebar, and the menu it opens: Profile, Change
 *  Password, Log out. This replaced the separate "Settings" sidebar link (it only ever led to
 *  the same account page) and the always-visible Log out button. The menu opens upward, since
 *  the card sits at the very bottom of the screen. */
function UserMenu({
  user, initials, onLogout, dark = false, avatarColour,
}: {
  user: ReturnType<typeof useAuth>["user"];
  initials: string;
  onLogout: () => void;
  /** On a coloured portal sidebar. */
  dark?: boolean;
  /** The portal colour, for the avatar. */
  avatarColour?: string;
}) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const item =
    "flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm text-slate-700 transition-colors hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800";

  return (
    <div ref={rootRef} className={`relative border-t p-4 ${dark ? "border-white/10" : "border-slate-200 dark:border-slate-800"}`}>
      {open && (
        <div
          role="menu"
          className="absolute inset-x-4 bottom-full z-30 mb-2 overflow-hidden rounded-xl border border-slate-200 bg-white py-1 shadow-lg shadow-slate-900/10 dark:border-slate-700 dark:bg-slate-900"
        >
          <button type="button" role="menuitem" className={item} onClick={() => { setOpen(false); navigate("/account"); }}>
            <UserIcon className="h-4 w-4 text-slate-500" /> Profile
          </button>
          <button type="button" role="menuitem" className={item} onClick={() => { setOpen(false); setChangePasswordOpen(true); }}>
            <LockIcon className="h-4 w-4 text-slate-500" /> Change Password
          </button>
          <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
          <button type="button" role="menuitem" className={item} onClick={() => { setOpen(false); onLogout(); }}>
            <LogoutIcon className="h-4 w-4 text-slate-500" /> Log out
          </button>
        </div>
      )}

      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        className={`-m-2 flex w-[calc(100%+1rem)] items-center gap-3 rounded-lg p-2 text-left transition-colors ${dark ? "hover:bg-white/10" : "hover:bg-slate-50 dark:hover:bg-slate-800"}`}
      >
        <Avatar name={user?.full_name ?? initials} url={user?.avatar_url} colour={avatarColour} />
        <div className="sb-hide min-w-0 flex-1">
          <p className={`truncate text-sm font-medium ${dark ? "text-white" : "text-slate-900 dark:text-slate-100"}`}>{user?.full_name}</p>
          <p className={`truncate text-xs ${dark ? "text-white/70" : "text-slate-500 dark:text-slate-400"}`}>{user?.email}</p>
        </div>
        <ChevronDownIcon className={`sb-hide h-4 w-4 shrink-0 transition-transform ${dark ? "text-white/70" : "text-slate-500"} ${open ? "rotate-180" : ""}`} />
      </button>
      {user && <div className="sb-hide mt-3"><RoleBadge role={user.role} /></div>}

      <ChangePasswordModal open={changePasswordOpen} onClose={() => setChangePasswordOpen(false)} />
    </div>
  );
}


// ---------------------------------------------------------------------------
// Super Admin menu (2026-11-28): one row per group with its icon, opening to its pages on a
// guide line - only the group holding the current page is open (2026-12-25); another one opened
// by hand closes again on the next page, and the current page is scrolled into view. A group with a single page (Jobs) is a plain link.
// ---------------------------------------------------------------------------
const SA_GROUP_ICON: Record<string, (props: SVGProps<SVGSVGElement>) => ReactNode> = {
  "Customers": BuildingIcon,
  "Templates": DocumentIcon,
  "Platform Master Data": DatabaseIcon,
  "Customer Onboarding": LayersIcon,
  "ERP & Integrations": CodeIcon,
  "Operations": BriefcaseIcon,
  "Finance & System": CreditCardIcon,
  "Platform Settings": GearIcon,
};
type TaNavItem = {
  label: string;
  to?: string;              // an in-app page
  href?: string;            // a plain link (the jobs workspace opens in its own tab)
  newTab?: boolean;
  heading?: string;         // a small sub-heading shown above this item (Master Data)
  badge?: number;
  badgeTone?: "count" | "news" | "alert";
};
type TaNavGroup = { id: string; title: string; Icon: (p: SVGProps<SVGSVGElement>) => ReactNode; items: TaNavItem[] };
const TA_OPEN_KEY = "cargora.ta-nav-open";

/** Tenant Admin menu groups (2026-12-23): each opens / closes on its heading, the group holding the
 *  current page opens by itself, and the choice is remembered in this browser - the same pattern as
 *  SuperAdminNav. A closed group still shows a count that needs attention (Printers). */
function TenantAdminNav({ pathname, dark = false, groups }: { pathname: string; dark?: boolean; groups: TaNavGroup[] }) {
  const isHere = (it: TaNavItem) => !!it.to && (pathname === it.to || pathname.startsWith(it.to + "/"));
  // Most specific match only: on /tenant-admin/reports/user-jobs, "Activity & Billing" (/tenant-admin/reports) is not lit.
  const best = groups.flatMap((g) => g.items).filter(isHere).sort((x, y) => (y.to ?? "").length - (x.to ?? "").length)[0];
  const inGroup = (g: TaNavGroup) => g.items.some((it) => it === best);
  const [open, setOpen] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(window.localStorage.getItem(TA_OPEN_KEY) || "{}") as Record<string, boolean>;
    } catch {
      return {};
    }
  });
  const defaultOpen = (g: TaNavGroup) => g.id === "jobs" || inGroup(g);
  const toggle = (g: TaNavGroup) => setOpen((o) => {
    const next = { ...o, [g.id]: !(inGroup(g) ? (o[g.id] ?? true) : (o[g.id] ?? defaultOpen(g))) };
    try { window.localStorage.setItem(TA_OPEN_KEY, JSON.stringify(next)); } catch { /* private window */ }
    return next;
  });
  const rowBase = "group flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold transition";
  const tone = (t: TaNavItem["badgeTone"]) => t === "alert" ? "bg-rose-600 text-white"
    : t === "news" ? "bg-violet-600 text-white"
    : dark ? "bg-white/15 text-white" : "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300";
  return (
    <div className="mt-6 space-y-1">
      {groups.filter((g) => g.items.length).map((g) => {
        const here = inGroup(g);
        // The group with the page you are on is open unless you closed it yourself on this page.
        const isOpen = here ? (open[g.id] ?? true) : (open[g.id] ?? defaultOpen(g));
        const alerts = g.items.filter((it) => it.badgeTone === "alert").reduce((n, it) => n + (it.badge ?? 0), 0);
        return (
          <div key={g.id}>
            <button type="button" onClick={() => toggle(g)} aria-expanded={isOpen}
              className={`${rowBase} ${dark
                ? `${here ? "text-white" : "text-white/85 hover:bg-white/10 hover:text-white"} ${here && !isOpen ? "bg-white/10" : ""}`
                : `${here ? "text-brand-700 dark:text-brand-300" : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"} ${here && !isOpen ? "bg-brand-50 dark:bg-brand-500/10" : ""}`}`}>
              <g.Icon className="h-5 w-5 shrink-0" />
              <span className="flex-1 text-left">{g.title}</span>
              {!isOpen && alerts > 0 && (
                <span title="Needs attention" className="rounded-full bg-rose-600 px-1.5 text-[10px] font-bold text-white">{alerts}</span>
              )}
              <ChevronDownIcon className={`h-4 w-4 shrink-0 transition-transform ${dark ? "text-white/70" : "text-slate-400"} ${isOpen ? "rotate-180" : ""}`} />
            </button>
            {isOpen && (
              <div className={`mb-2 ml-5 mt-1 space-y-0.5 border-l pl-3 ${dark ? "border-white/15" : "border-slate-200 dark:border-slate-700"}`}>
                {g.items.map((it) => {
                  const active = it === best;
                  const cls = `flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm transition ${dark
                    ? (active ? "bg-white/20 font-semibold text-white shadow-sm" : "text-white/80 hover:bg-white/10 hover:text-white")
                    : (active ? "bg-brand-600 font-semibold text-white shadow-sm dark:bg-brand-500"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100")}`;
                  const body = (
                    <>
                      <span className="min-w-0 flex-1 truncate">{it.label}{it.newTab && <span className="ml-1 text-[10px] opacity-60">↗</span>}</span>
                      {it.badge ? <span className={`rounded-full px-1.5 text-[10px] font-bold ${tone(it.badgeTone)}`}>{it.badge}</span> : null}
                    </>
                  );
                  const tab = it.newTab ? { target: "_blank", rel: "noopener", title: "Opens in a new tab" } : {};
                  return (
                    <div key={it.label}>
                      {it.heading && (
                        <p className={`px-3 pb-0.5 pt-2 text-[11px] font-semibold uppercase tracking-wider ${dark ? "text-white/50" : "text-slate-400"}`}>{it.heading}</p>
                      )}
                      {it.href
                        ? <a href={it.href} className={cls} {...tab}>{body}</a>
                        : <Link to={it.to ?? "/"} className={cls} {...tab}>{body}</Link>}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function SuperAdminNav({ pathname, dark = false }: { pathname: string; dark?: boolean }) {
  const inGroup = (g: string) => superAdminFeatures.some((f) => f.group === g && pathname.startsWith(f.path));
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const toggle = (g: string) => setOpen((o) => ({ ...o, [g]: !(o[g] ?? inGroup(g)) }));
  const activeRef = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    setOpen({});
    activeRef.current?.scrollIntoView({ block: "nearest" });
  }, [pathname]);
  const rowBase = "group flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold transition";
  return (
    <div className="mt-3 space-y-1">
      {SUPER_ADMIN_FEATURE_GROUPS.map((g) => {
        const items = superAdminFeatures.filter((f) => f.group === g);
        const Icon = SA_GROUP_ICON[g] ?? LayersIcon;
        const here = inGroup(g);
        // A one-item group shows as a plain link - except a named data group, whose heading matters.
        if (items.length === 1 && g !== "Platform Master Data") {
          const f = items[0];
          return (
            <Link key={g} to={f.path}
              className={`${rowBase} ${dark
                ? (here ? "bg-white/20 text-white shadow-sm" : "text-white/85 hover:bg-white/10 hover:text-white")
                : (here ? "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300" : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800")}`}>
              <Icon className="h-5 w-5 shrink-0" />{f.navLabel}
            </Link>
          );
        }
        const isOpen = open[g] ?? here;
        return (
          <div key={g}>
            <button type="button" onClick={() => toggle(g)} aria-expanded={isOpen}
              className={`${rowBase} ${dark
                ? `${here ? "text-white" : "text-white/85 hover:bg-white/10 hover:text-white"} ${here && !isOpen ? "bg-white/10" : ""}`
                : `${here ? "text-brand-700 dark:text-brand-300" : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"} ${here && !isOpen ? "bg-brand-50 dark:bg-brand-500/10" : ""}`}`}>
              <Icon className="h-5 w-5 shrink-0" />
              <span className="flex-1 text-left">{g}</span>
              <span className={`rounded-full px-1.5 text-[10px] font-semibold ${dark ? "bg-white/10 text-white/80" : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"}`}>{items.length}</span>
              <ChevronDownIcon className={`h-4 w-4 shrink-0 transition-transform ${dark ? "text-white/70" : "text-slate-400"} ${isOpen ? "rotate-180" : ""}`} />
            </button>
            {isOpen && (
              <div className={`mb-2 ml-5 mt-1 space-y-0.5 border-l pl-3 ${dark ? "border-white/15" : "border-slate-200 dark:border-slate-700"}`}>
                {items.map((f) => {
                  const active = pathname === f.path || (f.path !== "/jobs" && pathname.startsWith(f.path + "/"));
                  const step = /^Step (\d+) - (.+)$/.exec(f.navLabel);
                  return (
                    <Link key={f.path} to={f.path} ref={active ? activeRef : undefined}
                      className={`flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm transition ${dark
                        ? (active ? "bg-white/20 font-semibold text-white shadow-sm" : "text-white/80 hover:bg-white/10 hover:text-white")
                        : (active ? "bg-brand-600 font-semibold text-white shadow-sm dark:bg-brand-500"
                          : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100")}`}>
                      {step && (
                        <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${active ? "bg-white/20 text-white" : dark ? "bg-white/10 text-white/80" : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"}`}>{step[1]}</span>
                      )}
                      <span className="truncate">{step ? step[2] : f.navLabel}</span>
                    </Link>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}



/** Module applications (Knowledge Hub, ...) as icons in the header. Each opens in a NEW tab;
 *  the login cookie is shared, so the app is already signed in (single sign-on). */
function AppLauncher({ role }: { role?: string }) {
  const apps = [
    { roles: ["super_admin"], path: "/knowledge", label: "Knowledge Hub", glyph: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
        <path d="M2 5.5A2.5 2.5 0 0 1 4.5 3H10a2 2 0 0 1 2 2v15a2 2 0 0 0-2-2H4.5A2.5 2.5 0 0 1 2 15.5z" />
        <path d="M22 5.5A2.5 2.5 0 0 0 19.5 3H14a2 2 0 0 0-2 2v15a2 2 0 0 1 2-2h5.5a2.5 2.5 0 0 0 2.5-2.5z" />
      </svg>
    ) },
    { roles: SKILL_STUDIO_ENABLED ? ["super_admin"] : [], path: "/skills", label: "Skill Studio", glyph: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
        <rect x="9" y="2" width="6" height="12" rx="3" />
        <path d="M5 11a7 7 0 0 0 14 0M12 18v4" />
      </svg>
    ) },
    // The Manager works jobs as an operator does, in a tab of its own (2026-12-06).
    { roles: ["manager"], path: "/jobs?category=new", label: "Work as Operator", glyph: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
        <rect x="3" y="7" width="18" height="13" rx="2" />
        <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18" />
      </svg>
    ) },
  ].filter((a) => role && a.roles.includes(role));
  if (apps.length === 0) return null;
  return (
    <div className="flex items-center gap-1">
      {apps.map((a) => (
        <a key={a.path} href={a.path} target="_blank" rel="noopener" title={`${a.label} (opens in a new tab)`}
          className="flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 hover:bg-brand-50 hover:text-brand-700 dark:text-slate-400 dark:hover:bg-brand-500/10 dark:hover:text-brand-300">
          {a.glyph}
        </a>
      ))}
    </div>
  );
}


// ---------------------------------------------------------------------------
// Desktop sidebar size (2026-12-06): width by dragging its edge, or the icon rail.
// ---------------------------------------------------------------------------
const SB_KEY = "cargora.sidebar";
const SB_DEFAULT = 256;
const SB_MIN = 220;
const SB_MAX = 440;
const SB_RAIL = 72;
const clampW = (w: number) => Math.round(Math.min(SB_MAX, Math.max(SB_MIN, w || SB_DEFAULT)));

function useSidebarSize() {
  const [st, setSt] = useState<{ w: number; mini: boolean }>(() => {
    try {
      const v = JSON.parse(window.localStorage.getItem(SB_KEY) || "{}") as { w?: number; mini?: boolean };
      return { w: clampW(v.w ?? SB_DEFAULT), mini: !!v.mini };
    } catch {
      return { w: SB_DEFAULT, mini: false };
    }
  });
  const [dragging, setDragging] = useState(false);
  useEffect(() => {
    try { window.localStorage.setItem(SB_KEY, JSON.stringify(st)); } catch { /* private window */ }
  }, [st]);
  const toggle = () => setSt((s) => ({ ...s, mini: !s.mini }));
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "b" || e.shiftKey || e.altKey) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
      e.preventDefault();
      setSt((s) => ({ ...s, mini: !s.mini }));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const startDrag = (e: React.PointerEvent) => {
    e.preventDefault();
    setDragging(true);
    const prevSelect = document.body.style.userSelect;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    const move = (ev: PointerEvent) => setSt((s) => ({ ...s, w: clampW(ev.clientX) }));
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      document.body.style.userSelect = prevSelect;
      document.body.style.cursor = "";
      setDragging(false);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const reset = () => setSt((s) => ({ ...s, w: SB_DEFAULT }));
  return { ...st, dragging, toggle, startDrag, reset };
}

function useMedia(query: string): boolean {
  const [on, setOn] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const m = window.matchMedia(query);
    const fn = () => setOn(m.matches);
    fn();
    m.addEventListener("change", fn);
    return () => m.removeEventListener("change", fn);
  }, [query]);
  return on;
}
