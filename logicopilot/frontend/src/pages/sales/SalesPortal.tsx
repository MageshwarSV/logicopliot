/** The Sales CRM at /sales (2026-12-11 rebuild): one AppShell with the Sales menu, and the
 * pages in this folder. Levels (Admin / Sales Manager / Sales Executive) are enforced by the API
 * (app/api/v1/sales.py); the menu only hides what a level cannot use. */
import { type FormEvent, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { BarChart3, Bell, Building2, CalendarDays, Filter, LayoutDashboard, ListChecks, Search, Server, Shield, Upload, Users } from "lucide-react";
import { useAuth } from "../../auth/useAuth";
import { AppShell } from "../../components/AppShell";
import { sideHead, sideLink } from "../../components/sideNav";
import { SalesProvider, useSales } from "./crm";
import { DashboardPage } from "./DashboardPage";
import { LeadsPage } from "./LeadsPage";
import { LeadPage } from "./LeadPage";
import { PipelinePage } from "./PipelinePage";
import { DemosPage, FollowUpsPage } from "./FollowUpsPage";
import { CustomersPage, ReportsPage, TeamPage } from "./CustomersPage";
import { ImportPage, NotificationsPage } from "./ImportPage";
import { ErpsPage } from "./ErpsPage";
import * as Pwa from "./salesPwa";

const PAGES: { to: string; label: string; title?: string; Icon: typeof LayoutDashboard; sub: string }[] = [
  { to: "/sales", label: "Dashboard", title: "Sales Dashboard", Icon: LayoutDashboard, sub: "Track leads, demos, follow-ups and deal closure for Cargora." },
  { to: "/sales/leads", label: "Leads", Icon: Users, sub: "Manage and track all your sales leads." },
  { to: "/sales/pipeline", label: "Pipeline", title: "Sales Pipeline", Icon: Filter, sub: "Track deals across each stage and move leads forward." },
  { to: "/sales/demos", label: "Meetings & Demos", Icon: CalendarDays, sub: "Schedule demos, track meetings and record outcomes." },
  { to: "/sales/followups", label: "Follow-ups", Icon: ListChecks, sub: "Track and manage sales follow-ups." },
  { to: "/sales/customers", label: "Customers", Icon: Building2, sub: "Converted leads and active Cargora customers." },
  { to: "/sales/reports", label: "Reports", Icon: BarChart3, sub: "Sales performance and pipeline insights." },
];
const MORE: typeof PAGES = [
  { to: "/sales/import", label: "Import leads", Icon: Upload, sub: "Collecting agent, the Customs licence list, a pasted list" },
  { to: "/sales/notifications", label: "App & notifications", Icon: Bell, sub: "Install the phone app and turn on reminders" },
  { to: "/sales/erps", label: "ERP list", Icon: Server, sub: "The ERPs our leads use and their ERP fit - Ready ones are called first" },
  { to: "/sales/team", label: "Team", Icon: Shield, sub: "Who is Admin, Sales Manager or Sales Executive" },
];

const TODAY = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short" });

export function SalesPortal() {
  useEffect(() => {
    Pwa.setupSalesPwa();
    void Pwa.markSeen();
    const seen = () => { if (document.visibilityState === "visible") void Pwa.markSeen(); };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, []);
  return <SalesProvider><Shell /></SalesProvider>;
}

function Shell() {
  const { user } = useAuth();
  const { me } = useSales();
  const { pathname } = useLocation();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const all = [...PAGES, ...MORE];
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
      <p className={sideHead}>More</p>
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
          <NavLink to="/sales/notifications" title="App & notifications" aria-label="App & notifications"
            className="grid h-9 w-9 place-items-center rounded-lg text-slate-600 hover:bg-slate-100"><Bell className="h-5 w-5" /></NavLink>
          <span className="hidden items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-ink lg:inline-flex">
            <CalendarDays className="h-4 w-4 text-brand-600" />{TODAY.format(new Date())}</span>
        </div>
      }>
      <Routes>
        <Route index element={<DashboardPage />} />
        <Route path="leads" element={<LeadsPage />} />
        <Route path="pipeline" element={<PipelinePage />} />
        <Route path="lead/:id" element={<LeadPage />} />
        <Route path="followups" element={<FollowUpsPage />} />
        <Route path="demos" element={<DemosPage />} />
        <Route path="customers" element={<CustomersPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="team" element={<TeamPage />} />
        <Route path="erps" element={<ErpsPage />} />
        <Route path="import" element={<ImportPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="*" element={<Navigate to="/sales" replace />} />
      </Routes>
    </AppShell>
  );
}

export default SalesPortal;
