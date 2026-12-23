"""Product Master phase 3: loading products in - a copy / re-sync of a Shipment Type's CTH dump, or an
uploaded product file with a column mapping. See app/models/product_master.py (ProductImport).

Read only towards everything that exists: the dump workbook is opened read-only (never written, no
sidecar made), and the dump lookup's own column choice and spelling rules are reused so a product is
keyed exactly as the job lookup keys it. Nothing on a job reads the Product Master yet.

A product is one row per (importer, part code, description, CTH), like a dump row. Outcomes of a load:
    add        new product
    update     same product, CTH or texts changed (only where this file may change it - below)
    same       nothing to change
    conflict   the product already has a different CTH from another source: kept, listed for a person
    skip       no CTH / not 8 digits, or neither part code nor description
    repeat     the same product twice in the file (the first row is kept)
    switch_off (dump re-sync) a product only this dump had, now gone from it: status inactive, never deleted

Who may change a product's CTH: a dump re-sync changes a product that this dump alone brought in and
nobody edited; an upload changes one only when "replace" was chosen. Everything else is a conflict.

Duty values (uploads only): the mapping may also name, per duty type in Cargora's Duty Types list, the
column of its notification / serial no. / flag / exemption type. Each row's values go on that row's
product as a value with no conditions (any importer, Shipment Type, origin, date). Outcomes:
    duty_add        new value
    duty_same       the product already has exactly this value
    duty_update     another value was there and "replace" was chosen: changed in place
    duty_conflict   another value is there (kept, listed), or several dated ones
    duty_skip       a notification that is not "number / year", or a serial / flag without notification
    duty_to_check   (counted on top) the notification is not in force in Cargora's Notifications list
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy.orm import Session

from app.core import material_master as mm
from app.core import product_master as pm
from app.core.config import get_settings
from app.models.mixins import new_uuid
from app.models.product_master import Product, ProductColumnMapping, ProductDutyTreatment, ProductImport

logger = logging.getLogger(__name__)

# Fields a file can be mapped to; the duty value columns come from the Duty Types list (fields()).
FIELDS = (
    ("part_code", "Part code"),
    ("description", "Description"),
    ("cth", "CTH"),
    ("general_description", "General Description"),
    ("end_use", "End Use"),
    ("importer", "Importer / Exporter"),
)
FIELD_KEYS = tuple(k for k, _ in FIELDS)
DUTY_PREFIX = "duty."
PART_LABELS = {"notification": "Notification", "serial": "Serial no.", "flag": "Flag", "type": "Exemption type"}
PART_FIELD = {"notification": "notification", "serial": "serial", "flag": "flag", "type": "treatment_type"}
DUTY_OUTCOMES = ("duty_add", "duty_same", "duty_update", "duty_conflict", "duty_skip", "duty_to_check")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
SAMPLES = 25
# False in tests: the work runs inside the request on the test's own session.
BACKGROUND = True


class ImportError_(Exception):
    """Something to tell the person (bad file, missing column)."""


def _now():
    return datetime.now(timezone.utc)


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


# ---------------------------------------------------------------- files

def imports_dir() -> Path:
    d = Path(get_settings().uploads_dir) / "product_master" / "imports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _rows(path: Path) -> Iterator[list]:
    """Every row of the file's first sheet, as a list of cells (read only)."""
    name = path.name.lower()
    if name.endswith(".csv"):
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        yield from csv.reader(io.StringIO(text))
        return
    import openpyxl

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any unreadable workbook is the same answer
        raise ImportError_("Could not open that file as Excel (.xlsx) or CSV.") from exc
    try:
        for row in wb[wb.sheetnames[0]].iter_rows(values_only=True):
            yield list(row)
    finally:
        wb.close()


