"""Common lists: port, customs house, unit, currency ... codes kept once for the whole platform.

Phase 1 (2026-12-25): build the lists and compare them with what the templates carry. NOTHING on a
job, a template or an ERP entry reads these lists yet, and nothing here writes to a template - a
template is only read.

What an ERP is sent (a country's code or its name, ...) is NOT decided here: that belongs to the ERP's
own Excel setup. A list only says which codes exist.

Three ways in, each shown first and then applied:
  - from the approved templates and the built-in lists (`from_templates`): only ever ADDS rows;
  - from an Excel / CSV file (`parse_file`): replaces the list, a missing row becomes inactive.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, insert, or_
from sqlalchemy.orm import Session

from app.core import erp_masters
from app.core.customs_tariff import MAX_FILE_BYTES, TariffError, _rows_of
from app.core.excel_entry import sheet_plans
from app.models.common_list import CommonListChange, CommonListItem
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.field_mark import FieldMark
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant

FIELDS = ("code", "name", "extra", "note")
BUILT_IN = "Built in"


class ListError(Exception):
    """A problem the SaaS Admin should be told about."""


@dataclass(frozen=True)
class ListSpec:
    key: str
    title: str
    about: str
    # Where templates keep it: "lookup" = reference rows, "options" = a dropdown, "loading" = the
    # Excel setup's port map, "" = only built in.
    kind: str = "options"
    labels: str = ""                 # the field names that hold it (whole-name pattern)
    mode: str = ""                   # only templates of this kind of shipment
    headers: tuple[str, ...] = ("Code", "Name")     # headers of FIELDS, in order
    key_fields: tuple[str, ...] = ("code",)         # what makes two rows the same row
    built_in: str = ""


LISTS: dict[str, ListSpec] = {s.key: s for s in (
    ListSpec("ports_sea", "Sea ports", "Import, port of shipment", "lookup", "Shipment Port Code", "Sea",
             ("Code", "Port", "Country"), ("code", "name", "extra")),
    ListSpec("ports_air", "Airports", "Import, port of shipment (3-letter code)", "lookup", "Shipment Port Code", "Air",
             ("Code", "Airport", "Country"), ("code", "name", "extra")),
    ListSpec("ports_air_export", "Airports, export", "Export, discharge and destination (5-letter code)", "options",
             "PORT OF DISCHARGE|Port of Destination", "Air Export", ("Code", "Airport"), ("code", "name")),
    ListSpec("customs_house", "Customs house codes", "Import, by city and Air / Sea", "lookup", "CustomsHouseCode", "",
             ("Code", "City", "Air / Sea", "When the document says"), FIELDS),
    ListSpec("loading_ports", "Loading ports, export", "Export, Indian port of loading", "loading", "", "Export",
             ("Code", "Port", "Air / Sea", "Other names"), ("code", "name", "extra")),
    ListSpec("units", "Units", "Quantity and package units", "options",
             "unit|product quantity type|Package Unit Code", built_in="unit"),
    ListSpec("currency", "Currencies", "", "options", r".*currency.*", built_in="currency"),
    ListSpec("country", "Countries", "Already one list for every customer", "", built_in="country"),
    ListSpec("scheme", "Export schemes", "", "options", "Scheme Code"),
    ListSpec("fta", "FTA / PTA codes", "", "options", "PTAFTA_Code"),
    ListSpec("end_use", "End use codes", "", "options", "End_Use_Code"),
    ListSpec("district", "Origin districts", "", "options", "Origin_District_Code"),
    ListSpec("state", "States", "", "options", "Origin State", key_fields=("code", "name")),
    ListSpec("be_type", "Bill of entry types", "", "options", "BETypeCode"),
    ListSpec("payment", "Nature of payment", "", "options", "Nature_of_Payment"),
)}


def spec_of(key: str) -> ListSpec:
    spec = LISTS.get(key)
    if spec is None:
        raise ListError("There is no such list.")
    return spec


def _clean(value) -> str:
    return " ".join(str("" if value is None else value).split())


def _same(value: str) -> str:
    return _clean(value).casefold()


def _key(spec: ListSpec, row: dict) -> tuple[str, ...]:
    return tuple(_same(row[f]) for f in spec.key_fields)


def _row(code="", name="", extra="", note="") -> dict:
    return {"code": _clean(code), "name": _clean(name), "extra": _clean(extra), "note": _clean(note)}


# ---------------------------------------------------------------- what the templates carry (read only)

@dataclass
class Source:
    template: str
    tenant: str
    field: str
    rows: list[dict]


_IN_BRACKETS = re.compile(r"^(.*\S)\s*\(([A-Za-z0-9]{2,10})\)$")


def _option(text: str) -> dict:
    """A dropdown option as a row: "USD:USD - US Dollar", "AALBORG, DENMARK (DKAAL)" or "KGS"."""
    text = _clean(text)
    if ":" in text:
        code, label = (p.strip() for p in text.split(":", 1))
        name = re.sub(rf"^{re.escape(code)}\s*-\s*", "", label)
        return _row(code, "" if name == code else name)
    m = _IN_BRACKETS.match(text)
    return _row(m.group(2), m.group(1)) if m else _row(text)


def _templates(db: Session, spec: ListSpec) -> list[tuple[TemplateGroup, str]]:
    rows = (db.query(TemplateGroup, Tenant.name).join(Tenant, Tenant.id == TemplateGroup.tenant_id)
            .filter(TemplateGroup.status == "approved").order_by(Tenant.name, TemplateGroup.name).all())
    return [(g, t) for g, t in rows if spec.mode.casefold() in (g.mode or "").casefold()]


def _fields(db: Session, group_id: str) -> list:
    return [*db.query(CustomField).filter(CustomField.group_id == group_id),
            *db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
            .filter(TemplateDocument.group_id == group_id)]


def _loading_rows(group: TemplateGroup) -> list[dict]:
    mode = "Air" if "air" in (group.mode or "").casefold() else "Sea"
    out: dict[tuple, dict] = {}
    for plan in sheet_plans(group.excel_config):
        for col in plan["columns"]:
            if col.get("field") != "PORT OF LOADING":
                continue
            for o in (col.get("ai_map") or {}).get("options") or []:
                row = _row(o.get("code"), o.get("label"), mode, ", ".join(o.get("aliases") or []))
                out.setdefault((row["code"], row["name"]), row)
    return list(out.values())


def sources(db: Session, spec: ListSpec) -> list[Source]:
    """Every approved template's own copy of this list."""
    out: list[Source] = []
    if not spec.kind:
        return out
    for group, tenant in _templates(db, spec):
        if spec.kind == "loading":
            if rows := _loading_rows(group):
                out.append(Source(group.name, tenant, "PORT OF LOADING", rows))
            continue
        for f in _fields(db, group.id):
            if not re.fullmatch(spec.labels, f.label_name or "", re.I):
                continue
            if spec.kind == "options":
                rows = [_option(o) for o in f.fixed_options or [] if _clean(o)]
            else:
                owner = Ref.custom_field_id if isinstance(f, CustomField) else Ref.mark_id
                found = db.query(Ref.match_value_1, Ref.match_value_2, Ref.match_value_3, Ref.resolved_value).filter(
                    owner == f.id, Ref.is_active.is_(True)).all()
                rows = [_row(code, a, {"S": "Sea", "A": "Air"}.get(b, b), c) if spec.key == "customs_house"
                        else _row(code, b, a) for a, b, c, code in found]
            rows = [r for r in rows if r["code"]]
            if rows:
                out.append(Source(group.name, tenant, f.label_name, rows))
    return out


