"""The SaaS Finance portal's own cross-tenant endpoints - Dashboard, cross-tenant Invoices,
and Reports/export. Everything here is a thin aggregation over app/core/billing.py's existing
per-tenant math (via app/core/finance_aggregation.py) - no pricing/tax logic is reimplemented.

Super Admin is included on every route here the same way it already is on list_tenants
(app/api/v1/tenants.py) - so this can be smoke-tested/used without a second login, not because
Super Admin is expected to live in this portal day to day.
"""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.billing import ensure_invoices_finalized
from app.core.deps import get_db, require_role
from app.core.finance_aggregation import (
    revenue_trend, summarize_all_tenants, total_outstanding_amount,
)
from app.core.finance_export import rows_to_csv, rows_to_xlsx
from app.models.invoice import Invoice
from app.models.tenant import Tenant
from app.models.user import SAAS_FINANCE, SUPER_ADMIN
from app.schemas.finance import (
    FinanceCustomerRow, FinanceDashboardOut, FinanceInvoiceRow, FinanceRevenuePoint,
)

router = APIRouter(prefix="/finance", tags=["saas-finance"])


def _parse_month(month: str | None) -> date:
    if not month:
        return datetime.now(timezone.utc).date().replace(day=1)
    try:
        return date.fromisoformat(f"{month}-01")
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="month must be YYYY-MM")