def read_head(path: Path, n: int = 5) -> tuple[list[str], list[list[str]]]:
    """The headings (row 1) and the first n data rows."""
    it = _rows(path)
    headers = [_text(h) for h in next(it, [])]
    if not any(headers):
        raise ImportError_("Row 1 of the first sheet must hold the column headings.")
    sample = []
    for row in it:
        if any(c not in (None, "") for c in row):
            sample.append([_text(c) for c in row])
        if len(sample) >= n:
            break
    return headers, sample


def duty_fields(db: Session) -> list[tuple[str, str, str, str]]:
    """(field key, duty code, part, label) for every part of every active duty type."""
    out = []
    for d in pm.ensure_duty_types(db):
        if not d.is_active:
            continue
        for part in pm.valid_parts(d.parts):
            out.append((f"{DUTY_PREFIX}{d.code}.{part}", d.code, part, f"{d.name} - {PART_LABELS[part]}"))
    return out


def fields(db: Session) -> list[dict]:
    """What a column can be mapped to: the product fields, then the duty value columns (group "duty")."""
    return ([{"key": k, "label": label, "group": "product"} for k, label in FIELDS]
            + [{"key": k, "label": label, "group": "duty", "duty_type": code, "part": part}
               for k, code, part, label in duty_fields(db)])


# Words a heading uses for a duty / a part. A duty type added later is still found by its code and name.
_DUTY_WORDS = {
    "BCD": ("bcd", "basic"),
    "SWS": ("sws", "social welfare"),
    "IGST_LEVY": ("igst",),
    "IGST_EXEMPTION": ("igst exem", "igst exm", "igst exmp", "igst exempt"),
    "COMP_CESS": ("comp cess", "compensation cess", "gst cess", "compensation"),
    "AIDC": ("aidc", "agri"),
}
_PART_WORDS = {
    "notification": ("notn", "noti", "notif", "not no"),
    "serial": ("sr", "sl", "serial", "s no", "sno", "srno", "slno"),
    "flag": ("flag",),
    "type": ("type",),
}


