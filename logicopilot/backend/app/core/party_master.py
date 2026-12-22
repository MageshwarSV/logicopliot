"""Who owns an importer / exporter / quotation master row: the template's field, or the tenant.

The importer (party) master is three cascading lookup tables (custom_field_reference_values):
  ERP Consignee Name                  (document name, country) -> ERP party name    kind "name"
  ERP Importer Address / Branch Code  (ERP party name)         -> branch(es)        kind "branch"
  ERP Branch Address                  (name, branch, country)  -> address [+GSTIN] kind "address"
and the quotation master is three more:
  Erp Entry Name     (document quotation name) -> ERP quotation name          kind "q_name"
  branch_name        (ERP quotation name)      -> branch(es)                  kind "q_branch"
  quotation_address  (name, branch)            -> address                     kind "q_address"

Originally each template owned its own copy (custom_field_id = that template's field). A tenant
whose party_master_scope is "tenant" keeps ONE copy for all its templates instead: rows owned by
owner_tenant_id + party_kind, with custom_field_id and mark_id empty. Every read and write of
these tables asks this module for the owner, so:
  * a "template" tenant (the default - every existing tenant) gets exactly the filter it always
    had: custom_field_id == the field, mark_id IS NULL - roles are never looked at;
  * a "tenant" tenant gets owner_tenant_id == tenant, party_kind == kind, from any template.

Roles (tenant rows of the party master only): one company + branch can be importer, exporter,
supplier, shipper, consignee, notify party and/or customer, kept in party_roles as ",importer,
customer,". An Import template's pickers and lookups read rows with the importer role, an Export
template's the exporter role (read_filter); a row without roles is read everywhere. Writes find
the row by key alone (owner_filter) and add the template's role to it (ensure_role).
Any other field (lookups, learned values...) is never affected.
"""
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant

PARTY_KINDS = {
    "erp consignee name": "name",
    "erp importer address / branch code": "branch",
    "erp branch address": "address",
    "erp entry name": "q_name",
    "branch_name": "q_branch",
    "quotation_address": "q_address",
}
ROLE_KINDS = {"name", "branch", "address"}
# Kinds whose shared row a template may answer differently for itself (Ref.scope_group_id): the
# document forwarder -> ERP quotation customer, which depends on the Shipment Type (4S:
# EXPEDITORS HONG KONG = Flextronics on Air Import, Expeditors India on Sea Import). A job
# correction of one of these adds / changes the template's OWN answer, never the shared one.
SCOPED_KINDS = {"q_name"}
ROLES = ("importer", "exporter", "supplier", "shipper", "consignee", "notify", "customer")
ROLE_LABELS = {"importer": "Importer", "exporter": "Exporter", "supplier": "Supplier", "shipper": "Shipper",
               "consignee": "Consignee", "notify": "Notify Party", "customer": "Customer"}
TENANT_SCOPE = "tenant"


def party_kind_of_label(label: str | None) -> str | None:
    return PARTY_KINDS.get((label or "").strip().lower())


def role_of_mode(mode: str | None) -> str | None:
    """The party role a template's pickers show: exporter on an export template, importer on an
    import one, None (no narrowing) when the mode says neither."""
    m = (mode or "").lower()
    if "export" in m:
        return "exporter"
    if "import" in m:
        return "importer"
    return None


def tenant_scope_on(db: Session, tenant_id: str | None) -> bool:
    if not tenant_id:
        return False
    cache = db.info.setdefault("party_scope", {})
    if tenant_id not in cache:
        cache[tenant_id] = db.query(Tenant.party_master_scope).filter(Tenant.id == tenant_id).scalar() == TENANT_SCOPE
    return cache[tenant_id]


def party_owner(db: Session, custom_field_id: str | None) -> tuple[str, str, str | None, str | None] | None:
    """(tenant_id, kind, role, group_id) when this field's rows are tenant-owned, else None
    (template-owned). role is the template's party role for a party-master kind, None for a
    quotation kind; group_id is the field's template (for its own answers, scope_group_id)."""
    if not custom_field_id:
        return None
    cache = db.info.setdefault("party_owner", {})
    if custom_field_id not in cache:
        row = (db.query(CustomField.label_name, CustomField.tenant_id, CustomField.group_id, TemplateGroup.mode)
               .outerjoin(TemplateGroup, TemplateGroup.id == CustomField.group_id)
               .filter(CustomField.id == custom_field_id).first())
        kind = party_kind_of_label(row.label_name) if row else None
        if kind and tenant_scope_on(db, row.tenant_id):
            cache[custom_field_id] = (row.tenant_id, kind, role_of_mode(row.mode) if kind in ROLE_KINDS else None,
                                      row.group_id)
        else:
            cache[custom_field_id] = None
    return cache[custom_field_id]


def _scope_term(group_id: str | None):
    """A tenant row is read by every template (scope_group_id NULL) or only by its own one."""
    if not group_id:
        return Ref.scope_group_id.is_(None)
    return or_(Ref.scope_group_id.is_(None), Ref.scope_group_id == group_id)


