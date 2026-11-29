import { RoleBadge, StatusBadge } from "../../components/ui/Badge";
import type { User } from "../../types/auth";

/** One list of accounts (Tenant Admins / Platform Team pages): name, email, optional tenant,
 *  role, status, and Edit + Disable/Enable. */
export function PeopleTable({ rows, tenantName, onEdit, onToggle, empty, readOnly = false }: {
  rows: User[];
  tenantName?: (u: User) => string;
  onEdit?: (u: User) => void;
  onToggle?: (u: User) => void;
  empty: string;
  readOnly?: boolean;
}) {
  if (rows.length === 0) return <p className="px-5 py-8 text-center text-sm text-slate-500">{empty}</p>;
  return (
    <div className="overflow-x-auto px-3">
      <table className="w-full min-w-[720px] text-sm">
        <thead>
          <tr className="bg-slate-50/80 text-left text-[13px] font-semibold text-slate-600 dark:bg-slate-800/40 dark:text-slate-300">
            <th className="px-4 py-3">Name</th>
            <th className="px-4 py-3">Email</th>
            {tenantName && <th className="px-4 py-3">Tenant</th>}
            <th className="px-4 py-3">Role</th>
            <th className="px-4 py-3">Status</th>
            {!readOnly && <th className="px-4 py-3 text-right">Actions</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((u) => (
            <tr key={u.id} className="border-t border-slate-100 transition-colors hover:bg-indigo-50/40 dark:border-slate-800 dark:hover:bg-indigo-500/5">
              <td className="px-4 py-3.5">
                <div className="flex items-center gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-sm font-semibold text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300">
                    {(u.full_name.trim()[0] ?? "?").toUpperCase()}
                  </span>
                  <span className="font-semibold text-slate-900 dark:text-slate-100">{u.full_name}</span>
                </div>
              </td>
              <td className="px-4 py-3.5 text-slate-700 dark:text-slate-300">{u.email}</td>
              {tenantName && <td className="px-4 py-3.5 text-slate-700 dark:text-slate-300">{tenantName(u)}</td>}
              <td className="px-4 py-3.5"><RoleBadge role={u.role} /></td>
              <td className="px-4 py-3.5"><StatusBadge isActive={u.is_active} /></td>
              {!readOnly && (
                <td className="whitespace-nowrap px-4 py-3.5 text-right">
                  <button type="button" onClick={() => onEdit?.(u)}
                    className="mr-1 rounded-lg px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800">Edit</button>
                  <button type="button" onClick={() => onToggle?.(u)}
                    className={`rounded-lg px-3 py-1.5 text-sm font-medium hover:bg-slate-100 dark:hover:bg-slate-800 ${u.is_active ? "text-amber-700 dark:text-amber-300" : "text-emerald-700 dark:text-emerald-300"}`}>
                    {u.is_active ? "Disable" : "Enable"}
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const sectionCls = "rounded-2xl border border-slate-200/80 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900";
export const newBtnCls = "inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-md shadow-indigo-500/20 transition hover:from-indigo-700 hover:to-violet-700";