def _tokens(text: str) -> list[str]:
    """Words of a heading, also split where the case changes: "IGST_LevyNotn" -> igst, levy, notn."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or ""))
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return re.findall(r"[a-z0-9]+", text.lower())


def _has(tokens: list[str], phrase: str) -> bool:
    """The phrase's words, in order, at the start of consecutive words of the heading. Short words
    (3 letters or fewer: "sr", "bcd", "s no") must be the whole word, so "sws notn" is not "s no"."""
    words = _tokens(phrase)
    if not words:
        return False
    for i in range(len(tokens) - len(words) + 1):
        if all(tokens[i + j] == w if len(w) <= 3 else tokens[i + j].startswith(w) for j, w in enumerate(words)):
            return True
    return False


def part_of(tokens: list[str]) -> str | None:
    """The part a heading is about. "Notn Sr No" / "NotnFlag" / "NotnType" are the serial / flag / type OF
    the notification, so the notification counts only when nothing else is named."""
    parts = [p for p, words in _PART_WORDS.items() if any(_has(tokens, w) for w in words)]
    if len(parts) > 1 and "notification" in parts:
        parts.remove("notification")
    return parts[0] if len(parts) == 1 else None


def _duty_of(tokens: list[str], codes: dict[str, str]) -> str | None:
    """The duty a heading is about: the one with the longest matching word."""
    best, length = None, 0
    for code, name in codes.items():
        for w in _DUTY_WORDS.get(code, ()) + (code.lower().replace("_", " "), name.lower()):
            if len(w) > length and _has(tokens, w):
                best, length = code, len(w)
    return best


def suggest_duty_mapping(headers: list[str], db: Session, taken: set[str]) -> dict[str, str]:
    """Duty value columns by their headings, e.g. "BCD Notn" / "BCD Sr No" / "IGST Exm Flag". A duty
    whose notification column is not found is left out (its other columns mean nothing alone)."""
    codes = {d.code: d.name for d in pm.ensure_duty_types(db) if d.is_active}
    keys = {k for k, *_ in duty_fields(db)}
    out: dict[str, str] = {}
    for h in headers:
        if not h or h in taken:
            continue
        tokens = _tokens(h)
        code = _duty_of(tokens, codes)
        if code is None:
            continue
        part = part_of(tokens)
        if part is None:
            continue
        key = f"{DUTY_PREFIX}{code}.{part}"
        if key in keys and key not in out:
            out[key] = h
    with_notn = {k.split(".")[1] for k in out if k.endswith(".notification")}
    return {k: v for k, v in out.items() if k.split(".")[1] in with_notn}


def signature(headers: list[str]) -> str:
    return hashlib.sha1("|".join(h.strip().lower() for h in headers).encode()).hexdigest()


_CTH_STRONG = ("cth", "hsn", "hs code", "hs_code", "hscode", "tariff", "ritc", "comm./imp", "itc")


def suggest_mapping(headers: list[str], like_dump: bool = False) -> dict[str, str]:
    """Field -> heading. For a dump (like_dump) part code, description and CTH use the dump lookup's
    own heading hints, so a dump is read with exactly the columns jobs read. For an upload the CTH
    column is looked for by its clear names first (HSN, CTH, HS code ...), and the part code column is
    never the same as the CTH column."""
    def at(i):
        return headers[i] if i is not None else ""

    if like_dump:
        cth_i = mm._pick(headers, mm._CODE_HINTS, exclude=("desc",))
    else:
        cth_i = mm._pick(headers, _CTH_STRONG, exclude=("desc",))
        if cth_i is None:
            cth_i = mm._pick(headers, mm._CODE_HINTS, exclude=("desc", "item", "part", "material"))
    part_i = mm._pick(headers, mm._MATERIAL_HINTS, exclude=("desc",))
    if part_i == cth_i and not like_dump:
        part_i = None
    out = {
        "part_code": at(part_i),
        "description": at(mm._pick(headers, ("desc",))) or ("" if like_dump else at(mm._pick(headers, ("name",)))),
        "cth": at(cth_i),
        "general_description": at(mm._pick(headers, ("general desc", "general_desc"))),
        "end_use": at(mm._pick(headers, ("end use", "end_use", "enduse"))),
        "importer": at(mm._pick(headers, ("importer", "consignee", "customer", "exporter", "party"),
                                exclude=("code", "desc"))),
    }
    if out["description"] and out["description"] == out["general_description"]:
        out["description"] = ""
    return {k: v for k, v in out.items() if v}


def saved_mapping(db: Session, tenant_id: str, headers: list[str]) -> dict | None:
    row = (db.query(ProductColumnMapping)
           .filter(ProductColumnMapping.tenant_id == tenant_id, ProductColumnMapping.signature == signature(headers))
           .first())
    return dict(row.mapping) if row else None


def remember_mapping(db: Session, tenant_id: str, headers: list[str], mapping: dict, by_name: str) -> None:
    sig = signature(headers)
    row = (db.query(ProductColumnMapping)
           .filter(ProductColumnMapping.tenant_id == tenant_id, ProductColumnMapping.signature == sig).first())
    if row is None:
        row = ProductColumnMapping(tenant_id=tenant_id, signature=sig)
        db.add(row)
    row.headers, row.mapping, row.by_name = list(headers), dict(mapping), by_name


def check_mapping(headers: list[str], mapping: dict, keys=FIELD_KEYS) -> dict[str, str]:
    """Only known fields and headings that exist; CTH and (part code or description) required."""
    clean = {k: v for k, v in (mapping or {}).items() if k in keys and v and v in headers}
    if "cth" not in clean:
        raise ImportError_("Pick the column that holds the CTH.")
    if "part_code" not in clean and "description" not in clean:
        raise ImportError_("Pick the part code column, the description column, or both.")
    duty_notn = {k.split(".")[1] for k in clean if k.startswith(DUTY_PREFIX) and k.endswith(".notification")}
    lone = sorted({k.split(".")[1] for k in clean if k.startswith(DUTY_PREFIX)} - duty_notn)
    if lone:
        raise ImportError_(f"Pick the notification column for {', '.join(lone)} too, or none of its columns.")
    return clean


def mapped_rows(path: Path, mapping: dict[str, str]) -> Iterator[tuple[int, dict]]:
    """(sheet row number, {field: text}) for every non-empty data row."""
    it = _rows(path)
    headers = [_text(h) for h in next(it, [])]
    idx = {f: headers.index(h) for f, h in mapping.items() if h in headers}
    for n, row in enumerate(it, start=2):
        if not any(c not in (None, "") for c in row):
            continue
        yield n, {f: _text(row[i]) if i < len(row) else "" for f, i in idx.items()}


# ---------------------------------------------------------------- dumps (read only)

def dump_path(group_id: str) -> Path | None:
    p = mm.master_path(group_id)
    return p if p.exists() else None


def dump_stamp(group_id: str) -> str:
    p = dump_path(group_id)
    if p is None:
        return ""
    _, size, mtime = mm._stamp(p)
    return f"{size}:{mtime}"


def dump_name(group_id: str) -> str:
    p = dump_path(group_id)
    return (mm.original_name(group_id) or (p.name if p else ""))


# ---------------------------------------------------------------- the plan

def _existing(db: Session, tenant_id: str) -> list[dict]:
    cols = (Product.id, Product.importer_key, Product.part_key, Product.description_key, Product.cth,
            Product.general_description, Product.end_use, Product.status, Product.source, Product.sources,
            Product.dump_rows)
    return [{"id": r.id, "key": (r.importer_key, r.part_key, r.description_key), "cth": r.cth,
             "general_description": r.general_description, "end_use": r.end_use, "status": r.status,
             "source": r.source, "sources": list(r.sources or []), "dump_rows": dict(r.dump_rows or {})}
            for r in db.query(*cols).filter(Product.tenant_id == tenant_id).all()]


def _existing_duties(db: Session, tenant_id: str, today) -> dict[tuple, list[dict]]:
    """(product id, duty type) -> its active values with no conditions that have not ended."""
    T = ProductDutyTreatment
    q = (db.query(T.id, T.product_id, T.duty_type, T.notification, T.notification_key, T.serial, T.flag,
                  T.treatment_type, T.valid_until)
         .filter(T.tenant_id == tenant_id, T.status == "active", T.importer_key == "", T.origin_country == "",
                 T.group_id.is_(None)))
    out: dict[tuple, list[dict]] = {}
    for r in q.all():
        if r.valid_until is not None and r.valid_until < today:
            continue
        out.setdefault((r.product_id, r.duty_type), []).append(
            {"id": r.id, "notification": r.notification, "notification_key": r.notification_key,
             "serial": r.serial, "flag": r.flag, "treatment_type": r.treatment_type})
    return out


def _duty_text(v: dict) -> str:
    return " / ".join(x for x in (v["notification"], v["serial"], v["flag"], v["treatment_type"]) if x)


def plan(db: Session, imp: ProductImport, path: Path) -> dict:
    """What loading this file would do. Returns counts, samples and the row changes.

    A product row is importer + part code + description + CTH, like a row of a dump: when a file lists
    the same part and description under two CTHs, both are kept, so the lookup sees the same ambiguity
    the dump lookup sees (and asks the operator instead of guessing)."""
    tenant_id, tag = imp.tenant_id, (f"dump:{imp.group_id}" if imp.kind == "dump" else f"upload:{imp.id}")
    replace = imp.kind == "upload" and (imp.options or {}).get("on_conflict") == "replace"
    fixed_importer = _text((imp.options or {}).get("importer"))
    rows = _existing(db, tenant_id)
    by4 = {(*r["key"], r["cth"]): r for r in rows}
    by3: dict[tuple, list] = {}
    for r in rows:
        by3.setdefault(r["key"], []).append(r)
    # reorder (dump only): products whose row number in this dump is new or moved - nothing a person sees,
    # but the lookup reads in dump order, so it is still worth loading.
    counts = {k: 0 for k in ("rows", "add", "update", "same", "conflict", "skip", "repeat", "switch_off", "reorder")}
    samples: dict[str, list] = {k: [] for k in ("add", "update", "conflict", "skip", "repeat", "switch_off")}
    inserts, updates = [], {}
    # Duty value columns of this mapping: duty code -> {part: field}.
    duty_cols: dict[str, dict[str, str]] = {}
    for f in (imp.mapping or {}):
        if f.startswith(DUTY_PREFIX):
            _, code, part = f.split(".", 2)
            duty_cols.setdefault(code, {})[part] = f
    duty_inserts, duty_updates, duty_history, duty_seen = [], [], [], set()
    if duty_cols:
        today = _now().date()
        old_duties = _existing_duties(db, tenant_id, today)
        notn_index = pm.notification_index(db)
        for k in DUTY_OUTCOMES:
            counts[k] = 0
        for k in ("duty_conflict", "duty_skip", "duty_update", "duty_to_check"):
            samples[k] = []
    who = imp.applied_by_name or imp.by_name
    verified = bool((imp.options or {}).get("duty_verified"))

    def duties_of(product_id: str, row: dict, show: dict) -> None:
        """This row's duty values onto product_id (counted; inserts / updates collected)."""
        for code, parts in duty_cols.items():
            value = {PART_FIELD[p]: row.get(f, "") for p, f in parts.items()}
            value = {k: value.get(k, "") for k in ("notification", "serial", "flag", "treatment_type")}
            if not any(value.values()):
                continue
            item = {**show, "duty": code, "new": _duty_text(value)}
            if not value["notification"]:
                note("duty_skip", {**item, "reason": f"{code}: no notification"})
                continue
            if not pm._NOTN_RE.match(value["notification"]):
                note("duty_skip", {**item, "reason": f"{code}: notification must look like 50/2017"})
                continue
            if (product_id, code) in duty_seen:
                continue                      # the same product twice in the file: the first row counts
            duty_seen.add((product_id, code))
            value["notification_key"] = pm.notification_key(value["notification"])
            if pm.notification_check(notn_index, value["notification"], code) != pm.NOTN_OK:
                note("duty_to_check", {**item, "reason": "not in force in the Notifications list"})
            have = old_duties.get((product_id, code), [])
            same = [h for h in have if h["notification_key"] == value["notification_key"] and all(
                h[k] == value[k] for k in ("serial", "flag", "treatment_type"))]
            if same:
                counts["duty_same"] += 1
            elif not have:
                duty_inserts.append({"id": new_uuid(), "tenant_id": tenant_id, "product_id": product_id,
                                     "duty_type": code, **value, "importer_key": "", "origin_country": "",
                                     "group_id": None, "valid_from": None, "valid_until": None, "status": "active",
                                     "verified": verified, "source": imp.kind, "source_ref": imp.file_name[:255],
                                     "created_by_name": who, "updated_by_name": who})
                counts["duty_add"] += 1
            elif replace and len(have) == 1:
                duty_updates.append({"id": have[0]["id"], **value, "verified": verified, "source": imp.kind,
                                     "source_ref": imp.file_name[:255], "updated_by_name": who})
                duty_history.append((product_id, {**have[0], "duty_type": code},
                                     {"id": have[0]["id"], "duty_type": code, **value}))
                note("duty_update", {**item, "current": _duty_text(have[0])})
            else:
                note("duty_conflict", {**item, "current": "; ".join(_duty_text(h) for h in have),
                                       "reason": "has another value"
                                       if len(have) == 1 else "has several dated values"})
    seen4, seen3, seen_ids = set(), {}, set()

    def note(kind, item):
        counts[kind] += 1
        if kind in samples and len(samples[kind]) < SAMPLES:
            samples[kind].append(item)

    def owned(r) -> bool:
        return r["sources"] in ([tag], []) and r["source"] == imp.kind

    def change_of(r) -> dict:
        return updates.setdefault(r["id"], {"id": r["id"]})

    gid = imp.group_id if imp.kind == "dump" else None

    def place(r, n) -> None:
        """Remember this product's row number in the dump (the lookup reads in dump order)."""
        if gid and r["dump_rows"].get(gid) != n:
            counts["reorder"] += 1
            r["dump_rows"] = {**r["dump_rows"], gid: n}
            change_of(r)["dump_rows"] = r["dump_rows"]

    for n, row in mapped_rows(path, imp.mapping):
        counts["rows"] += 1
        part, desc = row.get("part_code", ""), row.get("description", "")
        importer = fixed_importer or row.get("importer", "")
        key = (pm.importer_key(importer), pm.part_key(part), pm.description_key(desc))
        cth = pm.cth_code(row.get("cth", ""))
        show = {"row": n, "part_code": part, "description": desc[:120], "cth": cth or row.get("cth", "")}
        if not key[1] and not key[2]:
            note("skip", {**show, "reason": "no part code or description"})
            continue
        if len(cth) != 8:
            note("skip", {**show, "reason": "no 8-digit CTH"})
            continue
        if (*key, cth) in seen4:
            note("repeat", show)
            continue
        seen4.add((*key, cth))
        in_file_multi = bool(seen3.get(key))
        seen3.setdefault(key, set()).add(cth)
        gen, use = row.get("general_description", ""), row.get("end_use", "")
        cur = by4.get((*key, cth))
        if cur is None and not in_file_multi:
            others = [r for r in by3.get(key, []) if r["id"] not in seen_ids]
            if others:
                movable = [r for r in others if owned(r) or replace]
                if len(movable) == 1 and len(others) == 1:
                    # This file changed the product's CTH (its own dump, or an upload told to replace).
                    cur = movable[0]
                    change_of(cur)["cth"] = cth
                    by4.pop((*key, cur["cth"]), None)
                    cur["cth"] = cth
                    by4[(*key, cth)] = cur
                    note("update", {**show, "current": others[0]["cth"], "changed": ["cth"]})
                else:
                    note("conflict", {**show, "current": ", ".join(sorted({r["cth"] for r in others})),
                                      "reason": "the Product Master has another CTH"})
                    for r in others:
                        place(r, n)
                        if tag not in r["sources"]:
                            change_of(r)["sources"] = r["sources"] + [tag]
                            r["sources"] = r["sources"] + [tag]
                        seen_ids.add(r["id"])
                    continue
        if cur is None:
            pid = new_uuid()
            inserts.append({"id": pid, "tenant_id": tenant_id, "part_code": part, "part_key": key[1],
                            "description": desc, "description_key": key[2], "cth": cth,
                            "general_description": gen, "end_use": use, "importer": importer,
                            "importer_key": key[0], "extra": {}, "status": "active", "verified": False,
                            "source": imp.kind, "source_ref": imp.file_name[:255], "sources": [tag],
                            "dump_rows": ({gid: n} if gid else {}),
                            "created_by_name": imp.applied_by_name or imp.by_name,
                            "updated_by_name": imp.applied_by_name or imp.by_name})
            seen_ids.add(pid)
            note("add", {**show, **({"reason": "the file lists this product under another CTH too"} if in_file_multi else {})})
            if duty_cols:
                duties_of(pid, row, show)
            continue
        seen_ids.add(cur["id"])
        place(cur, n)
        if duty_cols:
            duties_of(cur["id"], row, show)
        was_update = cur["id"] in updates and "cth" in updates[cur["id"]]
        change: dict = {}
        if tag not in cur["sources"]:
            change["sources"] = cur["sources"] + [tag]
            cur["sources"] = change["sources"]
        if cur["status"] != "active" and (owned(cur) or replace):
            change["status"] = "active"
        for f, v in (("general_description", gen), ("end_use", use)):
            if v and cur[f] != v and (owned(cur) or replace or not cur[f]):
                change[f] = v
        if change:
            change_of(cur).update(change)
            visible = {k for k in change if k != "sources"}
            if visible and not was_update:
                note("update", {**show, "current": cur["cth"], "changed": sorted(visible)})
            elif not was_update:
                counts["same"] += 1
        elif not was_update:
            counts["same"] += 1

    if imp.kind == "dump":
        for r in rows:
            if tag in r["sources"] and r["id"] not in seen_ids:
                left = [s for s in r["sources"] if s != tag]
                change = change_of(r)
                change["sources"] = left
                if gid in r["dump_rows"]:
                    change["dump_rows"] = {k: v for k, v in r["dump_rows"].items() if k != gid}
                if not left and r["source"] == "dump" and r["status"] == "active":
                    change["status"] = "inactive"
                    note("switch_off", {"part_code": r["key"][1], "description": r["key"][2][:120], "cth": r["cth"]})
    return {"counts": counts, "samples": samples, "inserts": inserts, "updates": list(updates.values()),
            "duty_inserts": duty_inserts, "duty_updates": duty_updates, "duty_history": duty_history}