def _built_in(spec: ListSpec) -> list[dict]:
    if spec.built_in == "unit":
        return [_row(u) for u in sorted(erp_masters.UQC)]
    return [_row(r["code"], r["name"]) for r in erp_masters.master_list(spec.built_in)] if spec.built_in else []


# ---------------------------------------------------------------- a set of rows to put in

@dataclass
class Incoming:
    rows: dict[tuple, dict] = field(default_factory=dict)       # key -> row + "source"
    skipped: list[dict] = field(default_factory=list)           # {"value", "reason"}


def from_templates(db: Session, spec: ListSpec) -> Incoming:
    """The built-in list plus what the approved templates carry.

    A port or customs house row says which code a NAME gets. One that only ONE customer's templates
    carry, when other customers' hold this list too, may be that customer's own rule: it is left out
    and named, for a person to decide. A dropdown only lists codes that exist, so those all go in."""
    out = Incoming()
    for row in _built_in(spec):
        out.rows.setdefault(_key(spec, row), {**row, "source": BUILT_IN})
    found = sources(db, spec)
    tenants = {s.tenant for s in found}
    who: dict[tuple, set[str]] = defaultdict(set)
    for s in found:
        for row in s.rows:
            who[_key(spec, row)].add(s.tenant)
    left_out: set[tuple] = set()
    for s in found:
        for row in s.rows:
            k = _key(spec, row)
            if k in out.rows:
                # The built-in list may know the code without a name.
                if not out.rows[k]["name"] and row["name"]:
                    out.rows[k]["name"] = row["name"]
            elif spec.kind != "options" and len(tenants) > 1 and len(who[k]) == 1:
                if k not in left_out:
                    left_out.add(k)
                    out.skipped.append({"value": _show(row), "reason": f"only {s.tenant} has it ({s.template})"})
            else:
                out.rows[k] = {**row, "source": s.template[:255]}
    if not out.rows:
        raise ListError("No approved template carries this list.")
    return out