@router.get("/dashboard", response_model=FinanceDashboardOut)
def get_finance_dashboard(
    month: str | None = None,
    db: Session = Depends(get_db),
    _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> FinanceDashboardOut:
    period_start = _parse_month(month)
    summaries = summarize_all_tenants(db, period_start)
    return FinanceDashboardOut(
        month=period_start.strftime("%Y-%m"),
        total_customers=len(summaries),
        total_jobs=sum(s.total_jobs for s in summaries),
        total_pages=sum(s.total_pages for s in summaries),
        total_usage_charges=round(sum(s.usage_charges for s in summaries), 2),
        total_billable_amount=round(sum(s.total_amount for s in summaries), 2),
        outstanding_amount=round(total_outstanding_amount(db), 2),
        by_customer=[
            FinanceCustomerRow(
                tenant_id=s.tenant_id, tenant_name=s.tenant_name, is_active=s.is_active,
                jobs=s.total_jobs, pages=s.total_pages, platform_fee=s.platform_fee,
                usage_charges=s.usage_charges, gst_amount=s.gst_amount,
                total_amount=s.total_amount, invoice_status=s.invoice_status,
            )
            for s in summaries
        ],
        revenue_trend=[FinanceRevenuePoint(**p) for p in revenue_trend(db, period_start)],
    )


@router.get("/invoices", response_model=list[FinanceInvoiceRow])
def list_finance_invoices(
    tenant_id: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    period_from: str | None = None,
    period_to: str | None = None,
    db: Session = Depends(get_db),
    _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> list[FinanceInvoiceRow]:
    """Cross-tenant invoice search. Does not itself "generate" anything new to raise - it
    just makes sure every relevant tenant's lazy month-end finalization (see
    ensure_invoices_finalized) has actually run before listing, the same way viewing a single
    tenant's own Billing & Usage page already does, so a tenant nobody has looked at since
    last month ended still shows up here rather than looking like it has no invoices at all."""
    if tenant_id:
        ensure_invoices_finalized(db, tenant_id)
    else:
        for t in db.query(Tenant.id).all():
            ensure_invoices_finalized(db, t.id)

    q = db.query(Invoice).join(Tenant, Tenant.id == Invoice.tenant_id)
    if tenant_id:
        q = q.filter(Invoice.tenant_id == tenant_id)
    if status_filter:
        q = q.filter(Invoice.status == status_filter)
    if period_from:
        q = q.filter(Invoice.period_start >= f"{period_from}-01")
    if period_to:
        q = q.filter(Invoice.period_start <= f"{period_to}-01")
    invoices = q.order_by(Invoice.period_start.desc()).all()
    tenant_names = {t.id: t.name for t in db.query(Tenant).all()}
    from app.api.v1.tenants import _invoice_removable
    from app.models.tenant_billing_config import TenantBillingConfig

    configs = {c.tenant_id: c for c in db.query(TenantBillingConfig).all()}
    return [
        FinanceInvoiceRow(
            id=inv.id, tenant_id=inv.tenant_id, tenant_name=tenant_names.get(inv.tenant_id, "—"),
            invoice_number=inv.invoice_number, period_start=inv.period_start, period_end=inv.period_end,
            total_jobs=inv.total_jobs, total_pages=inv.total_pages, platform_fee=inv.platform_fee,
            usage_charges=inv.usage_charges, gst_amount=inv.gst_amount, total_amount=inv.total_amount,
            status=inv.status, paid_at=inv.paid_at, emailed_at=inv.emailed_at,
            receipt_emailed_at=inv.receipt_emailed_at, auto_email_error=inv.auto_email_error,
            removable=_invoice_removable(configs.get(inv.tenant_id), inv),
        )
        for inv in invoices
    ]


# ---------------------------------------------------------------- business analytics (2026-11-27)

def _month_arg(month: str | None) -> date:
    from app.core.finance_analytics import month_start, today_ist

    if not month:
        return month_start(today_ist())
    try:
        return date.fromisoformat(f"{month}-01")
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM")


def _fy_arg(fy: int | None) -> int:
    from app.core.finance_analytics import fy_start_year, today_ist

    return fy if fy else fy_start_year(today_ist())


@router.get("/analytics/overview")
def analytics_overview(db: Session = Depends(get_db), _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Headline KPIs and milestones (app/core/finance_analytics.py)."""
    from app.core.finance_analytics import overview

    return overview(db)


@router.get("/analytics/monthly")
def analytics_monthly(fy: int | None = None, db: Session = Depends(get_db),
                      _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Revenue by month for a financial year (fy = its starting year, e.g. 2026 = 2026-27), the
    year before for comparison, customer growth and shipment-type split."""
    from app.core.finance_analytics import monthly

    return monthly(db, _fy_arg(fy))


@router.get("/analytics/daily")
def analytics_daily(month: str | None = None, db: Session = Depends(get_db),
                    _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Page-usage revenue and billable pages per day for one month (YYYY-MM)."""
    from app.core.finance_analytics import daily

    return daily(db, _month_arg(month))


@router.get("/analytics/customers")
def analytics_customers(month: str | None = None, db: Session = Depends(get_db),
                        _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Revenue, pages, share and growth per customer for one month."""
    from app.core.finance_analytics import customers_table

    return customers_table(db, _month_arg(month))


@router.get("/analytics/products")
def analytics_products(fy: int | None = None, db: Session = Depends(get_db),
                       _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE))) -> dict:
    """Revenue by product for a financial year - by revenue type and by shipment type."""
    from app.core.finance_analytics import products

    return products(db, _fy_arg(fy))


REPORT_TYPES = (
    "monthly-usage", "customer-billing", "revenue-summary",
    "outstanding-payments", "page-usage-charges",
)

_REPORT_HEADERS = {
    "monthly-usage": ["Customer", "Jobs", "Pages", "Shipment Types"],
    "customer-billing": ["Customer", "Jobs", "Pages", "Platform Fee", "Usage Charges", "GST", "Total Amount", "Invoice Status"],
    "revenue-summary": ["Month", "Total Amount"],
    "outstanding-payments": ["Customer", "Invoice Number", "Period", "Total Amount", "Status"],
    "page-usage-charges": ["Customer", "Pages", "Usage Charges"],
}


def _report_rows(db: Session, report_type: str, period_start: date) -> list[dict]:
    if report_type == "revenue-summary":
        return [{"Month": p["month"], "Total Amount": p["total_amount"]}
                for p in revenue_trend(db, period_start)]
    if report_type == "outstanding-payments":
        unpaid = db.query(Invoice).join(Tenant, Tenant.id == Invoice.tenant_id).filter(
            Invoice.status == "unpaid").order_by(Invoice.period_start.desc()).all()
        tenant_names = {t.id: t.name for t in db.query(Tenant).all()}
        return [
            {
                "Customer": tenant_names.get(inv.tenant_id, "—"), "Invoice Number": inv.invoice_number,
                "Period": inv.period_start, "Total Amount": inv.total_amount, "Status": inv.status,
            }
            for inv in unpaid
        ]
    summaries = summarize_all_tenants(db, period_start)
    if report_type == "monthly-usage":
        return [{"Customer": s.tenant_name, "Jobs": s.total_jobs, "Pages": s.total_pages,
                  "Shipment Types": ""} for s in summaries]
    if report_type == "customer-billing":
        return [
            {
                "Customer": s.tenant_name, "Jobs": s.total_jobs, "Pages": s.total_pages,
                "Platform Fee": s.platform_fee, "Usage Charges": s.usage_charges,
                "GST": s.gst_amount, "Total Amount": s.total_amount,
                "Invoice Status": s.invoice_status or "Live",
            }
            for s in summaries
        ]
    if report_type == "page-usage-charges":
        return [{"Customer": s.tenant_name, "Pages": s.total_pages, "Usage Charges": s.usage_charges}
                for s in summaries]
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown report type")


@router.get("/reports/{report_type}")
def get_finance_report(
    report_type: str,
    month: str | None = None,
    db: Session = Depends(get_db),
    _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> list[dict]:
    if report_type not in REPORT_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown report type")
    return _report_rows(db, report_type, _parse_month(month))


@router.get("/reports/{report_type}/export")
def export_finance_report(
    report_type: str,
    format: str = "csv",
    month: str | None = None,
    db: Session = Depends(get_db),
    _=Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> StreamingResponse:
    if report_type not in REPORT_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown report type")
    period_start = _parse_month(month)
    headers = _REPORT_HEADERS[report_type]
    rows = _report_rows(db, report_type, period_start)
    filename_base = f"{report_type}-{period_start.strftime('%Y-%m')}"

    if format == "xlsx":
        content = rows_to_xlsx(report_type, headers, rows, keys=headers)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"{filename_base}.xlsx"
    elif format == "csv":
        content = rows_to_csv(headers, rows, keys=headers)
        media_type = "text/csv"
        filename = f"{filename_base}.csv"
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="format must be csv or xlsx")

    import io
    return StreamingResponse(
        io.BytesIO(content), media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---- Invoice settings: Axiora's own details on every tax invoice (app/core/tax_invoice.py) ----

from pydantic import BaseModel as _BaseModel  # noqa: E402


class InvoiceSettingsIO(_BaseModel):
    seller_name: str | None = None
    address: str | None = None
    state_name: str | None = None
    state_code: str | None = None
    country: str | None = None
    gstin: str | None = None
    email: str | None = None
    phone: str | None = None
    sac_platform: str | None = None
    sac_usage: str | None = None
    terms: str | None = None
    due_days: int | None = None
    notes: str | None = None
    bank_details: str | None = None
    number_prefix: str | None = None
    due_rule: str | None = None
    email_from_name: str | None = None
    email_from: str | None = None
    email_cc: str | None = None
    # Mails that go by themselves (app/core/invoice_auto.py); can only be on where mail is set up.
    auto_invoice_email: bool | None = None
    auto_receipt_email: bool | None = None
    mail_ready: bool | None = None          # read only


_AUTO = {"auto_invoice_email": "auto_invoice_since", "auto_receipt_email": "auto_receipt_since"}


def _settings_out(row) -> InvoiceSettingsIO:
    from app.core.invoice_email import mail_configured

    return InvoiceSettingsIO(
        **{k: getattr(row, k) for k in InvoiceSettingsIO.model_fields if k not in _AUTO and k != "mail_ready"},
        **{k: bool(getattr(row, col)) for k, col in _AUTO.items()}, mail_ready=mail_configured())


def _settings_row(db: Session):
    from app.models.invoice_settings import SINGLETON_ID, InvoiceSettings

    row = db.get(InvoiceSettings, SINGLETON_ID)
    if row is None:
        row = InvoiceSettings(id=SINGLETON_ID, country="India", sac_platform="998315", sac_usage="998313",
                              terms="Due on Receipt", due_days=0, notes="Thanks for your business.",
                              number_prefix="INV", due_rule="next_month_first", email_from_name="Axiora Labs",
                              email_from="sales@axioralabs.ai")
        db.add(row)
        db.flush()
    return row


@router.get("/invoice-settings", response_model=InvoiceSettingsIO)
def get_invoice_settings(
    db: Session = Depends(get_db),
    _=Depends(require_role(SAAS_FINANCE, SUPER_ADMIN)),
) -> InvoiceSettingsIO:
    row = _settings_row(db)
    db.commit()
    return _settings_out(row)


@router.put("/invoice-settings", response_model=InvoiceSettingsIO)
def save_invoice_settings(
    payload: InvoiceSettingsIO,
    db: Session = Depends(get_db),
    _=Depends(require_role(SAAS_FINANCE, SUPER_ADMIN)),
) -> InvoiceSettingsIO:
    """Axiora's details for invoices raised FROM NOW ON - an invoice already raised keeps the
    details it was raised with."""
    row = _settings_row(db)
    data = payload.model_dump(exclude_unset=True)
    if "gstin" in data and data["gstin"]:
        data["gstin"] = data["gstin"].strip().upper()
        if not data.get("state_code") and data["gstin"][:2].isdigit():
            data["state_code"] = data["gstin"][:2]
    data.pop("mail_ready", None)
    if "due_days" in data and (data["due_days"] is None or not 0 <= data["due_days"] <= 365):
        raise HTTPException(status_code=422, detail="Due days must be between 0 and 365.")
    from app.core import invoice_email as ie

    if "due_rule" in data and data["due_rule"] not in ie.DUE_RULES:
        raise HTTPException(status_code=422, detail="Due date rule must be next_month_first or days.")
    for key in ("email_from", "email_cc"):
        if data.get(key):
            addrs = ie.split_addresses(data[key])
            try:
                ie.check_addresses(addrs)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc))
            if key == "email_from" and len(addrs) != 1:
                raise HTTPException(status_code=422, detail="The sender is one email address.")
            data[key] = ", ".join(addrs)
    for k, col in _AUTO.items():
        on = data.pop(k, None)
        if on and not getattr(row, col):
            if not ie.mail_configured():
                raise HTTPException(status_code=422, detail="Email is not set up on this server, so nothing can be sent by itself.")
            setattr(row, col, datetime.now(timezone.utc).isoformat(timespec="seconds"))
        elif on is False:
            setattr(row, col, None)
    for k, v in data.items():
        setattr(row, k, (v.strip() if isinstance(v, str) else v))
    db.commit()
    return _settings_out(row)