def _apply(db: Session, imp: ProductImport, result: dict) -> None:
    now = _now()
    who = imp.applied_by_name or imp.by_name
    for i in range(0, len(result["inserts"]), 2000):
        chunk = [{**r, "created_at": now, "updated_at": now} for r in result["inserts"][i:i + 2000]]
        db.bulk_insert_mappings(Product, chunk)
    ups = [{**u, "updated_at": now, **({"updated_by_name": who} if set(u) - {"id", "sources", "dump_rows"} else {})}
           for u in result["updates"]]
    for i in range(0, len(ups), 2000):
        db.bulk_update_mappings(Product, ups[i:i + 2000])
    duty_ins = [{**r, "created_at": now, "updated_at": now} for r in result.get("duty_inserts", [])]
    for i in range(0, len(duty_ins), 2000):
        db.bulk_insert_mappings(ProductDutyTreatment, duty_ins[i:i + 2000])
    duty_ups = [{**u, "updated_at": now} for u in result.get("duty_updates", [])]
    for i in range(0, len(duty_ups), 2000):
        db.bulk_update_mappings(ProductDutyTreatment, duty_ups[i:i + 2000])
    # A value replaced in place keeps its old one in the product's history (added ones are counted
    # on the import's own history row below).
    for product_id, before, after in result.get("duty_history", []):
        pm.record_change(db, imp.tenant_id, "treatment", product_id, "edited", before, after, by_name=who,
                         note=f"replaced by upload {imp.file_name}"[:255])
    pm.record_change(db, imp.tenant_id, "import", imp.id, "created", None,
                     {"kind": imp.kind, "file": imp.file_name, "counts": result["counts"]},
                     by_name=who, note="product import")


