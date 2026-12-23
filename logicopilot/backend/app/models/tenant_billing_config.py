from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin


class TenantBillingConfig(Base, TimestampMixin):
    """Per-tenant pricing/billing numbers a Super Admin sets - CARGORA's own platform fee and
    AI-page processing tiers, and the TrackContainer.in plan this tenant is on. These ARE what
    every real invoice is computed from (see app/core/billing.py's calculate_bill) - not pure
    reference data, despite this docstring once saying so. One row per tenant, created on
    first save rather than at tenant creation - a tenant with no row yet simply has nothing
    configured, not an error (default_billing_config supplies the standard published rates in
    that case)."""

    __tablename__ = "tenant_billing_configs"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )

    # CARGORA — platform plan + fee + two-tier per-page AI processing rate.
    # platform_plan: monthly / quarterly / semi_annual / annual (app/core/billing.py
    # PLATFORM_PLANS). cargora_monthly_fee is the price PER MONTH on that plan - the plan's
    # standard price, or a negotiated one (4S keeps 4,999 a month on the monthly plan). A plan
    # longer than a month bills fee x months, in one go, every `months` months.
    platform_plan: Mapped[str] = mapped_column(String(20), nullable=False, default="monthly",
                                               server_default="monthly")
    cargora_monthly_fee: Mapped[float] = mapped_column(Float, nullable=False, default=8999.0)
    # Optional end of a special price (YYYY-MM-DD): cargora_monthly_fee holds for every month up
    # to and including this date's month; from the next month the plan's standard price
    # (PLATFORM_PLANS) is billed. Null = the price above holds until someone changes it.
    special_price_until: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # When the current plan began (YYYY-MM-DD) - set when the plan is changed, editable. A
    # quarterly / semi-annual / annual plan's cycles count from the later of this and go-live.
    plan_start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    cargora_tier1_rate_per_page: Mapped[float] = mapped_column(Float, nullable=False, default=2.50)
    cargora_tier1_page_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=25000)
    cargora_tier2_rate_per_page: Mapped[float] = mapped_column(Float, nullable=False, default=2.00)
    # A page that never got matched to any document (shown to the operator as "Not Required" -
    # see JobBillingRow.final_unclassified_pages) is billed at this flat rate INSTEAD of the
    # Tier 1/2 rate above, not in addition to it - replaces, not stacks. Same ₹1.00 default for
    # every tenant; editable per tenant like every other rate here. See calculate_bill's own
    # not_required_pages parameter for exactly how this is applied.
    not_required_page_rate: Mapped[float] = mapped_column(Float, nullable=False, default=1.00)
    # OOC Copy Automation: charge per OOC copy SENT to the customer (app/models/ooc_copies.OocCharge).
    # Standard 1.00; 2.00 where agreed; 0 = free. The rate is kept on each charge when it is sent.
    ooc_copy_rate: Mapped[float] = mapped_column(Float, nullable=False, default=1.00, server_default="1")
    # Add-on billing (23 Dec 2026): "off" (default - nothing extra; OOC copies still follow
    # ooc_copy_rate as before) or "usage" - Ex-Bond ERP entries and Bond Documents pages are billed
    # at the rates below from addon_start_date (YYYY-MM-DD; also never before go-live). Each use is
    # recorded in addon_usage whatever is chosen here.
    addon_billing: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")
    addon_start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    exbond_entry_rate: Mapped[float] = mapped_column(Float, nullable=False, default=10.0, server_default="10")
    bond_page_rate: Mapped[float] = mapped_column(Float, nullable=False, default=2.5, server_default="2.5")

    # TrackContainer.in — which plan this tenant is on (null = none/not subscribed), plus
    # both plans' own price/limit so a changed standard rate doesn't need a new column.
    trackcontainer_plan: Mapped[str | None] = mapped_column(String(20), nullable=True)
    trackcontainer_starter_price: Mapped[float] = mapped_column(Float, nullable=False, default=2999.0)
    trackcontainer_starter_container_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    trackcontainer_professional_price: Mapped[float] = mapped_column(Float, nullable=False, default=5999.0)
    trackcontainer_professional_container_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1500
    )

    # Applied to every invoice this tenant is billed (platform fee + usage charges) - a plain
    # percentage (18.0 means 18%), editable per tenant in case treatment ever differs.
    gst_percent: Mapped[float] = mapped_column(Float, nullable=False, default=18.0)

    # Optional go-live date (YYYY-MM-DD). Null = no proration, billing is treated as always
    # having been live (every tenant configured before this field existed keeps behaving
    # exactly as before). Set once when onboarding completes partway through a month: the
    # platform fee for THAT one calendar month is pro-rated to the days actually live (day 15
    # of a 31-day month bills 17/31 of the fee) - see app/core/billing.py's
    # _platform_fee_proration. Every month before it is never billed; every month after bills
    # in full.
    billing_start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
