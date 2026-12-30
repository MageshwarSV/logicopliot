from datetime import datetime

from sqlalchemy import Boolean, DateTime, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Tenant(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Which transport modes (see app/core/modes.py) this client is licensed for — a template
    # can only be tagged with one of these. Empty/null = unrestricted (backward compatible
    # with every tenant that existed before this was added), same rule UserTemplateAssignment
    # already uses: no rows recorded means no restriction.
    allowed_modes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Set on the Tenant Admin's "Masters" page: whether operator/gk2/manager users in this tenant
    # get the normal read-and-write workflow, or are locked to read-only.
    # Shape: {"operator": bool, "gk2": bool, "manager": bool} — a missing key or a null column
    # means read-and-write, so every tenant that existed before this was added is unaffected.
    # (Until 2026-12-06 Manager was always read-only and never appeared here.)
    role_write_enabled: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Set on the Tenant Admin's "Masters" page: whether a job of a given shipment type (a
    # MODES string, e.g. "Sea Import") must go through a GK2 user's review before the real ERP
    # submission runs. Shape: {"Sea Import": bool, ...} - a missing key, or a null column,
    # means GK2 IS required, so every tenant/mode combination that existed before this was
    # added keeps behaving exactly as it always has. False for a mode: GK1's own Final Submit
    # for Approval goes straight into the real ERP submission instead of landing in a GK2's
    # "Pending for GK2" queue - see submit_for_gk2_approval/Job.gk2_skipped.
    gk2_required_by_mode: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Auto ERP Submission (app/core/auto_erp.py). auto_erp_allowed is the SaaS Admin's switch:
    # off = the tenant cannot use it at all. auto_erp_rules is the Tenant Admin's per template:
    # {template_group_id: {"enabled": bool, "branches": [str]}} - empty branches = every branch.
    # A template with no entry, or a tenant not allowed, keeps the normal manual review.
    auto_erp_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The Bond documents pack (Note for Order, transfer FORM, Space Certificate) for a
    # warehoused import. Off until a Tenant Admin turns it on in Master Data > Bonded
    # Warehouses: only a few customers ever move goods to their own private bonded warehouse.
    bond_documents_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                         server_default="false")
    # Office printing (app/core/printing.py). print_allowed is the SaaS Admin's switch (off = no
    # printing at all for this customer); auto_print_enabled and print_cover_sheet are the Tenant
    # Admin's: automatic printing on/off, and a cover sheet (assigned user, job) before each set.
    print_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auto_print_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    print_cover_sheet: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # When automatic printing was last switched on: only jobs that reach their print moment after
    # this are printed, so switching it on never prints the backlog.
    auto_print_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    auto_erp_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Skill Studio phase 7 (app/core/skill_apply.py): off = approved skills are only previewed
    # (checked against the ERP's final values); on = they set values in this customer's ERP Excel.
    # One switch per kind of skill, flipped by the Cargora team in Skill Studio > Learn & apply:
    # skills_apply_enabled = CREATED skills (taught by a person), skills_apply_learned_enabled =
    # CARGORA-LEARNED skills (suggested from ERP corrections, then approved).
    skills_apply_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                       server_default="false")
    skills_apply_learned_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                               server_default="false")
    # My Skills (app/api/v1/my_skills.py): on = this customer's Tenant Admin sees its own skills and
    # tests, approves and switches applying on / off itself. Allowed by the Cargora team; off by default.
    skills_customer_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                         server_default="false")
    # Skills from Checklists (app/api/v1/checklist_compare.py): on = the customer's Tenant Admin,
    # Manager and Operators get the menu to compare Cargora's jobs with the final ERP checklists.
    # Only the SaaS Admin switches it (Skill Studio > Customer access); off by default.
    checklist_skills_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                           server_default="false")
    # The ERP script that downloads a job's LATEST checklist (no login steps - it runs on the branch's
    # existing login, app/core/checklist_latest.py). Chosen by the SaaS Admin in Customer access; None = not set.
    checklist_latest_script_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The one key that gets this tenant's IRN Pending link working (see
    # app/api/v1/public_irn.py) - generated once from the Super Admin dashboard's "Generate
    # Link" button and never rotated automatically, so a link already handed out keeps
    # working. Null until generated; unique so one key never resolves to two tenants.
    irn_pending_access_key: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    # Billing details printed on the customer's Cargora tax invoice (Bill To / Ship To / place of
    # supply) - entered by SaaS Finance on the customer's page. Kept here, not on
    # TenantBillingConfig, so saving an address can never start invoicing by itself.
    billing_legal_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    billing_gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    billing_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    billing_state_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    billing_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    billing_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Invoice email: billing_email is the To (comma-separated for several); this is the CC.
    billing_email_cc: Mapped[str | None] = mapped_column(Text, nullable=True)
    billing_ship_to: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Head office city, shown under the tenant's name on the Super Admin Tenants screen (the state
    # shown there is billing_state_name, the same one the tax invoice uses).
    hq_city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Where this tenant's importer / exporter master (ERP Master Data - Importer) lives:
    # "template" = one copy per template (the original design, kept for existing tenants until
    # they are moved); "tenant" = ONE list for the whole tenant, shared by every template
    # (app/core/party_master.py). Set by the SaaS Admin.
    # A tenant created from 21 Dec 2026 starts on one shared list (the party standard,
    # app/core/party_standard.py); existing tenants keep what they have (server_default).
    party_master_scope: Mapped[str] = mapped_column(String(10), nullable=False, default="tenant",
                                                    server_default="template")

    # The company printed at the top of this tenant's job dockets: {"name", "short_name",
    # "address_lines": [...], "email", "website", "phone", "logo": "data:image/...;base64,..."}.
    # NULL = the docket's own built-in letterhead (4S's), exactly as before (5WAY, 24 Dec 2026).
    docket_letterhead: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The managers' screens of the Cargora AI phone app (app/core/manager_desk.py): {"on": true, "limits": {...},
    # "words": {...}}. NULL = off, a manager keeps the operator screens.
    manager_app: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    users: Mapped[list["User"]] = relationship(back_populates="tenant")
