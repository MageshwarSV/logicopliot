"""Sales > Onboarding, stage 1: load what a first ERP entry needs into the NEW customer's own account.

  put_branches     the ERP login's branches -> the ERP branch drop-down of its draft templates
  load_parties     a party list file        -> importer / exporter master
  load_job_report  the ERP's Pending / Completed Jobs report -> quotation names and party names
  fill_codes       Common Lists             -> port and customs house tables of its draft templates

Only ever ADDS: what the account already holds is kept as it is. Drop-downs and code tables are written
on DRAFT templates only. The API refuses every one of these for a live customer.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.core.party_master import PARTY_KINDS, clean_details, DETAIL_KEYS, owner_filter, owner_values, parse_roles, roles_list, roles_text, tenant_scope_on
from app.core.reference_cache import normalize_key
from app.models.common_list import CommonListItem
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.field_mark import FieldMark
from app.models.sales_onboarding import SalesOnboarding
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup

BRANCH_FIELD = "destination"                 # the broker's own branch; see party_standard ("own_branch")
CHUNK = 5000


def _groups(db: Session, row: SalesOnboarding, *, draft_only: bool = False) -> list[TemplateGroup]:
    q = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == row.tenant_id, TemplateGroup.mode.in_(row.streams or []))
    if draft_only:
        q = q.filter(TemplateGroup.status != "approved")
    return q.order_by(TemplateGroup.name).all()


def is_branch_field(f: CustomField) -> bool:
    return ((f.label_name or "").strip().lower() == BRANCH_FIELD
            and (bool(f.fixed_options) or (f.display_label or "").strip().lower() == "erp branch"))


# ---------------------------------------------------------------- branches

def put_branches(db: Session, row: SalesOnboarding, names: list[str]) -> None:
    """Keep the list and offer it in the draft templates' ERP branch drop-down. The caller commits."""
    row.erp_branches = list(names)
    ids = [g.id for g in _groups(db, row, draft_only=True)] if row.tenant_id else []
    for f in db.query(CustomField).filter(CustomField.group_id.in_(ids)) if ids else ():
        if is_branch_field(f):
            f.fixed_options = list(names) or None
            if not f.display_label:
                f.display_label = "ERP Branch"        # so that it is still found when the list is empty


# ---------------------------------------------------------------- parties, customers and quotations

def _party_tables(db: Session, row: SalesOnboarding, kinds: tuple[str, ...], word: str = "") -> list[dict[str, str]]:
    """{kind: field id} per place to write: one when the account keeps one shared list, else one per template."""
    out = []
    for g in _groups(db, row):
        if word and word not in (g.mode or ""):
            continue
        fields: dict[str, str] = {}
        for f in db.query(CustomField).filter(CustomField.group_id == g.id):
            kind = PARTY_KINDS.get((f.label_name or "").strip().lower())
            if kind in kinds:
                fields.setdefault(kind, f.id)
        if fields:
            out.append(fields)
    return out[:1] if tenant_scope_on(db, row.tenant_id) else out


def _add(db: Session, field_id: str, rows: dict[tuple, dict], *, by_value: bool = False) -> int:
    """Insert the rows whose key the table does not hold yet. rows: key slots -> {"value", ...}.
    by_value: the table holds a LIST under a key (branches of a name), so the value is part of the key."""
    have = {(*k, normalize_key(v)) if by_value else tuple(k) for *k, v in db.query(
        Ref.match_value_1, Ref.match_value_2, Ref.match_value_3, Ref.resolved_value).filter(*owner_filter(db, field_id))}
    owner = owner_values(db, field_id)
    owner.setdefault("owner_tenant_id", None)
    new = []
    for key, r in rows.items():
        if ((*key[:3], normalize_key(r["value"])) if by_value else key) in have:
            continue
        roles = {"party_roles": r["roles"]} if owner["owner_tenant_id"] and "roles" in r else {}
        new.append({**owner, "match_value_1": key[0], "match_value_2": key[1], "match_value_3": key[2], "match_value_4": "",
                    "resolved_value": r["value"], "gstin": r.get("gstin"), "is_active": True,
                    "details": (r.get("details") or None) if owner["owner_tenant_id"] else None, **roles})
    for i in range(0, len(new), CHUNK):
        db.execute(insert(Ref), new[i:i + CHUNK])
    return len(new)


