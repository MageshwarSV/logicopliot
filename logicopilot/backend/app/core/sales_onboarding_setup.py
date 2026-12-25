"""Sales > Onboarding: make the customer's Cargora account and its first templates in one go.

The account is made with the Super Admin's own create_tenant and each template with the Super Admin's
own duplicate_group, so both stay one piece of code. On top of that copy, nothing that belongs to the
OTHER customer may stay in it (each customer's data is under its own NDA):
  duplicate_group already leaves out   fixed values, reference lists, product dump, mailbox, ERP script
  _scrub takes out                     sample documents, the example value of every field, and the
                                       example rows in the ERP import workbook (headings stay)
The copy is a DRAFT: no job can use it until somebody makes it live.
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.sales_onboarding import in_use, live_customer_named
from app.core.sales_onboarding_load import put_branches
from app.models.custom_field import CustomField
from app.models.job import Job
from app.models.sales import SalesCustomer, SalesLead
from app.models.sales_onboarding import SalesOnboarding
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import User

logger = logging.getLogger(__name__)


def missing_streams(db: Session, row: SalesOnboarding) -> list[str]:
    """The chosen shipment types the linked account has no template for (live or not)."""
    have = {m for (m,) in db.query(TemplateGroup.mode).filter(TemplateGroup.tenant_id == row.tenant_id)} if row.tenant_id else set()
    return [s for s in row.streams or [] if s not in have]


def sources(db: Session, row: SalesOnboarding) -> dict[str, list[dict]]:
    """Per missing shipment type, the live templates to copy from - the most used in 90 days first."""
    since = datetime.now(timezone.utc) - timedelta(days=90)
    jobs = dict(db.query(Job.group_id, func.count(Job.id)).filter(Job.created_at >= since).group_by(Job.group_id).all())
    out: dict[str, list[dict]] = {}
    for stream in missing_streams(db, row):
        q = (db.query(TemplateGroup, Tenant.name).join(Tenant, Tenant.id == TemplateGroup.tenant_id)
             .filter(TemplateGroup.mode == stream, TemplateGroup.status == "approved", Tenant.is_active.is_(True)))
        out[stream] = sorted(({"id": g.id, "name": g.name, "customer": t, "jobs": jobs.get(g.id, 0)} for g, t in q.all()),
                             key=lambda s: -s["jobs"])
    return out


def _clean_workbook(group: TemplateGroup) -> None:
    from app.api.v1.template_groups import _excel_dir
    from app.core.excel_entry import _openpyxl, sheet_plans

    header = {p["sheet"]: p["header_row"] for p in sheet_plans(group.excel_config)} if group.excel_config else {}
    folder = _excel_dir(group.id)
    for path in (folder.iterdir() if folder.exists() else ()):
        if path.suffix.lower() not in (".xlsx", ".xlsm"):
            path.unlink()                       # cannot be cleaned, so it does not travel
            continue
        wb = _openpyxl().load_workbook(filename=str(path), keep_vba=path.suffix.lower() == ".xlsm")
        for i, ws in enumerate(wb.worksheets):
            top = header.get(ws.title) or (header.get(None) if i == 0 else None) or 1
            for merged in list(ws.merged_cells.ranges):
                if merged.max_row > top:
                    ws.merged_cells.remove(merged)
            if (ws.max_row or 0) > top:
                ws.delete_rows(top + 1, ws.max_row - top)
        wb.save(str(path))


def _scrub(db: Session, group: TemplateGroup) -> None:
    from app.api.v1.template_documents import document_dir

    group.status = "draft"
    for doc in group.documents:
        folder = document_dir(doc.id)
        if folder.exists():
            shutil.rmtree(folder)
        doc.file_path, doc.page_count = None, 0
        for mark in doc.marks:
            mark.example_value = None
    db.query(CustomField).filter(CustomField.group_id == group.id).update({"example_value": None}, synchronize_session=False)
    _clean_workbook(group)


def _copy(db: Session, src: TemplateGroup, tenant: Tenant, stream: str, user: User) -> None:
    from app.api.v1.template_documents import document_dir
    from app.api.v1.template_groups import DuplicatePayload, _excel_dir, delete_group, duplicate_group

    made = duplicate_group(src.id, DuplicatePayload(name=f"{tenant.name[:200]} - {stream}", destination_tenant_id=tenant.id), db, user)
    group = db.get(TemplateGroup, made.id)
    doc_ids = [d.id for d in group.documents]
    try:
        _scrub(db, group)
        db.commit()
    except Exception:
        # A copy that could not be cleaned must not stay: it still holds the other customer's papers.
        logger.exception("onboarding: could not clean the copy %s - removing it", made.id)
        db.rollback()
        delete_group(made.id, db, user)
        for folder in [_excel_dir(made.id), *(document_dir(d) for d in doc_ids)]:
            shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"The {stream} template could not be copied. Nothing of it was kept.") from None


def set_up(db: Session, row: SalesOnboarding, name: str, templates: dict[str, str], user: User) -> None:
    """Make the account if none is linked, then copy a template for each shipment type that has none.
    Can be pressed again: what is there already is left alone."""
    if row.tenant_id is None:
        name = " ".join(name.split())
        if not name:
            raise HTTPException(status_code=400, detail="Give the account a name.")
        if db.query(Tenant.id).filter(func.lower(Tenant.name) == name.lower()).first():
            raise HTTPException(status_code=409, detail=f"There is already an account called {name}. Link it in Customer details.")
        live = live_customer_named(db, name, row.company)
        if live:
            raise HTTPException(status_code=409, detail=f"{live} is already a live customer. A live customer cannot be created here.")
    want = missing_streams(db, row)
    if not row.streams:
        raise HTTPException(status_code=400, detail="Tick the shipment types first.")
    picked: list[tuple[str, TemplateGroup]] = []
    for stream in want:
        src = db.get(TemplateGroup, templates.get(stream) or "")
        if src is None or src.mode != stream or src.status != "approved":
            raise HTTPException(status_code=400, detail=f"Pick the template to copy for {stream}.")
        picked.append((stream, src))
    if row.tenant_id is None:
        from app.api.v1.tenants import create_tenant
        from app.schemas.tenant import TenantCreate

        lead = db.get(SalesLead, row.lead_id)
        made = create_tenant(TenantCreate(name=name, hq_city=(lead.city if lead else "") or None), db, user)
        row.tenant_id = made.id
        c = db.query(SalesCustomer).filter(SalesCustomer.lead_id == row.lead_id).first()
        if c is not None and not c.tenant_id:
            c.tenant_id = made.id
        db.commit()
    elif in_use(db, row.tenant_id):
        raise HTTPException(status_code=409, detail="This customer is live. Nothing can be changed from Onboarding.")
    tenant = db.get(Tenant, row.tenant_id)
    for stream, src in picked:
        _copy(db, src, tenant, stream, user)
    # the copy still offers the other customer's branches: this customer's own instead, or none yet
    put_branches(db, row, row.erp_branches or [])
    db.commit()