def _show(row: dict) -> str:
    return " · ".join(row[f] for f in FIELDS if row[f])


def parse_file(spec: ListSpec, content: bytes, file_name: str) -> Incoming:
    """An Excel / CSV file with the same columns the download has."""
    if len(content) > MAX_FILE_BYTES:
        raise ListError("That file is too big (20 MB at most).")
    try:
        raw = _rows_of(content, file_name)
    except TariffError as exc:
        raise ListError("Upload an Excel (.xlsx) or CSV file that opens.") from exc
    wanted = {_same(h): f for f, h in zip(FIELDS, spec.headers)}
    at, cols = None, {}
    for i, row in enumerate(raw[:20]):
        cols = {wanted[_same(c)]: j for j, c in enumerate(row) if _same(c) in wanted}
        if all(f in cols for f in spec.key_fields):
            at = i
            break
    if at is None:
        raise ListError(f"The first sheet needs these column headers: {', '.join(spec.headers)}.")
    out = Incoming()
    limits = {"code": 100, "name": 255, "extra": 255, "note": 500}
    for n, cells in enumerate(raw[at + 1:], start=at + 2):
        row = _row(**{f: cells[j] if j < len(cells) else "" for f, j in cols.items()})
        if not any(row.values()):
            continue
        if not row["code"]:
            out.skipped.append({"value": f"Row {n}: {_show(row)}"[:120], "reason": "no code"})
        elif any(len(row[f]) > limits[f] for f in FIELDS):
            out.skipped.append({"value": f"Row {n}: {row['code'][:40]}", "reason": "too long"})
        elif _key(spec, row) in out.rows:
            out.skipped.append({"value": f"Row {n}: {_show(row)}"[:120], "reason": "repeated, the first one is kept"})
        else:
            out.rows[_key(spec, row)] = {**row, "source": (file_name or "file")[:255]}
    if not out.rows:
        raise ListError("No codes found in that file.")
    return out


# ---------------------------------------------------------------- preview and apply

def _plan(db: Session, spec: ListSpec, inc: Incoming, replace: bool) -> dict:
    current = {_key(spec, {f: getattr(i, f) for f in FIELDS}): i
               for i in db.query(CommonListItem).filter(CommonListItem.list_key == spec.key)}
    added = [k for k in inc.rows if k not in current]
    changed, reactivated, off = [], [], []
    if replace:
        changed = [k for k, r in inc.rows.items() if k in current and any(getattr(current[k], f) != r[f] for f in FIELDS)]
        reactivated = [k for k in inc.rows if k in current and not current[k].is_active]
        off = [k for k, i in current.items() if i.is_active and k not in inc.rows]
    return {"current": current, "added": added, "changed": changed, "reactivated": reactivated, "deactivated": off}


def _summary(inc: Incoming, plan: dict) -> dict:
    active = sum(1 for i in plan["current"].values() if i.is_active)
    return {
        "total": len(inc.rows), "active_now": active,
        **{k: len(plan[k]) for k in ("added", "changed", "reactivated", "deactivated")},
        "examples_added": [_show(inc.rows[k]) for k in plan["added"][:10]],
        "examples_deactivated": [_show({f: getattr(plan["current"][k], f) for f in FIELDS}) for k in plan["deactivated"][:10]],
        "skipped": len(inc.skipped), "examples_skipped": inc.skipped[:20],
        "large_removal": active > 0 and len(plan["deactivated"]) > active * 0.10,
    }


def preview(db: Session, spec: ListSpec, inc: Incoming, replace: bool) -> dict:
    return _summary(inc, _plan(db, spec, inc, replace))


