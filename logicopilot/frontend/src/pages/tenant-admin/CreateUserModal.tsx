import { useEffect, useMemo, useState, type FormEvent } from "react";
import axios from "axios";
import { Modal } from "../../components/ui/Modal";
import { Input } from "../../components/ui/Input";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Alert";
import * as usersApi from "../../api/users";
import * as jobsApi from "../../api/jobs";
import * as userTypesApi from "../../api/userTypes";
import * as printingApi from "../../api/printing";
import type { OfficePrinter, PrintProfile } from "../../api/printing";
import { customTypeIdOf, selectionFor, type TypeSelection, type UserType } from "../../api/userTypes";
import type { Role, User } from "../../types/auth";
import { PlaneIcon, ShipIcon } from "../../components/ui/icons";

type CreatableRole = "operator" | "gk2" | "manager" | "tenant_admin";

// One working role, Operator (2026-12-23): Gate Keeper 2 is retired - no new GK2 accounts.
const ROLE_OPTIONS: { value: CreatableRole; label: string }[] = [
  { value: "operator", label: "Operator" },
  { value: "manager", label: "Manager" },
  { value: "tenant_admin", label: "Tenant Admin" },
];

/** One consolidated form for every user type a Tenant Admin creates — a type picker at the
 *  top swaps in the fields that type's underlying role actually needs, instead of three
 *  separate modals. The picker lists the 3 built-in roles plus any custom type this Tenant
 *  Admin created on Masters (e.g. "Supervisor") — picking one still shows exactly the same
 *  fields as its underlying role, since that's what actually drives access. */
