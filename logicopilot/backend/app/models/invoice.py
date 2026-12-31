from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

# A tenant pays, or doesn't, outside the platform for now (bank transfer to our own account) -
# there is no payment gateway integration yet. "unpaid" is every invoice's starting state;
# a Super Admin marks it "paid" by hand once payment is actually received.
INVOICE_STATUSES = ("unpaid", "paid")


class Invoice(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One tenant's CARGORA bill for one calendar month, frozen the first time anyone asks for
    usage after that month has actually ended (see ensure_invoices_finalized in
    app/api/v1/billing.py) - never for the CURRENT, still-running month, which the Billing &
    Usage page always computes live instead and shows as an unfinalized "this month so far"
    figure. Every number on an invoice is a SNAPSHOT taken at that moment: a job deleted or a
    tenant's rates changed afterward must never change what an already-raised invoice says,
    the same way a real paper invoice doesn't retroactively change once it's been sent."""

    __tablename__ = "invoices"
    __table_args__ = (
        # One invoice per tenant per calendar month - ensure_invoices_finalized checks for an
        # existing row before creating one, but this is the real guarantee against a race
        # (two requests finalizing the same month at once) actually producing two invoices.
        UniqueConstraint("tenant_id", "period_start", name="uq_invoices_tenant_period"),
    )

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Human-facing number, e.g. "INV-2026-10-001" - unique on its own, not just a display of
    # period_start, so a tenant can be given a stable reference even if numbering conventions
    # change later.
    invoice_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    # The first day of the billed month (e.g. 2026-10-01) - the real identity of "which month"
    # this invoice covers; period_end is always the last day of that same month, kept as its
    # own column only so a query never has to compute it.
    period_start: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-01
    period_end: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-<last day>

    # Everything below is a SNAPSHOT of that month's usage and that tenant's rates AT THE
    # MOMENT this invoice was raised - never recomputed afterward.
    platform_fee: Mapped[float] = mapped_column(Float, nullable=False)
    # How many of the month's days this platform fee was actually charged for - equal to
    # platform_fee_month_days except in the one calendar month a tenant's billing_start_date
    # falls in, where the fee is pro-rated to the days actually live.
    platform_fee_billed_days: Mapped[int] = mapped_column(Integer, nullable=False)
    platform_fee_month_days: Mapped[int] = mapped_column(Integer, nullable=False)
    # The customer's platform plan when this was raised (app/core/billing.py PLATFORM_PLANS) and
    # the months its platform fee covers. A quarterly / semi-annual / annual plan charges the
    # whole period on the first month's invoice; the other months show it as already covered.
    # None on invoices raised before plans existed (30 Nov 2026) - those were all monthly.
    platform_plan: Mapped[str | None] = mapped_column(String(20), nullable=True)
    platform_cycle_start: Mapped[str | None] = mapped_column(String(10), nullable=True)
    platform_cycle_end: Mapped[str | None] = mapped_column(String(10), nullable=True)
    total_jobs: Mapped[int] = mapped_column(Integer, nullable=False)
    total_pages: Mapped[int] = mapped_column(Integer, nullable=False)
    tier1_rate: Mapped[float] = mapped_column(Float, nullable=False)
    tier1_pages: Mapped[int] = mapped_column(Integer, nullable=False)
    tier1_amount: Mapped[float] = mapped_column(Float, nullable=False)
    tier2_rate: Mapped[float] = mapped_column(Float, nullable=False)
    tier2_pages: Mapped[int] = mapped_column(Integer, nullable=False)
    tier2_amount: Mapped[float] = mapped_column(Float, nullable=False)
    # Pages never matched to any document ("Not Required"), billed at a flat rate instead of
    # Tier 1/2 - see calculate_bill. 0/0.0 on every invoice raised before this existed, which
    # is correct: those pages were simply billed at the Tier 1/2 rate like any other page back
    # then, nothing to retroactively re-price.
    not_required_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    not_required_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_required_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # OOC copies forwarded in the month (OocCharge rows) - rate = amount / copies when rates differed.
    ooc_copies: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ooc_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    ooc_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    # Add-ons billed "Usage based" (TenantBillingConfig.addon_billing): Ex-Bond ERP entries and Bond
    # Documents pages in the month (addon_usage rows), at the customer's rates. In usage_charges.
    exbond_entries: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    exbond_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    exbond_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    bond_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    bond_page_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    bond_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    usage_charges: Mapped[float] = mapped_column(Float, nullable=False)  # tier1 + tier2 + not_required + ooc_amount + exbond_amount + bond_amount
    subtotal: Mapped[float] = mapped_column(Float, nullable=False)  # platform_fee + usage_charges
    gst_percent: Mapped[float] = mapped_column(Float, nullable=False)
    gst_amount: Mapped[float] = mapped_column(Float, nullable=False)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False)  # subtotal + gst_amount
    # Usage by shipment type, e.g. {"Sea Import": {"jobs": 500, "pages": 10000}, ...} - the
    # mockup's own "Usage Summary by Shipment Type" table, frozen the same way everything
    # else here is.
    by_shipment_type: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    # Proper tax invoice (app/core/tax_invoice.py): the date it was raised, due date, its place in
    # the financial year's running series (INV/2026-27/0001), snapshots of Axiora's and the
    # customer's details at that moment, and the GST split. All None on invoices raised before.
    invoice_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    financial_year: Mapped[str | None] = mapped_column(String(7), nullable=True, index=True)
    fy_sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seller: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    buyer: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    tax_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)      # "cgst_sgst" | "igst"
    cgst_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    sgst_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    igst_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="unpaid")
    paid_at: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Last time this invoice was emailed (app/core/invoice_email.py) and the addresses it went to.
    emailed_at: Mapped[str | None] = mapped_column(String(30), nullable=True)
    emailed_to: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Sent by itself (app/core/invoice_auto.py): the payment receipt, and why a mail could not go.
    receipt_emailed_at: Mapped[str | None] = mapped_column(String(30), nullable=True)
    receipt_emailed_to: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_email_error: Mapped[str | None] = mapped_column(Text, nullable=True)