def apply(db: Session, spec: ListSpec, inc: Incoming, replace: bool, source: str, by: str | None) -> dict:
    """Write it, in one transaction. Commits. Only the two common-list tables are written."""
    plan = _plan(db, spec, inc, replace)
    out = _summary(inc, plan)
    current = plan["current"]
    if plan["added"]:
        db.execute(insert(CommonListItem), [{**inc.rows[k], "list_key": spec.key, "is_active": True} for k in plan["added"]])
    for k in plan["changed"]:
        for f in (*FIELDS, "source"):
            setattr(current[k], f, inc.rows[k][f])
    for k in plan["reactivated"]:
        current[k].is_active, current[k].deactivated_at = True, None
    now = datetime.now(timezone.utc)
    for k in plan["deactivated"]:
        current[k].is_active, current[k].deactivated_at = False, now
    db.add(CommonListChange(
        list_key=spec.key, source=source[:255], changed_by=(by or "")[:255] or None,
        **{k: out[k] for k in ("total", "added", "changed", "deactivated", "reactivated", "skipped")}))
    db.commit()
    return out


# ---------------------------------------------------------------- reading

def overview(db: Session) -> list[dict]:
    counts = {(k, a): n for k, a, n in db.query(CommonListItem.list_key, CommonListItem.is_active, func.count())
              .group_by(CommonListItem.list_key, CommonListItem.is_active)}
    return [{"key": s.key, "title": s.title, "about": s.about, "headers": list(s.headers), "in_templates": bool(s.kind),
             "active": counts.get((s.key, True), 0), "inactive": counts.get((s.key, False), 0)} for s in LISTS.values()]


def row_out(i: CommonListItem) -> dict:
    return {"id": i.id, **{f: getattr(i, f) for f in FIELDS}, "source": i.source, "is_active": i.is_active}


def search(db: Session, spec: ListSpec, q: str = "", include_inactive: bool = False, page: int = 1, page_size: int = 25) -> dict:
    query = db.query(CommonListItem).filter(CommonListItem.list_key == spec.key)
    if not include_inactive:
        query = query.filter(CommonListItem.is_active.is_(True))
    for word in _clean(q).lower().split()[:6]:
        query = query.filter(or_(*[func.lower(getattr(CommonListItem, f)).contains(word, autoescape=True) for f in FIELDS]))
    total = query.count()
    rows = (query.order_by(CommonListItem.code, CommonListItem.name, CommonListItem.id)
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"total": total, "rows": [row_out(i) for i in rows]}


def history(db: Session, spec: ListSpec) -> list[dict]:
    rows = (db.query(CommonListChange).filter(CommonListChange.list_key == spec.key)
            .order_by(CommonListChange.created_at.desc()).limit(50).all())
    return [{"id": c.id, "source": c.source, "by": c.changed_by, "at": c.created_at.isoformat() if c.created_at else None,
             **{k: getattr(c, k) for k in ("total", "added", "changed", "deactivated", "reactivated", "skipped")}} for c in rows]


def compare(db: Session, spec: ListSpec) -> list[dict]:
    """Each template's own copy against the common list - to check both before any template uses it."""
    common: dict[tuple, dict] = {}
    for i in db.query(CommonListItem).filter(CommonListItem.list_key == spec.key, CommonListItem.is_active.is_(True)):
        row = {f: getattr(i, f) for f in FIELDS}
        common[_key(spec, row)] = row
    out = []
    for s in sources(db, spec):
        mine = {_key(spec, r): r for r in s.rows}
        # A loading port list is for Air or for Sea: only that half can be "missing" from it.
        kinds = {r["extra"] for r in s.rows} if spec.kind == "loading" else None
        only_template = [r for k, r in mine.items() if k not in common]
        only_common = [r for k, r in common.items() if k not in mine and (kinds is None or r["extra"] in kinds)]
        renamed = [f"{r['code']}: {r['name']} / {common[k]['name']}" for k, r in mine.items()
                   if k in common and "name" not in spec.key_fields and r["name"] and _same(r["name"]) != _same(common[k]["name"])]
        out.append({
            "template": s.template, "tenant": s.tenant, "field": s.field, "rows": len(mine),
            "same": len(mine) - len(only_template),
            "only_template": len(only_template), "examples_only_template": [_show(r) for r in only_template[:20]],
            "only_common": len(only_common), "examples_only_common": [_show(r) for r in only_common[:20]],
            "name_differs": len(renamed), "examples_name_differs": renamed[:20],
        })
    return out