# ---------------------------------------------------------------- running

def _source_path(imp: ProductImport) -> Path:
    if imp.kind == "dump":
        p = dump_path(imp.group_id or "")
        if p is None:
            raise ImportError_("This Shipment Type has no CTH dump any more.")
        return p
    p = Path(imp.stored_path)
    if not p.exists():
        raise ImportError_("The uploaded file is no longer on the server - upload it again.")
    return p


def work(db: Session, import_id: str, apply: bool) -> None:
    """Count (apply=False) or load (apply=True) one import. Writes its status; never raises."""
    imp = db.get(ProductImport, import_id)
    if imp is None:
        return
    try:
        path = _source_path(imp)
        if imp.kind == "dump" and not imp.mapping:
            headers, _ = read_head(path, 0)
            imp.headers, imp.mapping = headers, check_mapping(headers, suggest_mapping(headers, like_dump=True))
        if apply and imp.kind == "dump" and imp.dump_stamp and imp.dump_stamp != dump_stamp(imp.group_id or ""):
            raise ImportError_("The dump was changed after this preview. Start a new copy to see the new counts.")
        result = plan(db, imp, path)
        imp.counts, imp.samples = result["counts"], result["samples"]
        if apply:
            _apply(db, imp, result)
            imp.status = "done"
        else:
            imp.status = "ready"
        imp.error = ""
        db.commit()
    except Exception as exc:  # noqa: BLE001 - the page shows the reason; the server log keeps the detail
        db.rollback()
        imp = db.get(ProductImport, import_id)
        if imp is not None:
            imp.status = "failed"
            imp.error = str(exc) if isinstance(exc, ImportError_) else "Something went wrong reading the file."
            db.commit()
        if not isinstance(exc, ImportError_):
            logger.exception("product import %s failed", import_id)


