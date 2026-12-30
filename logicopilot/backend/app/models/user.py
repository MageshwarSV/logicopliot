from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, JSON, String
from sqlalchemy import false as sa_false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

SUPER_ADMIN = "super_admin"
TENANT_ADMIN = "tenant_admin"
OPERATOR = "operator"
# Cross-tenant, like Super Admin, but scoped to jobs only — no tenant/template/user
# management. Created by Super Admin alone, through its own separate flow (never a
# tenant_admin's operator, never bolted onto the tenant-admin creation screen).
ADMIN = "admin"
# Gate Keeper 2 — a tenant-scoped second sign-off role, created by the Tenant Admin (like
# an operator) rather than the Super Admin. Sees only jobs a GK1 (operator) has already
# submitted for approval, restricted to the shipment modes this user was assigned at
# creation (see User.assigned_modes below).
GK2 = "gk2"
# Tenant-scoped, read-only observer over their own tenant's whole operation — every job,
# every GK1/GK2's work, regardless of who it is assigned to or which modes it covers.
# Created by the Tenant Admin, like operator/gk2. Deliberately granted NO write endpoint
# anywhere (approve/edit/upload/submit) — every action a Manager might want is something to
# ask GK1 or GK2 to do, never something Manager does directly.
MANAGER = "manager"
# Cross-tenant, like Admin, but for the finance team rather than jobs — every tenant's
# usage/billing/invoices, read-only, with exactly one write action (marking an invoice
# paid). Created by Super Admin alone, same as Admin. Never manages tenants or users, never
# sees a single tenant's own operational job data.
SAAS_FINANCE = "saas_finance"
# The native Manager MOBILE app's login, and nothing else — it reaches no web screen and no
# write endpoint anywhere, only the read-only /manager-app/* routes the app itself calls.
#
# A separate role from MANAGER above, deliberately, rather than reusing it: a Manager is
# defined as seeing their tenant's WHOLE operation unrestricted by mode, and these logins are
# the opposite - one company takes several of them, each limited to the shipment types that
# login is meant to watch (one for Sea Import, another for Air Import). Widening Manager to
# carry that restriction would have changed what every existing Manager account can see.
#
# Created by the SUPER ADMIN (not the Tenant Admin, who creates operator/gk2/manager), since
# these are issued per customer company as part of selling the app rather than by the
# customer to their own staff. Tenant-scoped like any other in-tenant role, and its
# assigned_modes are a HARD server-side limit - see require_app_modes in
# app/api/v1/manager_app.py. What the phone's own multi-select picks is only ever a narrowing
# WITHIN that, never a way out of it.
APP_MANAGER = "app_manager"
# Production Support (2026-11-27): cross-tenant like Admin, for Axiora's own support desk -
# sees every customer's jobs, read-only, plus Retry on a FAILED job (ERP entry, or an
# extraction that never finished). Lands on /support. Created by the Super Admin alone.
SUPPORT = "support"
# Sales (2026-12-05): Axiora's own sales team - the sales portal (/sales) and nothing else: no
# customer's jobs, users or settings (get_tenant_scope refuses it). No tenant. Created by the Super Admin.
SALES = "sales"
# Developer (2026-12-18): Axiora's own developers - Production Support's Requirements & Defects
# list and nothing else: no customer's jobs, users or settings (get_tenant_scope refuses it).
# No tenant. Created by the Super Admin, one login per person with their company email.
DEVELOPER = "developer"
ROLES = (SUPER_ADMIN, TENANT_ADMIN, OPERATOR, ADMIN, GK2, MANAGER, SAAS_FINANCE, APP_MANAGER, SUPPORT, SALES,
         DEVELOPER)
# Roles that belong to no tenant (tenant_id NULL).
CROSS_TENANT_ROLES = ("super_admin", "admin", "saas_finance", "support", "sales", "developer")


