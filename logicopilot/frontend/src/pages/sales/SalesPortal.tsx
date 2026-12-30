/** The Sales CRM at /sales (2026-12-11 rebuild): one AppShell with the Sales menu, and the
 * pages in this folder. Levels (Admin / Sales Manager / Sales Executive) are enforced by the API
 * (app/api/v1/sales.py); the menu only hides what a level cannot use. */
import { type FormEvent, Suspense, lazy, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { Bell, CalendarDays, Filter, LayoutDashboard, Megaphone, MessagesSquare, Presentation, Rocket, Search, Server, Shield, Trophy, Upload, Users, Map as MapIcon } from "lucide-react";
import { useAuth } from "../../auth/useAuth";
import { AppShell } from "../../components/AppShell";
import { sideHead, sideLink } from "../../components/sideNav";
import { SalesProvider, useSales } from "./crm";
import { HomePage } from "./HomePage";
import { DemoPage } from "./DemoPage";
import { FollowUpPage } from "./FollowUpPage";
import { OutreachPage } from "./OutreachPage";
import { LeadsPage } from "./LeadsPage";
import { LeadPage } from "./LeadPage";
import { PipelinePage } from "./PipelinePage";
import { CalendarPage } from "./CalendarPage";
import { CustomersPage, TeamPage } from "./CustomersPage";
import { ImportPage, NotificationsPage } from "./ImportPage";
import { ErpsPage } from "./ErpsPage";
import { OnboardingPage } from "./OnboardingPage";
import { getAccess } from "../../api/salesOnboarding";
import { AfterCall, PhoneTabs } from "./PhoneApp";
import * as Pwa from "./salesPwa";

const LeadMap = lazy(() => import("./LeadMap"));       // the map library loads only when the map is opened

const PAGES: { to: string; label: string; title?: string; Icon: typeof LayoutDashboard; sub: string }[] = [
  // 2026-12-23: the same menu as the phone app ("Cargora Sales App - Final Menu & Goals")
  { to: "/sales", label: "Dashboard", title: "Dashboard", Icon: LayoutDashboard, sub: "Today's sales: activities, follow-ups due, demos and conversions." },
  { to: "/sales/demo", label: "Demo", Icon: Presentation, sub: "Complete demos and push to a decision." },
  { to: "/sales/followup", label: "Follow up", Icon: MessagesSquare, sub: "Follow up for demos and purchase decisions." },
  { to: "/sales/outreach", label: "Outreach", Icon: Megaphone, sub: "Call new leads, introduce Cargora, collect job volume, book demos." },
  { to: "/sales/customers", label: "Success", title: "Success", Icon: Trophy, sub: "Live customers, and those being set up." },
];
/** Every lead, the board and the calendar - under the five, for looking things up. */
const WORK: typeof PAGES = [
  { to: "/sales/leads", label: "Leads", Icon: Users, sub: "Every lead, best to call first." },
  { to: "/sales/map", label: "Map", Icon: MapIcon, sub: "Every lead on the map." },
  { to: "/sales/pipeline", label: "Pipeline", title: "Sales Pipeline", Icon: Filter, sub: "Move leads forward, stage by stage." },
  { to: "/sales/calendar", label: "Calendar", Icon: CalendarDays, sub: "Calls, meetings and demos by date." },
];
const MORE: typeof PAGES = [
  { to: "/sales/import", label: "Import leads", Icon: Upload, sub: "Collecting agent, the Customs licence list, a pasted list" },
  { to: "/sales/erps", label: "ERP list", Icon: Server, sub: "The ERPs our leads use and their ERP fit - Ready ones are called first" },
  { to: "/sales/alerts", label: "Alerts", Icon: Bell, sub: "Install the phone app and turn on reminders" },
  { to: "/sales/team", label: "Team", Icon: Shield, sub: "Who is Admin, Sales Manager or Sales Executive" },
];

/** Shown only to the login the server allows (GET /sales/onboarding/access). */
const ONBOARDING: (typeof PAGES)[number] = { to: "/sales/onboarding", label: "Onboarding", Icon: Rocket, sub: "Set up a new customer: what is ready and what is missing." };

const TODAY = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short" });

export function SalesPortal() {
  useEffect(() => {
    Pwa.setupSalesPwa();
    void Pwa.markSeen();
    const seen = () => { if (document.visibilityState === "visible") void Pwa.markSeen(); };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, []);
  // the map has a window to itself: no menu, no header
  const map = useLocation().pathname.replace(/\/$/, "") === "/sales/map";
  return <SalesProvider>{map ? <Suspense fallback={<p className="p-6 text-sm text-slate-500">Loading the map…</p>}><LeadMap /></Suspense> : <Shell />}</SalesProvider>;
}

function Shell() {
  const { user } = useAuth();
  const { me } = useSales();
  const { pathname } = useLocation();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [saved, setSaved] = useState(0);       // a call was logged: the open page loads again
  const [onboarding, setOnboarding] = useState<boolean | null>(null);
  useEffect(() => { getAccess().then(setOnboarding).catch(() => setOnboarding(false)); }, []);
  const all = [...PAGES, ...(onboarding ? [ONBOARDING] : []), ...WORK, ...MORE];
  const page = pathname.startsWith("/sales/lead/")
    ? { label: "Lead", sub: "Details, activities, demos, follow-ups and commercials" }
    : all.find((p) => p.to === (pathname.replace(/\/$/, "") || "/sales")) ?? PAGES[0];
  const isAdmin = me?.level === "admin";
  const search = (e: FormEvent) => { e.preventDefault(); if (q.trim()) { nav(`/sales/leads?q=${encodeURIComponent(q.trim())}`); setQ(""); } };
  const link = (p: { to: string; label: string; Icon: typeof LayoutDashboard }) => (
    <NavLink key={p.to} to={p.to} end={p.to === "/sales"} className={({ isActive }) => sideLink(isActive || (p.to === "/sales/leads" && pathname.startsWith("/sales/lead/")))}>
      <p.Icon className="h-4 w-4 shrink-0" />{p.label}
    </NavLink>
  );
  const menu = (
    <div className="space-y-1">
      {PAGES.map(link)}
      {onboarding && link(ONBOARDING)}
      <p className={sideHead}>Look up</p>
      {WORK.map(link)}
      <p className={sideHead}>Setup</p>
      {MORE.filter((p) => p.to !== "/sales/team" || isAdmin).map(link)}
      {user?.role === "super_admin" && <NavLink to="/super-admin" className={sideLink(false)}><Shield className="h-4 w-4 shrink-0" />Super Admin</NavLink>}
    </div>
  );
  return (
    <AppShell title={("title" in page && page.title) || page.label} subtitle={page.sub} portal="sales" portalLabel="Sales CRM" menu={menu}
      actions={
        <div className="flex items-center gap-2">
          <form className="relative hidden w-72 md:block" onSubmit={search}>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search company, contact or lead…"
              className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30" />
          </form>
          <NavLink to="/sales/alerts" title="Alerts" aria-label="Alerts"
            className="grid h-9 w-9 place-items-center rounded-lg text-slate-600 hover:bg-slate-100"><Bell className="h-5 w-5" /></NavLink>
          <span className="hidden items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-ink lg:inline-flex">
            <CalendarDays className="h-4 w-4 text-brand-600" />{TODAY.format(new Date())}</span>
        </div>
      }>
      <Routes key={saved}>
        <Route index element={<HomePage />} />
        <Route path="demo" element={<DemoPage />} />
        <Route path="followup" element={<FollowUpPage />} />
        <Route path="outreach" element={<OutreachPage />} />
        <Route path="leads" element={<LeadsPage />} />
        <Route path="pipeline" element={<PipelinePage />} />
        <Route path="lead/:id" element={<LeadPage />} />
        <Route path="calendar" element={<CalendarPage />} />
        <Route path="followups" element={<Navigate to="/sales/calendar" replace />} />
        <Route path="demos" element={<Navigate to="/sales/calendar?view=upcoming" replace />} />
        <Route path="customers" element={<CustomersPage />} />
        <Route path="reports" element={<Navigate to="/sales" replace />} />
        <Route path="team" element={<TeamPage />} />
        {onboarding !== false && <Route path="onboarding" element={onboarding ? <OnboardingPage /> : null} />}
        <Route path="erps" element={<ErpsPage />} />
        <Route path="import" element={<ImportPage />} />
        <Route path="alerts" element={<NotificationsPage />} />
        <Route path="notifications" element={<Navigate to="/sales/alerts" replace />} />
        <Route path="*" element={<Navigate to="/sales" replace />} />
      </Routes>
      <PhoneTabs tabs={PAGES} />
      <AfterCall onSaved={() => setSaved((n) => n + 1)} />
    </AppShell>
  );
}

export default SalesPortal;
