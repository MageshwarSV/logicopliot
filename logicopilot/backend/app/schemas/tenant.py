from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


from pydantic import EmailStr


class TenantCreate(BaseModel):
    name: str
    region: str | None = None
    currency: str | None = None
    # Head office city and state (the state is the one the tax invoice uses - billing_state_*).
    hq_city: str | None = None
    billing_state_code: str | None = None
    # Which transport modes (app/core/modes.py) this client is licensed for. Empty/omitted =
    # unrestricted — every template creation offers all of them, same as before this existed.
    allowed_modes: list[str] | None = None
    # Optional: create the tenant's admin login in the same step.
    admin_full_name: str | None = None
    admin_email: EmailStr | None = None
    admin_password: str | None = None


class TenantUpdate(BaseModel):
    # A Tenant Admin calls this from their own "Shipment Type" page to manage which modes
    # THEIR tenant is licensed for; a Super Admin can also use it for the same tenant-level
    # field. Empty list = unrestricted, same meaning as at creation.
    allowed_modes: list[str] | None = None
    # Set from the "Masters" page: {"operator": bool, "gk2": bool} — False locks that role's
    # users in this tenant to read-only. A key not being present leaves that role's current
    # setting unchanged (a bare {} or omitting the field entirely is a no-op, not a reset).
    role_write_enabled: dict[str, bool] | None = None
    # Set from the "Masters" page: {"Sea Import": bool, ...}, keyed by MODES. False for a mode
    # means a job of that shipment type skips GK2 review entirely once GK1 approves it - same
    # merge-not-replace contract as role_write_enabled.
    gk2_required_by_mode: dict[str, bool] | None = None
    # Super Admin only (Tenants > Edit tenant): the name, head office city, and the address and
    # state - the same address / state the tax invoice prints (billing_*), so they stay one value.
    name: str | None = None
    hq_city: str | None = None
    billing_address: str | None = None
    billing_state_code: str | None = None
    # Super Admin only: "template" (importer master kept per template - today's default) or
    # "tenant" (one importer master shared by all the tenant's templates; app/core/party_master.py).
    party_master_scope: str | None = Field(default=None, pattern="^(template|tenant)$")


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    region: str | None
    currency: str | None
    is_active: bool
    allowed_modes: list[str] | None = None
    role_write_enabled: dict[str, bool] | None = None
    gk2_required_by_mode: dict[str, bool] | None = None
    irn_pending_access_key: str | None = None
    # Read-only, for the Tenants screen's feature badges (set elsewhere: Auto ERP / Printing panels).
    auto_erp_allowed: bool = False
    print_allowed: bool = False
    hq_city: str | None = None
    billing_state_name: str | None = None
    billing_state_code: str | None = None
    billing_address: str | None = None
    party_master_scope: str = "template"
    # Shown under the name on the Tenants screen ("Created: 02-Dec-2026").
    created_at: datetime | None = None


TRACKCONTAINER_PLANS = ("starter", "professional")


class TenantBillingConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    platform_plan: str = "monthly"
    cargora_monthly_fee: float
    special_price_until: str | None = None
    plan_start_date: str | None = None
    cargora_tier1_rate_per_page: float
    cargora_tier1_page_limit: int
    cargora_tier2_rate_per_page: float
    trackcontainer_plan: str | None
    trackcontainer_starter_price: float
    trackcontainer_starter_container_limit: int
    trackcontainer_professional_price: float
    trackcontainer_professional_container_limit: int
    gst_percent: float
    billing_start_date: str | None
    # OOC Copy Automation: charge per OOC copy sent (1.00 standard, 0 = free).
    ooc_copy_rate: float = 1.0
    # Add-on billing: "off" | "usage", from addon_start_date (Ex-Bond ₹ per ERP entry, Bond Documents ₹ per page).
    addon_billing: str = "off"
    addon_start_date: str | None = None
    exbond_entry_rate: float = 10.0
    bond_page_rate: float = 2.5
    # The standard plans (app/core/billing.py PLATFORM_PLANS), for the pricing screens.
    platform_plans: list[dict] = []


