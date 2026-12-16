"""Who owns an importer / exporter master row: the template's field, or the tenant.

The importer master is three cascading lookup tables (custom_field_reference_values):
  ERP Consignee Name                  (document name, country) -> ERP importer name   kind "name"
  ERP Importer Address / Branch Code  (ERP importer name)      -> branch(es)          kind "branch"
  ERP Branch Address                  (name, branch, country)  -> address [+ GSTIN]  kind "address"

Originally each template owned its own copy (custom_field_id = that template's field). A tenant
whose party_master_scope is "tenant" keeps ONE copy for all its templates instead: rows owned by
owner_tenant_id + party_kind, with custom_field_id and mark_id empty. Every read and write of
these tables asks this module for the owner, so:
  * a "template" tenant (the default - every existing tenant) gets exactly the filter it always
    had: custom_field_id == the field, mark_id IS NULL;
  * a "tenant" tenant gets owner_tenant_id == tenant, party_kind == kind, from any of its templates.
Any other field (lookups, learned values, quotation...) is never affected.
"""
from sqlalchemy.orm import Session

from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.tenant import Tenant

PARTY_KINDS = {
    "erp consignee name": "name",
    "erp importer address / branch code": "branch",
    "erp branch address": "address",
}
TENANT_SCOPE = "tenant"


def party_kind_of_label(label: str | None) -> str | None:
    return PARTY_KINDS.get((label or "").strip().lower())


def tenant_scope_on(db: Session, tenant_id: str | None) -> bool:
    if not tenant_id:
        return False
    cache = db.info.setdefault("party_scope", {})
    if tenant_id not in cache:
        cache[tenant_id] = db.query(Tenant.party_master_scope).filter(Tenant.id == tenant_id).scalar() == TENANT_SCOPE
    return cache[tenant_id]


def party_owner(db: Session, custom_field_id: str | None) -> tuple[str, str] | None:
    """(tenant_id, kind) when this field's rows are tenant-owned, else None (template-owned)."""
    if not custom_field_id:
        return None
    cache = db.info.setdefault("party_owner", {})
    if custom_field_id not in cache:
        row = db.query(CustomField.label_name, CustomField.tenant_id).filter(CustomField.id == custom_field_id).first()
        kind = party_kind_of_label(row.label_name) if row else None
        cache[custom_field_id] = (row.tenant_id, kind) if kind and tenant_scope_on(db, row.tenant_id) else None
    return cache[custom_field_id]


def owner_filter(db: Session, custom_field_id: str | None, mark_id: str | None = None) -> tuple:
    """SQLAlchemy filter terms selecting the rows that answer for this field (or mark)."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    if owner:
        return (Ref.owner_tenant_id == owner[0], Ref.party_kind == owner[1])
    return (Ref.custom_field_id == custom_field_id, Ref.mark_id == mark_id)


def owner_filter_any(db: Session, custom_field_ids) -> tuple:
    """Like owner_filter, for a list of fields (e.g. every template's ERP Consignee Name)."""
    from sqlalchemy import and_, or_
    ids = [i for i in (custom_field_ids or []) if i]
    plain, shared = [], set()
    for i in ids:
        owner = party_owner(db, i)
        if owner:
            shared.add(owner)
        else:
            plain.append(i)
    terms = []
    if plain:
        terms.append(Ref.custom_field_id.in_(plain))
    for t, k in sorted(shared):
        terms.append(and_(Ref.owner_tenant_id == t, Ref.party_kind == k))
    if not terms:
        return (Ref.custom_field_id.in_([""]),)
    return (or_(*terms),) if len(terms) > 1 else (terms[0],)


def owner_values(db: Session, custom_field_id: str | None, mark_id: str | None = None) -> dict:
    """The owner columns for a NEW row of this field (or mark)."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    if owner:
        return {"custom_field_id": None, "mark_id": None, "owner_tenant_id": owner[0], "party_kind": owner[1]}
    return {"custom_field_id": custom_field_id, "mark_id": mark_id}
