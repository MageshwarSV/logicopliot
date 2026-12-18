import type { Role } from "../../types/auth";

const ROLE_CLASSES: Record<Role, string> = {
  super_admin: "bg-violet-50 text-violet-700 dark:bg-violet-500/10 dark:text-violet-300",
  tenant_admin: "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300",
  operator: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300",
  admin: "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300",
  gk2: "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300",
  manager: "bg-teal-50 text-teal-700 dark:bg-teal-500/10 dark:text-teal-300",
  saas_finance: "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300",
  app_manager: "bg-fuchsia-50 text-fuchsia-700 dark:bg-fuchsia-500/10 dark:text-fuchsia-300",
  support: "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300",
  sales: "bg-lime-50 text-lime-700 dark:bg-lime-500/10 dark:text-lime-300",
  developer: "bg-violet-50 text-violet-700",
};

const ROLE_LABELS: Record<Role, string> = {
  super_admin: "Super Admin",
  tenant_admin: "Tenant Admin",
  operator: "Gate Keeper 1",
  admin: "Admin",
  gk2: "Gate Keeper 2",
  manager: "Manager",
  saas_finance: "SaaS Finance",
  // Named for what it IS to whoever reads the list, not for the role string - these
  // never appear in the web portal, so "Manager" alone would read as the web role.
  app_manager: "Mobile App Login",
  support: "Production Support",
  sales: "Sales",
  developer: "Developer",
};

export function RoleBadge({ role }: { role: Role }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium ${ROLE_CLASSES[role]}`}>
      {ROLE_LABELS[role]}
    </span>
  );
}

export function StatusBadge({ isActive }: { isActive: boolean }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
        isActive
          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${isActive ? "bg-emerald-500" : "bg-slate-400"}`} />
      {isActive ? "Active" : "Disabled"}
    </span>
  );
}
