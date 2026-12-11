/** The Sales CRM at /sales (2026-12-11 rebuild): one AppShell with the Sales menu, and the
 * pages in this folder. Levels (Admin / Sales Manager / Sales Executive) are enforced by the API
 * (app/api/v1/sales.py); the menu only hides what a level cannot use. */
import { type FormEvent, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { BarChart3, Bell, Building2, CalendarDays, LayoutDashboard, ListChecks, Search, Shield, Upload, Users } from "lucide-react";
import { useAuth } from "../../auth/useAuth";
import { AppShell } from "../../components/AppShell";
import { sideHead, sideLink } from "../../components/sideNav";
import { SalesProvider, useSales } from "./crm";
import { DashboardPage } from "./DashboardPage";
import { LeadsPage } from "./LeadsPage";
import { LeadPage } from "./LeadPage";
import { DemosPage, FollowUpsPage } from "./FollowUpsPage";
import { CustomersPage, ReportsPage, TeamPage } from "./CustomersPage";
import { ImportPage, NotificationsPage } from "./ImportPage";
import * as Pwa from "./salesPwa";

const PAGES: { to: string; label: string; Icon: typeof LayoutDashboard; sub: string }[] = [
  { to: "/sales", label: "Dashboard", Icon: LayoutDashboard, sub: "Today's work and the pipeline" },
  { to: "/sales/leads", label: "Leads", Icon: Users, sub: "Every company we are selling to" },
  { to: "/sales/followups", label: "Follow-ups", Icon: ListChecks, sub: "Calls, WhatsApp, emails and meetings to do" },
  { to: "/sales/demos", label: "Demos", Icon: CalendarDays, sub: "Scheduled and completed demos" },
  { to: "/sales/customers", label: "Customers", Icon: Building2, sub: "Won customers and their onboarding" },
  { to: "/sales/reports", label: "Reports", Icon: BarChart3, sub: "Leads, demos and conversion for a period" },
];
const MORE = [
  { to: "/sales/import", label: "Import leads", Icon: Upload, sub: "Collecting agent, the Customs licence list, a pasted list" },
  { to: "/sales/notifications", label: "App & notifications", Icon: Bell, sub: "Install the phone app and turn on reminders" },
  { to: "/sales/team", label: "Team", Icon: Shield, sub: "Who is Admin, Sales Manager or Sales Executive" },
];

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
    : all.find((p) => p.to === pathname.replace(/\/$/, "")) ?? PAGES[0];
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
    <AppShell title={page.label} subtitle={page.sub} portal="sales" menu={menu}
      actions={
        <form className="relative hidden w-64 md:block" onSubmit={search}>
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search company, contact, phone"
            className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30" />
        </form>
      }>
      <Routes>
        <Route index element={<DashboardPage />} />
        <Route path="leads" element={<LeadsPage />} />
        <Route path="lead/:id" element={<LeadPage />} />
        <Route path="followups" element={<FollowUpsPage />} />
        <Route path="demos" element={<DemosPage />} />
        <Route path="customers" element={<CustomersPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="team" element={<TeamPage />} />
        <Route path="import" element={<ImportPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="*" element={<Navigate to="/sales" replace />} />
      </Routes>
    </AppShell>
  );
}

export default SalesPortal;
