"""The Auto ERP submission checklist on the job screen (app/core/auto_erp_items.py).

    GET  /jobs/{id}/auto-erp-items                  the items, with what each field holds now
    GET  /jobs/{id}/auto-erp-items/{key}/options    the choices for that item's field
    POST /jobs/{id}/auto-erp-items/{key}/confirm    "checked, it is right"

A value is CHANGED through the ordinary PATCH /job-field-values/{id} (same checks, same
history as any correction); the item then shows the new value as checked.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role, require_write_access
from app.models.user import (ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, SUPPORT, TENANT_ADMIN,
                             User)

router = APIRouter(tags=["auto-erp-items"])

_READERS = (OPERATOR, SUPER_ADMIN, ADMIN, GK2, MANAGER, TENANT_ADMIN, SUPPORT)


def _job(db: Session, job_id: str, scope: TenantScope, user: User):
    from app.api.v1.jobs import _load_job

    return _load_job(db, job_id, scope, user)


@router.get("/jobs/{job_id}/auto-erp-items")
def list_items(job_id: str, db: Session = Depends(get_db),
               scope: TenantScope = Depends(get_tenant_scope),
               user: User = Depends(require_role(*_READERS))) -> dict:
    from app.core.auto_erp_items import current_items, items_from_note

    job = _job(db, job_id, scope, user)
    if job.auto_erp_items is None and job.auto_erp_submitted and job.auto_erp_note:
        # Sent before the checklist existed: rebuilt once from its note and kept, so Confirm works.
        rebuilt = items_from_note(db, job)
        if rebuilt:
            job.auto_erp_items = {"items": rebuilt, "from_note": True}
            db.commit()
    items = current_items(db, job)
    return {"items": items, "open": sum(1 for i in items if not i["checked"] and i["status"] == "confirm")}


@router.get("/jobs/{job_id}/auto-erp-items/{key}/options")
def item_options(job_id: str, key: str, db: Session = Depends(get_db),
                 scope: TenantScope = Depends(get_tenant_scope),
                 user: User = Depends(require_role(*_READERS))) -> dict:
    from app.core.auto_erp_items import options_for

    job = _job(db, job_id, scope, user)
    item = next((i for i in ((job.auto_erp_items or {}).get("items") or []) if i.get("key") == key), None)
    if item is None or item.get("kind") != "field":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return {"options": options_for(db, job, item["label"])}


@router.post("/jobs/{job_id}/auto-erp-items/{key}/confirm")
def confirm_item(job_id: str, key: str, db: Session = Depends(get_db),
                 scope: TenantScope = Depends(get_tenant_scope),
                 user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2))) -> dict:
    from app.core.auto_erp_items import mark_confirmed

    job = _job(db, job_id, scope, user)
    hit = mark_confirmed(job, key, user.full_name or user.email)
    if hit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    db.commit()
    return hit