class TenantBillingConfigUpdate(BaseModel):
    # All optional — only provided fields are changed. A field left out keeps its current
    # (or default) value rather than being reset, so editing one number never clobbers the rest.
    platform_plan: str | None = None
    cargora_monthly_fee: float | None = None
    # "" clears it; YYYY-MM-DD sets it.
    special_price_until: str | None = None
    # When the plan began; set automatically to the 1st of this month when platform_plan changes
    # and this is not sent.
    plan_start_date: str | None = None
    cargora_tier1_rate_per_page: float | None = None
    cargora_tier1_page_limit: int | None = None
    cargora_tier2_rate_per_page: float | None = None
    # null = not subscribed to TrackContainer at all.
    trackcontainer_plan: str | None = None
    trackcontainer_starter_price: float | None = None
    trackcontainer_starter_container_limit: int | None = None
    trackcontainer_professional_price: float | None = None
    trackcontainer_professional_container_limit: int | None = None
    gst_percent: float | None = None
    # YYYY-MM-DD, or null to clear it back to "no proration". See the model's own docstring.
    billing_start_date: str | None = None
    ooc_copy_rate: float | None = Field(default=None, ge=0, le=100)
    addon_billing: Literal["off", "usage"] | None = None
    # "" clears it; YYYY-MM-DD sets it.
    addon_start_date: str | None = None
    exbond_entry_rate: float | None = Field(default=None, ge=0, le=1000)
    bond_page_rate: float | None = Field(default=None, ge=0, le=100)


class TenantExtractionConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    extraction_paused: bool
    openai_key_mode: str


class TenantExtractionConfigUpdate(BaseModel):
    extraction_paused: bool | None = None
    openai_key_mode: str | None = None


class TenantOpenAIKeyOut(BaseModel):
    id: str
    label: str
    is_active: bool
    sort_order: int


class TenantOpenAIKeyIn(BaseModel):
    label: str
    api_key: str


class TenantOpenAIKeyActiveIn(BaseModel):
    is_active: bool


class ShipmentTypeUsageOut(BaseModel):
    shipment_type: str
    jobs: int
    pages: int


class BillingUsageOut(BaseModel):
    """Usage + bill breakdown for one calendar month. is_finalized tells the frontend whether
    this is the live, still-accumulating current month or a permanent, already-raised invoice's
    own numbers (in which case invoice_id/invoice_number/status are also set)."""
    month: str  # YYYY-MM
    is_finalized: bool
    # Set for the Today / This week views (YYYY-MM-DD, India time): the usage figures cover only
    # this window; the bill amounts are still the whole month's.
    range_from: str | None = None
    range_to: str | None = None
    # OOC copies sent (each charged at its rate) - in usage_charges. range_ooc_copies: the Today / This
    # week window's copies (the amounts stay the month's).
    ooc_copies: int = 0
    ooc_rate: float = 0.0
    ooc_amount: float = 0.0
    range_ooc_copies: int | None = None
    exbond_entries: int = 0
    exbond_rate: float = 0.0
    exbond_amount: float = 0.0
    bond_pages: int = 0
    bond_page_rate: float = 0.0
    bond_amount: float = 0.0
    invoice_id: str | None = None
    invoice_number: str | None = None
    status: str | None = None

    total_jobs: int
    total_pages: int
    by_shipment_type: list[ShipmentTypeUsageOut]

    # Of total_pages: this job's own first-time processing vs an explicit reclassify-triggered
    # re-run - see BillablePageEvent.is_rerun's own docstring. None on a finalized (past-month,
    # read from a stored Invoice) response - that breakdown was never recorded on older
    # invoices, only on the live ledger this field is computed from.
    pages_original: int | None = None
    pages_rerun: int | None = None
    # Read live from current job/document state, not the permanent ledger - see
    # UsageResult.final_classified_pages' own docstring for why these can drift slightly from
    # pages_original. None on a finalized response, same reason as above.
    final_classified_pages: int | None = None
    final_unclassified_pages: int | None = None
    # Of the jobs billed this period, how many still exist vs have been hard-deleted since -
    # a different count from total_jobs above (scoped by billing-event date, not job creation
    # date). None on a finalized response, same reason as above.
    active_jobs_billed: int | None = None
    deleted_jobs_billed: int | None = None
    # pages_original minus whatever is still classified/unclassified live - see
    # JobBillingRowOut.deleted_pages' own docstring for the same idea per job. None on a
    # finalized response, same reason as above.
    deleted_pages: int | None = None

    platform_fee: float
    platform_fee_billed_days: int
    platform_fee_month_days: int
    # monthly / quarterly / semi_annual / annual and the months the platform fee covers - None on
    # an invoice raised before plans existed (all monthly).
    platform_plan: str | None = None
    platform_cycle_start: str | None = None
    platform_cycle_end: str | None = None
    tier1_rate: float
    tier1_pages: int
    tier1_amount: float
    tier2_rate: float
    tier2_pages: int
    tier2_amount: float
    # Not Required pages (see final_unclassified_pages), billed at a flat rate instead of
    # Tier 1/2 - not counted in tier1_pages/tier2_pages above.
    not_required_rate: float
    not_required_pages: int
    not_required_amount: float
    usage_charges: float
    subtotal: float
    gst_percent: float
    gst_amount: float
    total_amount: float
    # False before the customer's go-live date (billing_start_date) or when none is set yet -
    # nothing is billed (app/core/billing.billing_started).
    billing_started: bool = True


