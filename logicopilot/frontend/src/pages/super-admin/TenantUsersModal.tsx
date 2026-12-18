import { useState } from "react";
import axios from "axios";
import { Modal } from "../../components/ui/Modal";
import { Button } from "../../components/ui/Button";
import { Toggle } from "../../components/ui/Toggle";
import { RoleBadge, StatusBadge } from "../../components/ui/Badge";
import { CreateTenantAdminModal } from "./CreateTenantAdminModal";
import { CreateAppLoginModal } from "./CreateAppLoginModal";
import { UserBranchAccessModal } from "./UserBranchAccessModal";
import * as usersApi from "../../api/users";
import * as exbondApi from "../../api/exbondJobs";
import type { User } from "../../types/auth";
import type { Tenant } from "../../types/tenant";

export function TenantUsersModal({
  tenant,
  users,
  onClose,
  onChanged,
}: {
  tenant: Tenant | null;
  users: User[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Creating a tenant admin now happens from within the tenant it belongs to, rather than a
  // generic top-level button on the Super Admin dashboard unaffiliated with any one tenant.
  const [adminModalOpen, setAdminModalOpen] = useState(false);
  const [editAdmin, setEditAdmin] = useState<User | null>(null);
  // Mobile app logins are issued here too, for the same reason tenant admins are: they
  // belong to one company, so they are created from inside it rather than from a
  // top-level button that would then have to ask which company it meant.
  const [appModalOpen, setAppModalOpen] = useState(false);
  const [editAppLogin, setEditAppLogin] = useState<User | null>(null);
  // Which ERP branch logins this user may turn on and off from their own top bar.
  const [branchUser, setBranchUser] = useState<User | null>(null);

  // "Ex-Bond Jobs" under Duplicate Jobs, per person (the Ex-Bond mails they sent). Kept here
  // after a switch so the row shows the new state without reloading every user.
  const [exbond, setExbond] = useState<Record<string, boolean>>({});

  const tenantUsers = tenant ? users.filter((u) => u.tenant_id === tenant.id) : [];

  async function switchExbond(u: User) {
    const next = !(exbond[u.id] ?? !!u.exbond_access);
    setBusyId(u.id);
    setError(null);
    try {
      const saved = await exbondApi.setExbondAccess(u.id, next);
      setExbond((prev) => ({ ...prev, [u.id]: saved }));
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not save." : "Could not save.");
    } finally {
      setBusyId(null);
    }
  }

  async function remove(u: User) {
    setBusyId(u.id);
    setError(null);
    try {
      await usersApi.deleteUser(u.id);
      setConfirmId(null);
      onChanged();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not delete.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <Modal open={tenant !== null} onClose={onClose} title={tenant ? `Users — ${tenant.name}` : "Users"} maxWidth="max-w-2xl">
      {error && (
        <div className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300">
          {error}
        </div>
      )}
      <div className="mb-3 flex flex-wrap justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={() => { setEditAppLogin(null); setAppModalOpen(true); }}>
          + New App Login
        </Button>
        <Button size="sm" onClick={() => { setEditAdmin(null); setAdminModalOpen(true); }}>
          + New Tenant Admin
        </Button>
      </div>
      <div className="flex max-h-[60vh] flex-col gap-2 overflow-y-auto">
        {tenantUsers.length === 0 && <p className="text-sm text-slate-400">No users under this tenant yet.</p>}
        {tenantUsers.map((u) => (
          <div key={u.id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-800">
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">{u.full_name}</p>
              <p className="truncate text-xs text-slate-500">{u.email}</p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <RoleBadge role={u.role} />
              <StatusBadge isActive={u.is_active} />
              <Button size="sm" variant="ghost" onClick={() => setBranchUser(u)}>
                ERP Branch
              </Button>
              {u.role !== "app_manager" && (
                <span className="flex items-center gap-1.5 text-xs text-slate-500" title="Shows Ex-Bond Jobs (the Ex-Bond mails this person sent) under Duplicate Jobs">
                  Ex-Bond
                  <Toggle checked={exbond[u.id] ?? !!u.exbond_access} onChange={() => switchExbond(u)}
                    disabled={busyId === u.id} label={`Ex-Bond Jobs for ${u.full_name}`} />
                </span>
              )}
              {u.role === "tenant_admin" && (
                <Button size="sm" variant="ghost" onClick={() => { setEditAdmin(u); setAdminModalOpen(true); }}>
                  Edit
                </Button>
              )}
              {u.role === "app_manager" && (
                <Button size="sm" variant="ghost" onClick={() => { setEditAppLogin(u); setAppModalOpen(true); }}>
                  Edit
                </Button>
              )}
              {confirmId === u.id ? (
                <>
                  <span className="text-xs text-rose-600">Delete + all their jobs?</span>
                  <Button size="sm" variant="danger" onClick={() => remove(u)} isLoading={busyId === u.id}>Yes</Button>
                  <Button size="sm" variant="ghost" onClick={() => setConfirmId(null)}>No</Button>
                </>
              ) : (
                <Button size="sm" variant="ghost" onClick={() => setConfirmId(u.id)}>Delete</Button>
              )}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs text-slate-400">
        Deleting a tenant admin also removes the operators they created and all related jobs.
      </p>

      <UserBranchAccessModal user={branchUser} onClose={() => setBranchUser(null)} />

      {tenant && (
        <CreateAppLoginModal
          open={appModalOpen}
          onClose={() => {
            setAppModalOpen(false);
            setEditAppLogin(null);
          }}
          tenant={tenant}
          editUser={editAppLogin}
          onCreated={() => {
            setAppModalOpen(false);
            setEditAppLogin(null);
            onChanged();
          }}
        />
      )}

      {tenant && (
        <CreateTenantAdminModal
          open={adminModalOpen}
          onClose={() => {
            setAdminModalOpen(false);
            setEditAdmin(null);
          }}
          tenants={[tenant]}
          editUser={editAdmin}
          onCreated={() => {
            setAdminModalOpen(false);
            setEditAdmin(null);
            onChanged();
          }}
        />
      )}
    </Modal>
  );
}