def own_first():
    """ORDER BY term putting a template's own answer before the shared one (False sorts first).
    Harmless on per-template rows: scope_group_id is always NULL there."""
    return Ref.scope_group_id.is_(None)


def owner_filter(db: Session, custom_field_id: str | None, mark_id: str | None = None) -> tuple:
    """Filter terms selecting every row that belongs to this field (or mark) - by key, any role.
    For writes, and for screens that manage the master itself. On a shared list: the shared rows
    plus this template's own answers (never another template's)."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    if owner:
        return (Ref.owner_tenant_id == owner[0], Ref.party_kind == owner[1], _scope_term(owner[3]))
    return (Ref.custom_field_id == custom_field_id, Ref.mark_id == mark_id)


def _role_term(role: str):
    return or_(Ref.party_roles.is_(None), Ref.party_roles == "", Ref.party_roles.like(f"%,{role},%"))


def read_filter(db: Session, custom_field_id: str | None, mark_id: str | None = None) -> tuple:
    """owner_filter, narrowed to the template's party role for a tenant-owned party field - what a
    job may pick from or be filled with. Identical to owner_filter for everything else."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    if owner and owner[2]:
        return (Ref.owner_tenant_id == owner[0], Ref.party_kind == owner[1], _scope_term(owner[3]),
                _role_term(owner[2]))
    return owner_filter(db, custom_field_id, mark_id)


def owner_filter_any(db: Session, custom_field_ids, *, with_role: bool = True) -> tuple:
    """read_filter (or owner_filter, with_role=False) for a list of fields, e.g. every template's
    ERP Consignee Name."""
    ids = [i for i in (custom_field_ids or []) if i]
    plain, shared = [], set()
    for i in ids:
        owner = party_owner(db, i)
        if owner:
            shared.add((owner[0], owner[1], owner[2] if with_role else None, owner[3]))
        else:
            plain.append(i)
    terms = []
    if plain:
        terms.append(Ref.custom_field_id.in_(plain))
    for t, k, role, gid in sorted(shared, key=lambda x: (x[0], x[1], x[2] or "", x[3] or "")):
        parts = [Ref.owner_tenant_id == t, Ref.party_kind == k, _scope_term(gid)]
        if role:
            parts.append(_role_term(role))
        terms.append(and_(*parts))
    if not terms:
        return (Ref.custom_field_id.in_([""]),)
    return (or_(*terms),) if len(terms) > 1 else (terms[0],)


def roles_text(roles) -> str | None:
    """",importer,customer," from any iterable of role names (unknown names dropped), None if none."""
    keep = [r for r in ROLES if r in {str(x).strip().lower() for x in (roles or [])}]
    return f",{','.join(keep)}," if keep else None


def roles_list(text: str | None) -> list[str]:
    have = {r for r in (text or "").split(",") if r}
    return [r for r in ROLES if r in have]


def parse_roles(text: str | None) -> list[str]:
    """Roles from an upload cell or form: "Importer, Customer", "notify party" ... -> known names."""
    out = []
    for part in str(text or "").replace(";", ",").replace("/", ",").split(","):
        p = part.strip().lower().replace(" party", "")
        if p in ROLES and p not in out:
            out.append(p)
    return out


def owner_values(db: Session, custom_field_id: str | None, mark_id: str | None = None, *,
                 own: bool = False) -> dict:
    """The owner columns for a NEW row of this field (or mark). own=True on a shared list: the
    row is this template's own answer (scope_group_id), not a shared one."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    if owner:
        return {"custom_field_id": None, "mark_id": None, "owner_tenant_id": owner[0], "party_kind": owner[1],
                "party_roles": roles_text([owner[2]]) if owner[2] else None,
                "scope_group_id": owner[3] if own else None}
    return {"custom_field_id": custom_field_id, "mark_id": mark_id}


def own_answer_kind(db: Session, custom_field_id: str | None, mark_id: str | None = None) -> bool:
    """True when a job correction of this field should become the template's own answer instead
    of changing the shared one (a SCOPED_KINDS field on a shared list)."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    return bool(owner and owner[1] in SCOPED_KINDS and owner[3])


def ensure_role(db: Session, row: Ref, custom_field_id: str | None, mark_id: str | None = None) -> None:
    """An existing tenant row used from an Import (Export) template gets the importer (exporter)
    role if it lacks it - only when the row already has roles: a row without roles is already
    read everywhere."""
    owner = party_owner(db, custom_field_id) if mark_id is None else None
    if not owner or not owner[2] or row is None or row.owner_tenant_id is None:
        return
    have = roles_list(row.party_roles)
    if have and owner[2] not in have:
        row.party_roles = roles_text(have + [owner[2]])


