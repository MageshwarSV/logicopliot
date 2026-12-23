"""Cargora BI Snapshots - the SaaS Admin's Snapshot Library (2026-12-23).

A customer asks for a report -> the SaaS Admin logs the request -> a developer builds it as a code
template (app/core/bi_snapshots.py TEMPLATES) -> the SaaS Admin tests it with the customer's real
data -> approves it for chosen customers. A Tenant Admin only ever sees, schedules and sends the
snapshots approved for their own company.

    requested -> draft -> testing -> approved        (any of them -> off)

`draft` and later need a template_key that exists in TEMPLATES; `approved` needs at least one
customer. An item that is not `approved` is available to nobody.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.bi_whatsapp import BiLibraryItem

STATUSES = ("requested", "draft", "testing", "approved", "off")


class LibraryError(ValueError):
    pass


def approved_keys(db: Session, tenant_id: str) -> list[str]:
    """The snapshot templates this customer may use, in TEMPLATES order."""
    from app.core.bi_snapshots import TEMPLATES

    ok = set()
    for it in db.query(BiLibraryItem).filter(BiLibraryItem.status == "approved").all():
        if it.template_key and tenant_id in (it.tenant_ids or []):
            ok.add(it.template_key)
    return [k for k in TEMPLATES if k in ok]


def item_name(db: Session, key: str) -> str:
    from app.core.bi_snapshots import TEMPLATES

    it = db.query(BiLibraryItem).filter(BiLibraryItem.template_key == key).first()
    return (it.name if it and it.name else None) or TEMPLATES.get(key, {}).get("name", key)


def out(it: BiLibraryItem, tenant_names: dict[str, str]) -> dict:
    from app.core.bi_snapshots import TEMPLATES

    return {"id": it.id, "template_key": it.template_key, "built": bool(it.template_key and it.template_key in TEMPLATES),
            "name": it.name, "description": it.description, "request": it.request,
            "requested_tenant_id": it.requested_tenant_id,
            "requested_tenant_name": tenant_names.get(it.requested_tenant_id or "", ""),
            "status": it.status, "tenant_ids": it.tenant_ids or [],
            "tenants": [tenant_names.get(t, t) for t in (it.tenant_ids or [])],
            "notes": it.notes, "created_by": it.created_by_name, "approved_by": it.approved_by_name,
            "approved_at": it.approved_at, "created_at": it.created_at, "updated_at": it.updated_at}


def free_templates(db: Session) -> list[dict]:
    """Code templates not yet linked to a library item - what a draft can be pointed at."""
    from app.core.bi_snapshots import TEMPLATES

    used = {k for (k,) in db.query(BiLibraryItem.template_key).filter(BiLibraryItem.template_key.isnot(None))}
    return [{"key": k, "name": v["name"]} for k, v in TEMPLATES.items() if k not in used]


def save(db: Session, it: BiLibraryItem, *, name: str, description: str, request: str,
         requested_tenant_id: str | None, template_key: str | None, status: str,
         tenant_ids: list[str], notes: str, by: str) -> BiLibraryItem:
    from app.core.bi_snapshots import TEMPLATES

    if status not in STATUSES:
        raise LibraryError("Unknown status.")
    if not (name or "").strip():
        raise LibraryError("Give the snapshot a name.")
    key = (template_key or "").strip() or None
    if key is not None:
        if key not in TEMPLATES:
            raise LibraryError("That template is not built yet.")
        other = db.query(BiLibraryItem).filter(BiLibraryItem.template_key == key, BiLibraryItem.id != (it.id or "")).first()
        if other is not None:
            raise LibraryError(f"That template is already used by \"{other.name}\".")
    if status in ("draft", "testing", "approved") and key is None:
        raise LibraryError("Pick the built template first - a request becomes a draft once it is built.")
    tenant_ids = list(dict.fromkeys(t for t in (tenant_ids or []) if t))
    if status == "approved" and not tenant_ids:
        raise LibraryError("Choose at least one customer to approve it for.")
    if status == "approved" and (it.status != "approved" or set(tenant_ids) != set(it.tenant_ids or [])):
        it.approved_by_name = by
        it.approved_at = datetime.now(timezone.utc)
    it.name, it.description, it.request = name.strip()[:120], description or "", request or ""
    it.requested_tenant_id = requested_tenant_id or None
    it.template_key, it.status, it.tenant_ids, it.notes = key, status, tenant_ids, notes or ""
    if not it.created_by_name:
        it.created_by_name = by
    return it