def _need_templates(tables: list) -> None:
    if not tables:
        raise HTTPException(status_code=409, detail="Copy the templates first: they hold these lists.")


def load_parties(db: Session, row: SalesOnboarding, data: bytes, file_name: str) -> dict:
    """Name, branch, country and address (GSTIN, roles and address parts when the file has them)."""
    from app.api.v1.master_data_importer import HEADERS, _column_map
    from app.core.erp_job_register import _grid

    tables = _party_tables(db, row, ("name", "branch", "address"))
    _need_templates(tables)
    try:
        grid = _grid(data, file_name)
    except Exception:  # noqa: BLE001 - whatever is wrong with the file, the answer is the same
        raise HTTPException(status_code=422, detail="This file does not open. Upload an Excel or CSV file.") from None
    for top, cells in enumerate(grid[:20]):              # an ERP report may start with a title
        try:
            cols = _column_map(cells)
            break
        except HTTPException:
            continue
    else:
        raise HTTPException(status_code=422, detail="The file needs these column headings: " + ", ".join(HEADERS) + ".")

    def cell(raw, key) -> str:
        i = cols.get(key)
        return str(raw[i]).replace("\xa0", " ").strip() if i is not None and i < len(raw) and raw[i] is not None else ""

    names, branches, addresses, skipped = {}, {}, {}, 0
    for raw in grid[top + 1:]:
        name, branch, country, address = (cell(raw, k) for k in ("name", "branch", "country", "address"))
        n, b, c = normalize_key(name), normalize_key(branch), normalize_key(country)
        if not (n and b and c and address):
            skipped += any(x not in (None, "") for x in raw or ())
            continue
        roles = set(parse_roles(cell(raw, "roles")))
        gstin = "".join(cell(raw, "gstin").split()).upper()[:20] or None
        details = clean_details({k: cell(raw, f"detail:{k}") for k in DETAIL_KEYS})
        for table, key, value in ((names, (n, c, ""), name), (branches, (n, b, ""), branch), (addresses, (n, b, c), address)):
            r = table.setdefault(key, {"value": value, "have": set(), "any": False})
            r["have"] |= roles
            r["any"] = r["any"] or not roles             # a row without a role is offered everywhere
        addresses[(n, b, c)].setdefault("gstin", gstin)
        addresses[(n, b, c)].setdefault("details", details)
    if not addresses:
        raise HTTPException(status_code=422, detail="No row has a country, name, branch and address.")
    for table in (names, branches, addresses):
        for r in table.values():
            r["roles"] = None if r["any"] else roles_text(r["have"])
    added = 0
    for f in tables:
        if "name" in f:
            _add(db, f["name"], names)
        if "branch" in f:
            _add(db, f["branch"], branches)
        if "address" in f:
            added = max(added, _add(db, f["address"], addresses))
    return {"added": added, "already_there": len(addresses) - added, "skipped": skipped}