class JobBillingRowOut(BaseModel):
    """One row of the Billing & Usage page's own per-job table - see
    app.core.billing.JobBillingRow's own docstring for exactly what each field means and where
    it comes from (the permanent ledger vs the job's own current live state)."""
    job_id: str
    job_reference: str
    shipment_type: str
    status: str
    started_at: str  # ISO 8601
    original_pages: int
    rerun_pages: int
    final_classified_pages: int
    final_unclassified_pages: int
    deleted_pages: int  # original_pages minus whatever is still classified/unclassified live
    total_billed: int  # original_pages + rerun_pages
    # A deleted job only, and only for a Super Admin: who deleted it and when. Null for
    # everyone else, for a live job, and for a job deleted before deletions were recorded.
    deleted_by: str | None = None
    deleted_at: str | None = None  # ISO 8601


class JobBillingPageOut(BaseModel):
    items: list[JobBillingRowOut]
    total: int
    page: int
    page_size: int


class DocTypeAccuracyOut(BaseModel):
    document_name: str
    documents: int
    fields_extracted: int
    fields_edited: int
    accuracy_pct: float | None


class AccuracyTrendPointOut(BaseModel):
    day: str
    accuracy_pct: float | None


class JobAccuracyOut(BaseModel):
    job_id: str
    reference: str
    mode: str | None
    completed_at: str | None
    fields_extracted: int
    fields_edited: int
    accuracy_pct: float | None


class AccuracyDashboardOut(BaseModel):
    documents_processed: int
    fields_extracted_by_ai: int
    fields_manually_edited: int
    accuracy_pct: float | None
    jobs_completed: int
    by_document_type: list[DocTypeAccuracyOut]
    trend: list[AccuracyTrendPointOut]
    by_job: list[JobAccuracyOut]


class ProcessingTimeTrendPointOut(BaseModel):
    day: str
    avg_total_tat_minutes: float | None


class JobTimingOut(BaseModel):
    job_id: str
    reference: str
    mode: str | None
    created_at: str | None = None
    completed_at: str | None
    extraction_minutes: float | None
    review_minutes: float | None
    erp_submission_minutes: float | None


class ProcessingTimeDashboardOut(BaseModel):
    total_jobs: int
    avg_total_tat_minutes: float | None
    avg_extraction_minutes: float | None
    avg_review_minutes: float | None
    avg_erp_submission_minutes: float | None
    trend: list[ProcessingTimeTrendPointOut]
    by_job: list[JobTimingOut]


class EmployeeReviewRowOut(BaseModel):
    user_id: str
    name: str
    jobs_reviewed: int
    review_hours: float
    avg_minutes_per_job: float | None


class WorkforceDashboardOut(BaseModel):
    employee_requirement_fte: float | None
    avg_review_minutes_per_job: float | None
    total_jobs: int
    human_review_hours: float
    jobs_with_recorded_review: int
    by_employee: list[EmployeeReviewRowOut]
    by_job: list[JobTimingOut]


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # An unpaid invoice for a month before the customer's go-live date (or with none set) -
    # raised by mistake, so SaaS Finance may delete it (DELETE .../billing/invoices/{id}).
    removable: bool = False

    id: str
    invoice_number: str
    period_start: str
    period_end: str
    platform_fee: float
    platform_fee_billed_days: int
    platform_fee_month_days: int
    # monthly / quarterly / semi_annual / annual and the months the platform fee covers - None on
    # an invoice raised before plans existed (all monthly).
    platform_plan: str | None = None
    platform_cycle_start: str | None = None
    platform_cycle_end: str | None = None
    total_jobs: int
    total_pages: int
    tier1_rate: float
    tier1_pages: int
    tier1_amount: float
    tier2_rate: float
    tier2_pages: int
    tier2_amount: float
    not_required_rate: float
    not_required_pages: int
    not_required_amount: float
    usage_charges: float
    subtotal: float
    gst_percent: float
    gst_amount: float
    total_amount: float
    by_shipment_type: dict[str, dict[str, int]]
    ooc_copies: int = 0
    ooc_rate: float = 0.0
    ooc_amount: float = 0.0
    exbond_entries: int = 0
    exbond_rate: float = 0.0
    exbond_amount: float = 0.0
    bond_pages: int = 0
    bond_page_rate: float = 0.0
    bond_amount: float = 0.0
    status: str
    paid_at: str | None
    created_at: datetime
    # Razorpay payment id when the invoice was paid online with "Pay now"; None for a bank
    # transfer marked paid by hand, or an unpaid invoice.
    payment_reference: str | None = None


class MarkInvoicePaid(BaseModel):
    paid: bool = True