export function CreateUserModal({
  open,
  onClose,
  onCreated,
  editUser = null,
  initialRole = "operator",
}: {
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
  editUser?: User | null;
  /** Which type to preselect for a NEW user — e.g. the Users page passes whichever type is
   *  currently selected there ("operator" or `custom:<id>`). Ignored once editUser is set
   *  (its own type always wins). */
  initialRole?: TypeSelection;
}) {
  const isEdit = !!editUser;
  const [userTypes, setUserTypes] = useState<UserType[]>([]);
  const [selection, setSelection] = useState<TypeSelection>(initialRole);
  const customId = customTypeIdOf(selection);
  const selectedCustom = customId ? userTypes.find((t) => t.id === customId) : undefined;
  const role: CreatableRole = selectedCustom ? selectedCustom.base_role : (selection as CreatableRole);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Gate Keeper 1 (operator) only: real access control (templates) + an optional tab-filter
  // (modes). Mailbox connection lives on its own, standalone Email Puller screen now (Super
  // Admin > Settings > Email Puller) - connecting mail is no longer part of creating a user.
  const [templates, setTemplates] = useState<jobsApi.AvailableGroup[]>([]);
  const [selectedTemplates, setSelectedTemplates] = useState<string[]>([]);

  // Shipment modes are no longer picked separately (2026-11-28): every template belongs to one
  // mode, so the modes are worked out from the templates picked below and saved exactly as
  // before - Gate Keeper 1: the Jobs-page tabs (none picked = every tab); Gate Keeper 2: the real
  // access gate (at least one). An existing user's saved modes preselect their templates.
  const [editModes, setEditModes] = useState<string[]>([]);

  // Gate Keeper 2 only: a second, independent narrowing — which operators' jobs this account
  // sees at all. Starts with every CURRENT operator ticked (both for a brand-new account and
  // for an existing one nobody has ever scoped, i.e. assigned_operator_ids is null) so the box
  // only actually narrows anything once the Tenant Admin unticks someone.
  const [operators, setOperators] = useState<User[]>([]);
  const [selectedOperatorIds, setSelectedOperatorIds] = useState<string[]>([]);

  function toggleOperator(id: string) {
    setSelectedOperatorIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  useEffect(() => {
    if (!open) return;
    jobsApi
      .listAvailableGroups()
      .then((gs) => setTemplates(gs.filter((g) => g.status === "approved")))
      .catch(() => setTemplates([]));
    userTypesApi.listUserTypes().then(setUserTypes).catch(() => setUserTypes([]));
    usersApi
      .listUsers()
      .then((users) => {
        const ops = users.filter((u) => u.role === "operator");
        setOperators(ops);
        // null/undefined (never scoped, or a brand-new account) means "every operator" -
        // resolved here, once the real operator list is in hand, rather than left as an
        // empty box that would misleadingly read as "nobody".
        setSelectedOperatorIds(editUser?.assigned_operator_ids ?? ops.map((o) => o.id));
      })
      .catch(() => setOperators([]));
    if (editUser) {
      setSelection(selectionFor(editUser.user_type_id, editUser.role));
      setFullName(editUser.full_name);
      setEmail(editUser.email);
      setPassword("");
      setEditModes(editUser.modes ?? []);
      if (editUser.role === "operator" || editUser.role === "manager") {
        usersApi.getUserTemplates(editUser.id).then(setSelectedTemplates).catch(() => setSelectedTemplates([]));
      }
    } else {
      setSelection(initialRole);
      setFullName("");
      setEmail("");
      setPassword("");
      setSelectedTemplates([]);
      setEditModes([]);
    }
    setError(null);
  }, [open, editUser, initialRole]);

  // Gate Keeper 2: an existing account's modes tick every template of those modes.
  useEffect(() => {
    if (editUser?.role === "gk2" && templates.length) {
      setSelectedTemplates(templates.filter((t) => t.mode && editModes.includes(t.mode)).map((t) => t.id));
    }
  }, [editUser, editModes, templates]);

  const modeOf = (id: string) => templates.find((t) => t.id === id)?.mode ?? null;
  const modes = useMemo(
    () => Array.from(new Set(selectedTemplates.map(modeOf).filter((m): m is string => !!m))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [selectedTemplates, templates],
  );

  function toggleTemplate(id: string) {
    setSelectedTemplates((prev) => {
      const on = !prev.includes(id);
      // Gate Keeper 2 reviews by MODE, so every template of that mode comes along - the screen
      // never shows less access than the account really has.
      const ids = role === "gk2" ? templates.filter((t) => t.mode && t.mode === modeOf(id)).map((t) => t.id) : [id];
      const ofMode = ids.length ? ids : [id];
      return on ? Array.from(new Set([...prev, ...ofMode])) : prev.filter((x) => !ofMode.includes(x));
    });
  }

  // Office printing (P3): this user's own print settings - only when editing an operator / GK2
  // of a company that has office printing allowed. Saved with the user (separate call).
  const [printPrinters, setPrintPrinters] = useState<OfficePrinter[] | null>(null);
  const [printProfile, setPrintProfile] = useState<PrintProfile | null>(null);
  const [printOriginal, setPrintOriginal] = useState<string>("");
  useEffect(() => {
    setPrintPrinters(null);
    setPrintProfile(null);
    if (!open || !editUser || (editUser.role !== "operator" && editUser.role !== "gk2")) return;
    let alive = true;
    (async () => {
      try {
        const st = await printingApi.getSettings();
        if (!st.allowed) return;
        const [ps, people] = await Promise.all([printingApi.listPrinters(), printingApi.listPeople()]);
        const row = people.rows.find((r) => r.key === editUser.id);
        if (!alive || !row) return;
        const prof: PrintProfile = { auto_print: row.auto_print, print_when: row.print_when, printer_id: row.printer_id,
          desk: row.desk, copies: row.copies, hours_from: row.hours_from, hours_to: row.hours_to };
        setPrintPrinters(ps.filter((x) => x.active));
        setPrintProfile(prof);
        setPrintOriginal(JSON.stringify(prof));
      } catch { /* printing not available for this admin - section stays hidden */ }
    })();
    return () => { alive = false; };
  }, [open, editUser]);
  const setPrint = (patch: Partial<PrintProfile>) => setPrintProfile((p) => (p ? { ...p, ...patch } : p));

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);

    if (role === "gk2" && modes.length === 0) {
      setError("Pick at least one template for this user to review.");
      return;
    }
    if (role === "manager" && selectedTemplates.length === 0) {
      setError("Pick at least one template for this Manager.");
      return;
    }
    if (role === "tenant_admin" && editUser?.role !== "tenant_admin" && !window.confirm(
      `Make ${fullName || "this user"} a Tenant Admin?\n\nThey get the same full access as you: every user, template, job and setting of your company. Only the Cargora team can change or remove a Tenant Admin after this.`)) {
      return;
    }

    setIsSubmitting(true);
    try {
      if (isEdit && editUser) {
        await usersApi.updateUser(editUser.id, {
          full_name: fullName,
          ...(email.trim() && email.trim() !== editUser.email ? { email: email.trim() } : {}),
          ...(password ? { password } : {}),
          ...(role === "operator" || role === "gk2" || role === "manager" ? { modes } : {}),
          ...(role === "operator" || role === "manager" ? { template_ids: selectedTemplates } : {}),
          ...(role === "gk2" ? { assigned_operator_ids: selectedOperatorIds } : {}),
          ...(role !== editUser.role ? { role } : {}),
        });
        if (printProfile && JSON.stringify(printProfile) !== printOriginal) {
          try {
            await printingApi.savePerson(editUser.id, printProfile);
          } catch (e) {
            setError(`The user was saved, but not the printing settings: ${
              axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "try again"}`);
            return;
          }
        }
      } else {
        await usersApi.createUser({
          email, password, full_name: fullName, role: role as Role,
          ...(selectedCustom ? { user_type_id: selectedCustom.id } : {}),
          ...(role === "operator" || role === "gk2" || role === "manager" ? { modes } : {}),
          ...(role === "operator" || role === "manager" ? { template_ids: selectedTemplates } : {}),
          ...(role === "gk2" ? { assigned_operator_ids: selectedOperatorIds } : {}),
        });
      }
      onCreated();
    } catch (err) {
      if (axios.isAxiosError(err)) {
        setError(err.response?.data?.detail ?? "Could not save this user.");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  const typeLabel = selectedCustom
    ? selectedCustom.name
    : ROLE_OPTIONS.find((r) => r.value === role)?.label ?? "User";
  const title = isEdit ? `Edit ${typeLabel}` : "New User";

  return (
    <Modal open={open} onClose={onClose} title={title}>
      <form className="flex flex-col gap-4" onSubmit={handleSubmit}>
        <div>
          <p className="mb-1.5 text-sm font-medium text-slate-700 dark:text-slate-300">Role</p>
          {isEdit ? (
            // A user can be moved between the three built-in types (2026-12-06); a custom type is
            // kept only while its own base role is kept.
            <>
              <select
                value={selection}
                onChange={(e) => setSelection(e.target.value as TypeSelection)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              >
                {editUser?.user_type_id && selectedCustom && <option value={selection}>{selectedCustom.name}</option>}
                {ROLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              {editUser && role !== editUser.role && (
                <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-300">
                  The role changes to {ROLE_OPTIONS.find((r) => r.value === role)?.label} when you save.
                  {role === "manager" ? " Pick the templates this Manager works on below." : ""}
                  {role === "gk2" ? " Pick the templates this user reviews below." : ""}
                </p>
              )}
              {role === "tenant_admin" && <TenantAdminNote />}
            </>
          ) : (
            <select
              value={selection}
              onChange={(e) => setSelection(e.target.value as TypeSelection)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <optgroup label="Built-in">
                {ROLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </optgroup>
              {userTypes.length > 0 && (
                <optgroup label="Custom types">
                  {userTypes.map((t) => (
                    <option key={t.id} value={`custom:${t.id}`}>{t.name}</option>
                  ))}
                </optgroup>
              )}
            </select>
          )}
          {!isEdit && role === "tenant_admin" && <TenantAdminNote />}
        </div>

        <Input label="Full name" value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Jane Doe" required />
        <Input label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="user@company.com" required />
        <Input
          label={isEdit ? "New password (leave blank to keep current)" : "Temporary password"}
          type="text"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder={isEdit ? "Leave blank to keep" : "At least 8 characters"}
          minLength={isEdit ? undefined : 8}
          required={!isEdit}
        />

        {(role === "operator" || role === "gk2" || role === "manager") && (
          <section className="rounded-xl border border-slate-200 bg-slate-50/60 p-3 dark:border-slate-700 dark:bg-slate-800/40">
            <div className="mb-2 flex items-start justify-between gap-3">
              <div>
                <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">
                  {role === "gk2" ? "Templates this user reviews" : "Templates this user works on"}
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {role === "gk2"
                    ? "Jobs of these templates, waiting for Gate Keeper 2 approval, show in this user's queue."
                    : role === "manager"
                      ? "Pick at least one. The Manager sees and works only the jobs of these templates."
                      : "Leave all unticked to allow every template."}
                </p>
              </div>
              {templates.length > 1 && (
                <div className="flex shrink-0 gap-2 text-xs font-semibold">
                  <button type="button" onClick={() => setSelectedTemplates(templates.map((t) => t.id))} className="text-brand-600 hover:underline dark:text-brand-400">Select all</button>
                  <button type="button" onClick={() => setSelectedTemplates([])} className="text-slate-500 hover:underline">Clear</button>
                </div>
              )}
            </div>
            {templates.length === 0 ? (
              <p className="text-xs text-slate-400">No approved templates yet — approve one under Data Transformation first.</p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                {templates.map((t) => {
                  const on = selectedTemplates.includes(t.id);
                  const air = (t.mode ?? "").toLowerCase().startsWith("air");
                  const Icon = air ? PlaneIcon : ShipIcon;
                  return (
                    <button key={t.id} type="button" onClick={() => toggleTemplate(t.id)} aria-pressed={on}
                      className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition ${on
                        ? "border-brand-500 bg-white ring-2 ring-brand-500/20 dark:bg-slate-900"
                        : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-700 dark:bg-slate-900"}`}>
                      <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${air
                        ? "bg-cyan-50 text-cyan-600 dark:bg-cyan-500/10 dark:text-cyan-300"
                        : "bg-teal-50 text-teal-600 dark:bg-teal-500/10 dark:text-teal-300"}`}>
                        <Icon className="h-4 w-4" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium text-slate-900 dark:text-slate-100">{t.name}</span>
                        <span className="block text-xs text-slate-500 dark:text-slate-400">{t.mode || "No shipment mode"}</span>
                      </span>
                      <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md border text-[11px] font-bold ${on
                        ? "border-brand-600 bg-brand-600 text-white" : "border-slate-300 text-transparent dark:border-slate-600"}`}>✓</span>
                    </button>
                  );
                })}
              </div>
            )}
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
              {role === "gk2"
                ? (modes.length ? <>Reviews: <b className="text-slate-700 dark:text-slate-200">{modes.join(", ")}</b></> : "Pick at least one.")
                : (modes.length ? <>Jobs page tabs: <b className="text-slate-700 dark:text-slate-200">{modes.join(", ")}</b></>
                  : role === "manager" ? "Pick at least one." : "Jobs page: every tab, every template.")}
            </p>
          </section>
        )}

        {role === "gk2" && (
          <div>
            <p className="mb-1.5 text-sm font-medium text-slate-700 dark:text-slate-300">
              Operators whose jobs this user reviews
            </p>
            <p className="mb-2 text-xs text-slate-400 dark:text-slate-500">
              Starts with every operator ticked. Untick someone to stop their jobs showing in
              this user's queue — you can change this anytime.
            </p>
            {operators.length === 0 ? (
              <p className="text-xs text-slate-400">No Operator accounts yet.</p>
            ) : (
              <div className="flex max-h-40 flex-col gap-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                {operators.map((op) => (
                  <label key={op.id} className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                    <input
                      type="checkbox"
                      checked={selectedOperatorIds.includes(op.id)}
                      onChange={() => toggleOperator(op.id)}
                    />
                    {op.full_name} <span className="text-xs text-slate-400">({op.email})</span>
                  </label>
                ))}
              </div>
            )}
          </div>
        )}

        {role === "manager" && (
          <p className="text-xs text-slate-400">
            A Manager works the jobs of the templates picked above, as an Operator does, and also
            gets Productivity & Growth and User Job Summary.
          </p>
        )}

        {printProfile && printPrinters && (
          <div className="rounded-xl border border-violet-200 bg-violet-50/40 p-4 dark:border-violet-500/30 dark:bg-violet-500/5">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">🖨 Printing</p>
                <p className="text-xs text-slate-500">Jobs assigned to this user print automatically, once, on this printer.</p>
              </div>
              <label className="flex shrink-0 items-center gap-2 whitespace-nowrap text-sm font-medium text-slate-700 dark:text-slate-200">
                <input type="checkbox" checked={printProfile.auto_print} onChange={(e) => setPrint({ auto_print: e.target.checked })} />
                Auto print
              </label>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <label className="text-xs font-medium text-slate-600 dark:text-slate-300">When
                <select className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" value={printProfile.print_when}
                  onChange={(e) => setPrint({ print_when: e.target.value as PrintProfile["print_when"] })}>
                  {Object.entries(printingApi.PRINT_WHEN_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              <label className="text-xs font-medium text-slate-600 dark:text-slate-300">Printer
                <select className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" value={printProfile.printer_id ?? ""}
                  onChange={(e) => setPrint({ printer_id: e.target.value || null })}>
                  <option value="">— none —</option>
                  {printPrinters.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </label>
              <label className="col-span-2 text-xs font-medium text-slate-600 dark:text-slate-300">Desk / location (printed on the cover sheet)
                <input className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" maxLength={120} value={printProfile.desk} placeholder="1st floor, Row B"
                  onChange={(e) => setPrint({ desk: e.target.value })} />
              </label>
              <label className="text-xs font-medium text-slate-600 dark:text-slate-300">Copies
                <select className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" value={printProfile.copies ?? ""}
                  onChange={(e) => setPrint({ copies: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">Printer default</option>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
              <div className="col-span-2 text-xs font-medium text-slate-600 dark:text-slate-300">Print hours (empty = any time)
                <div className="mt-1 flex items-center gap-2">
                  <input type="time" className="w-36 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" value={printProfile.hours_from} onChange={(e) => setPrint({ hours_from: e.target.value })} />
                  <span className="text-slate-400">–</span>
                  <input type="time" className="w-36 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" value={printProfile.hours_to} onChange={(e) => setPrint({ hours_to: e.target.value })} />
                </div>
              </div>
            </div>
          </div>
        )}
        {error && <Alert>{error}</Alert>}
        <Button type="submit" isLoading={isSubmitting} className="mt-1">
          {isEdit ? "Save changes" : "Create user"}
        </Button>
      </form>
    </Modal>
  );
}

/** Shown when Tenant Admin is picked: what that role gets, and that only Cargora can undo it. */
function TenantAdminNote() {
  return (
    <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-300">
      A Tenant Admin has the same full access as you - every user, template, job and setting of your company.
      No templates or shipment types to pick. After saving, only the Cargora team can change, disable or remove a Tenant Admin.
    </p>
  );
}