def load_job_report(db: Session, row: SalesOnboarding, data: bytes, file_name: str) -> dict:
    """The customers the ERP bills (= its quotation names) with their branches, and every party's name and
    branch, from the jobs report. The report has no addresses: those come with the party list."""
    from app.core.erp_job_register import read_report

    quotation = _party_tables(db, row, ("q_name", "q_branch"))
    _need_templates(_groups(db, row))
    try:
        jobs = read_report(data, file_name)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="This is not the ERP's Pending Jobs or Completed Jobs report.") from None
    q_name, q_branch = {}, {}
    for j in jobs:
        name, branch = " ".join(j["customer"].split()), " ".join(j["customer_branch"].split())
        if name:
            q_name.setdefault((normalize_key(name), "", ""), {"value": name})
            if branch:
                q_branch.setdefault((name.upper(), "", "", normalize_key(branch)), {"value": branch})
    if not jobs or not q_name:
        raise HTTPException(status_code=422, detail="No customer names in this report. Export it with the Customer and Customer Branch columns.")
    added = 0
    for f in quotation:
        if "q_name" in f:
            added = max(added, _add(db, f["q_name"], q_name))
        if "q_branch" in f:
            _add(db, f["q_branch"], q_branch, by_value=True)
    parties = 0
    for word, role in (("Import", "importer"), ("Export", "exporter")):
        names, branches = {}, {}
        for j in jobs:
            name, branch = " ".join(j["party_name"].split()), " ".join(j["party_branch"].split())
            if j["job_type"] != word or not name:
                continue
            # our importer / exporter is the Indian side of the job
            names.setdefault((normalize_key(name), "INDIA", ""), {"value": name})
            if branch:
                branches.setdefault((normalize_key(name), normalize_key(branch), ""), {"value": branch})
        for f in _party_tables(db, row, ("name", "branch"), word):
            if "name" in f:
                parties += _add(db, f["name"], names)
                _share(db, f["name"], names, role)
            if "branch" in f:
                _add(db, f["branch"], branches)
                _share(db, f["branch"], branches, role)
    return {"added": added, "already_there": len(q_name) - added, "parties": parties, "jobs": len(jobs)}


def _share(db: Session, field_id: str, rows: dict, role: str) -> None:
    """On one shared list: a company already there for the other direction is offered on this one too."""
    for r in db.query(Ref).filter(*owner_filter(db, field_id), Ref.owner_tenant_id.isnot(None), Ref.party_roles.isnot(None)):
        if (r.match_value_1, r.match_value_2, r.match_value_3) in rows and role not in roles_list(r.party_roles):
            r.party_roles = roles_text([*roles_list(r.party_roles), role])


# ---------------------------------------------------------------- port and customs house codes

def _code_rows(db: Session, label: str, mode: str) -> list[tuple[str, str, str, str]]:
    """(match 1, 2, 3, code), the way the import templates look the code up."""
    key = "customs_house" if label == "customshousecode" else "ports_air" if "Air" in mode else "ports_sea"
    out: dict[tuple, None] = {}
    for i in db.query(CommonListItem.code, CommonListItem.name, CommonListItem.extra, CommonListItem.note).filter(
            CommonListItem.list_key == key, CommonListItem.is_active.is_(True)).order_by(CommonListItem.name, CommonListItem.code):
        if key == "customs_house":
            slots = (i.name, {"Air": "A", "Sea": "S"}.get(i.extra, i.extra), i.note)
        else:
            slots = (i.extra, i.name, "")
        out[(*map(normalize_key, slots), i.code)] = None
    return list(out)


def fill_codes(db: Session, row: SalesOnboarding) -> dict:
    """Fill the EMPTY code tables of the draft import templates from Common Lists."""
    from app.core.sales_onboarding import CODE_LISTS

    drafts = [g for g in _groups(db, row, draft_only=True) if "Import" in (g.mode or "")]
    if not drafts:
        raise HTTPException(status_code=409, detail="There is no draft import template to fill.")
    filled, rows_added = 0, 0
    for g in drafts:
        for label, name in CODE_LISTS:
            fields = [("custom_field_id", f) for f in db.query(CustomField).filter(CustomField.group_id == g.id)]
            fields += [("mark_id", m) for m in db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
                       .filter(TemplateDocument.group_id == g.id)]
            for owner, f in fields:
                if (f.label_name or "").strip().lower() != label or db.query(Ref.id).filter(getattr(Ref, owner) == f.id).first():
                    continue
                codes = _code_rows(db, label, g.mode)
                if not codes:
                    raise HTTPException(status_code=409, detail=f"Common Lists has no {name} yet. Load them there first.")
                new = [{owner: f.id, "match_value_1": a, "match_value_2": b, "match_value_3": c, "match_value_4": "",
                        "resolved_value": code, "is_active": True} for a, b, c, code in codes]
                for i in range(0, len(new), CHUNK):
                    db.execute(insert(Ref), new[i:i + CHUNK])
                filled, rows_added = filled + 1, rows_added + len(new)
    return {"tables": filled, "added": rows_added}