# ---- Party details (tenant lists only) --------------------------------------------------------
# Some ERPs take a branch's parts in separate columns (eRoyal Impex: IEC_NO, ADDRESS1-5,
# STATE_NAME, PIN). Kept on the tenant ADDRESS row's `details`; the master's upload / download
# carry them as extra columns, and a job's Excel reads them as "Party ..." values (detail_values).
# commercial_tax: the branch's own "Commercial Tax Details" Y/N in the ERP (eRoyal's Importer Master
# "Status") - Y = it has GST state / registration details, N = it has none. A column naming "Party
# Commercial Tax" sends this branch's own answer instead of one fixed Y for every importer.
DETAIL_KEYS = ("iec", "address1", "address2", "address3", "address4", "address5", "city", "state", "pin",
               "commercial_tax")
DETAIL_HEADERS = {"iec": "IEC", "address1": "Address 1", "address2": "Address 2", "address3": "Address 3",
                  "address4": "Address 4", "address5": "Address 5", "city": "City", "state": "State", "pin": "PIN",
                  "commercial_tax": "Commercial Tax (Y/N)"}
DETAIL_ALIASES = {
    "iec": {"iec", "iec no", "iec code", "iec_no"},
    "address1": {"address 1", "address1", "address line 1"}, "address2": {"address 2", "address2", "address line 2"},
    "address3": {"address 3", "address3", "address line 3"}, "address4": {"address 4", "address4", "address line 4"},
    "address5": {"address 5", "address5", "address line 5"},
    "city": {"city"}, "state": {"state", "state name"}, "pin": {"pin", "pincode", "pin code", "postal code"},
    "commercial_tax": {"commercial tax (y/n)", "commercial tax", "commercial tax details", "commercial_tax"},
}
# The job values a tenant's Excel mapping can name - "Party Address 1" etc.
DETAIL_FIELD_LABELS = {"iec": "Party IEC", "address1": "Party Address 1", "address2": "Party Address 2",
                       "address3": "Party Address 3", "address4": "Party Address 4", "address5": "Party Address 5",
                       "city": "Party City", "state": "Party State", "pin": "Party PIN",
                       "commercial_tax": "Party Commercial Tax"}
EXTRA_FIELD_LABELS = ("Party GSTIN", "Party State Code", "Party Branch No")
PARTY_FIELD_LABELS = tuple(DETAIL_FIELD_LABELS.values()) + EXTRA_FIELD_LABELS
_NAME_FIELDS = ("erp consignee name",)
_BRANCH_FIELDS = ("erp importer address / branch code",)
_COUNTRY_FIELDS = ("erp consignee country",)


def clean_details(raw: dict | None) -> dict:
    """Only the known keys, trimmed, empty ones dropped."""
    out = {}
    for k in DETAIL_KEYS:
        v = " ".join(str((raw or {}).get(k) or "").split())
        if k == "commercial_tax":
            # Y or N only - "Yes"/"no"/"y" from an uploaded sheet read the same; anything else dropped
            v = {"Y": "Y", "YES": "Y", "N": "N", "NO": "N"}.get(v.upper(), "")
        if v:
            out[k] = v[:255]
    return out


def detail_values(db: Session, tenant_id: str | None, values: dict) -> dict:
    """The job's picked party (ERP Consignee Name + branch) -> its details as job values:
    "Party IEC", "Party Address 1".."5", "Party City", "Party State", "Party PIN", "Party GSTIN",
    "Party State Code" (first two digits of the GSTIN) and "Party Branch No" (the branch's
    leading number, "15 - TUMKUR" -> "15"). Only for a tenant on one shared list - every other
    tenant gets {} and its Excel is exactly as before. Nothing picked or not on the list: {}."""
    import re

    from app.core.reference_cache import normalize_key

    if not tenant_scope_on(db, tenant_id):
        return {}
    low = {str(k).strip().lower(): v for k, v in (values or {}).items() if "@@" not in str(k)}
    pick = lambda labels: next((str(low[x]).strip() for x in labels if str(low.get(x) or "").strip()), "")  # noqa: E731
    name, branch = pick(_NAME_FIELDS), pick(_BRANCH_FIELDS)
    if not name or not branch:
        return {}
    query = db.query(Ref).filter(Ref.owner_tenant_id == tenant_id, Ref.party_kind == "address",
                                 Ref.match_value_1 == normalize_key(name), Ref.match_value_2 == normalize_key(branch),
                                 Ref.is_active.is_(True))
    rows = query.all()
    country = normalize_key(pick(_COUNTRY_FIELDS))
    row = next((r for r in rows if country and r.match_value_3 == country), rows[0] if rows else None)
    if row is None:
        return {}
    out = {DETAIL_FIELD_LABELS[k]: v for k, v in clean_details(row.details).items()}
    gstin = (row.gstin or "").strip()
    out["Party GSTIN"] = gstin
    out["Party State Code"] = gstin[:2] if gstin[:2].isdigit() else ""
    m = re.match(r"\s*(\d+)", branch)
    out["Party Branch No"] = m.group(1) if m else ""
    return out