class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"role IN {ROLES}", name="ck_users_role_valid"),
        CheckConstraint(
            "(role IN ('super_admin', 'admin', 'saas_finance', 'support', 'sales', 'developer') AND tenant_id IS NULL) OR "
            "(role NOT IN ('super_admin', 'admin', 'saas_finance', 'support', 'sales', 'developer') AND tenant_id IS NOT NULL)",
            name="ck_users_tenant_scope",
        ),
    )

    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Self-service Profile fields (see migration j7profile01). avatar_path is relative to
    # settings.uploads_dir; avatar_url below is what the browser actually loads.
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    avatar_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # True for a password someone ELSE chose for this account - set at creation (the creator
    # types a "temporary password" into the create form) and again whenever an admin resets it
    # via update_user's own password field. Forces ProtectedRoute's blocking modal on the
    # frontend until the user sets one of their own via the self-service change-password
    # endpoint, which is the only thing that ever clears it. False for every row that existed
    # before this column did (see its migration's backfill) - this is about a password someone
    # else just handed the user, not retroactively distrusting passwords already in use.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # An operator's own mailbox, polled for documents the same way the tenant's shared inbox
    # is - "gmail" or "zoho". All three are set together or not at all (validated by an IMAP
    # login test before saving) and the password is never stored in the clear.
    mail_provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The EXACT host that answered when this was verified - Zoho runs separate regional
    # data centers (imap.zoho.in, imap.zoho.eu, ...), so "zoho" alone is not enough to
    # reconnect; a row saved before this existed simply has none, and the poller falls
    # back to the global default for that provider.
    mail_host: Mapped[str | None] = mapped_column(String(120), nullable=True)
    mail_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    mail_app_password_encrypted: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # A per-mailbox on/off switch, independent of the system-wide email_pull_paused flag
    # (app/core/system_settings.py) - lets a Super Admin stop just ONE noisy/misconfigured
    # mailbox from the Settings page without pausing every other operator's inbox too.
    # Meaningless (and never shown) for a user with no mailbox connected at all.
    mail_paused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Which shipment modes (see app/core/modes.py::MODES) this user is scoped to. The REAL
    # access-control gate for gk2 (null/empty means they see nothing — a mode must be picked
    # at creation, unlike Tenant.allowed_modes where null/empty means unrestricted); for
    # operator it is only a UI tab-filter convenience — their real access control is still
    # UserTemplateAssignment, untouched by this field. Meaningless for every other role
    # (tenant_admin, super_admin, admin, manager — manager sees every job in-tenant
    # unrestricted, on purpose). Mirrors Tenant.allowed_modes.
    #
    # For app_manager it is an access-control gate exactly as it is for gk2, with the same
    # null/empty meaning (nothing at all), and it is the ONLY thing keeping one mobile login
    # to the shipment types it was issued for. The phone stores its own chosen subset
    # separately; that choice narrows what this already allows and can never widen it.
    assigned_modes: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Which GK1/operator users' jobs a gk2 user is allowed to see/act on, by user id - an
    # independent second dimension from assigned_modes above (that one scopes by template
    # mode, this one scopes by WHO submitted the job). Opposite null semantics on purpose:
    # null/empty here means UNRESTRICTED (every operator's jobs, same as before this field
    # existed) rather than "sees nothing" - assigned_modes is mandatory at creation and has
    # been on every gk2 account since the role existed, so defaulting it to "nothing" was
    # always safe; this field is being added onto gk2 accounts that already exist and already
    # work, and defaulting an untouched row to "sees nothing" would silently break every one
    # of them the moment this column landed. A freshly created gk2 user is still given the
    # full current operator list explicitly (so the box starts all-ticked and genuinely
    # narrows what they see only once the Super Admin unticks someone) - it is only ever
    # None for a row nobody has touched since migration. Meaningless for every other role.
    assigned_operator_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Which jobs this OPERATOR owns when a job arrives with no owner (auto-forwarded pre-alerts):
    # {"clients": [...], "branches": [...], "streams": [...]}, each an empty list = any; the most
    # specific matching rule wins (app/core/job_owner.py). Set by a Tenant Admin or Manager, or by the
    # operator on the phone as "My work" (19 Dec 2026) - it also decides which jobs they see there
    # (app/core/my_work.py).
    job_owner_rule: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # What a MANAGER or TENANT ADMIN looks after (30 Dec 2026): {"streams": ["Sea Export"], "branches": ["MAA"]},
    # no branches = every branch. The Cargora AI phone app shows them only that (app/core/manager_desk.py,
    # my_work.py). NULL = a Tenant Admin sees the whole company; a Manager sees nothing on the managers'
    # screens until it is set. The website is not touched by it (a Manager there works its templates).
    manager_view: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Super Admin's switch (18 Dec 2026): this person sees "Ex-Bond Jobs" under Duplicate Jobs -
    # the Ex-Bond mails THEY sent and each BOE's job number / reason (app/api/v1/exbond_jobs.py).
    exbond_access: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false(),
                                                nullable=False)
    # The last "checklists not sent yet" reminder slot sent to this operator's phone ("2026-12-08T14").
    todo_reminded: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Set only for a user created under a Tenant Admin's custom type (e.g. "Supervisor").
    # `role` above still carries that type's base_role, so every existing role check
    # (require_role, GK2's mode gate, Manager's read-only lock) works completely unchanged;
    # this only adds the type's own name and its own write_enabled rule on top. Never set for
    # a plain Gate Keeper 1/2 or Manager account created directly, nor for tenant_admin/
    # super_admin/admin — custom types exist only for the three tenant-creatable roles.
    user_type_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("user_types.id", ondelete="RESTRICT"), nullable=True
    )

    tenant: Mapped["Tenant | None"] = relationship(back_populates="users")
    user_type: Mapped["UserType | None"] = relationship()

    @property
    def avatar_url(self) -> str | None:
        """The photo's URL, or None. Carries the upload's own timestamp (from avatar_path's file
        name) as ?v=, so a new photo is a new URL and no browser keeps showing the old one."""
        if not self.avatar_path:
            return None
        version = self.avatar_path.rsplit("-", 1)[-1].split(".", 1)[0]
        return f"/api/v1/auth/avatar/{self.id}?v={version}"