def start(db: Session, import_id: str, apply: bool) -> None:
    """Run work() on its own thread and session (a dump of 80,000 rows takes ~30 s to read)."""
    if not BACKGROUND:
        work(db, import_id, apply)
        return
    from app.db.session import SessionLocal

    def _run():
        s = SessionLocal()
        try:
            work(s, import_id, apply)
        finally:
            s.close()

    threading.Thread(target=_run, daemon=True, name=f"product-import-{import_id[:8]}").start()


# ---------------------------------------------------------------- CTH phase 2: the dump and the Product Master stay together

# group_id -> True while a re-sync of that dump runs and another change came in meanwhile (one more run then).
_RESYNC_RUNNING: dict[str, bool] = {}
_RESYNC_LOCK = threading.Lock()


def follows_dump(db: Session, tenant_id: str, group_id: str) -> bool:
    """Has this Shipment Type's dump been copied into the Product Master (a finished dump load)?"""
    return db.query(ProductImport.id).filter(
        ProductImport.tenant_id == tenant_id, ProductImport.kind == "dump", ProductImport.group_id == group_id,
        ProductImport.status == "done").first() is not None


def _resync_once(db: Session, tenant_id: str, group_id: str, by_name: str) -> str | None:
    stamp = dump_stamp(group_id)
    if not stamp:
        return None
    imp = ProductImport(tenant_id=tenant_id, kind="dump", group_id=group_id, file_name=dump_name(group_id),
                        dump_stamp=stamp, status="applying", by_name=by_name, applied_by_name=by_name,
                        options={"auto": True})
    db.add(imp)
    db.commit()
    work(db, imp.id, apply=True)
    return imp.id


def resync_dump(db: Session, tenant_id: str, group_id: str, by_name: str = "") -> bool:
    """After the dump file was changed (CTH Master edit / add / upload, or a new dump uploaded): load it into
    the Product Master again, so a Shipment Type switched On never reads an older list than the dump.
    Only for a dump already copied once. The same rules as a person's re-sync (a product someone edited
    is kept and listed as a conflict). Runs in the background, one at a time per Shipment Type; never raises.
    Returns True when a re-sync was started or queued."""
    try:
        if not group_id or not follows_dump(db, tenant_id, group_id):
            return False
        by_name = (by_name or "CTH Master change")[:150]
        if not BACKGROUND:
            _resync_once(db, tenant_id, group_id, by_name)
            return True
        with _RESYNC_LOCK:
            if group_id in _RESYNC_RUNNING:
                _RESYNC_RUNNING[group_id] = True
                return True
            _RESYNC_RUNNING[group_id] = False
        from app.db.session import SessionLocal

        def _run():
            while True:
                s = SessionLocal()
                try:
                    _resync_once(s, tenant_id, group_id, by_name)
                except Exception:  # noqa: BLE001
                    logger.exception("product master: dump re-sync of %s failed", group_id)
                finally:
                    s.close()
                with _RESYNC_LOCK:
                    if _RESYNC_RUNNING.get(group_id):
                        _RESYNC_RUNNING[group_id] = False
                        continue
                    _RESYNC_RUNNING.pop(group_id, None)
                    return

        threading.Thread(target=_run, daemon=True, name=f"product-resync-{group_id[:8]}").start()
        return True
    except Exception:  # noqa: BLE001 - the dump change itself has succeeded; never undo it for this
        logger.exception("product master: could not start the dump re-sync of %s", group_id)
        return False
