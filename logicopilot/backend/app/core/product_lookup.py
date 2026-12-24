"""Product Master phase 5: the lookup engine - for a job line (part code, description, importer, origin,
Shipment Type, date) the CTH and the duty values from the Product Master, and what each was matched on.

Matching is today's dump lookup, not a copy of it: the Product Master rows are turned into exactly the
index material_master.load_master builds from a dump workbook (part code -> CTH; a part with several
CTHs keeps its rows for the description to decide; a description -> CTH only when the list agrees),
and material_master.lookup_cth_with_source / LookupAccel do the matching - exact part, multi-CTH part,
squashed, variant stem, exact description, fuzzy description (all-agree). So the order and the rules
can never drift apart. On top of that:
    importer first   the importer's own products are tried before the company-wide ones
    per template     a line of a Shipment Type (group_id) reads only the products that template may
                     use: those copied from ITS OWN dump ("dump:<group>" in Product.sources) or
                     given to it ("template:<group>"), plus products tied to no template (added by
                     upload or by hand: every template). So switching a template to the Product Master
                     gives exactly its dump's answers - 4S Sea Import does not suddenly get Air
                     Import's 62,000 parts (decision 22 Dec 2026, option 1). A line without a
                     template (Super Admin "Try a line" with none picked) reads the whole company.
    duty values      the matched product's values in force on the date, narrowest conditions first:
                     importer > Shipment Type > origin; ties -> verified, then the latest start

Nothing on a job calls this yet (phase 8). It is used by the Super Admin's "Try a line" and the
same-answer check against the dump.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import material_master as mm
from app.core import product_master as pm
from app.models.product_master import Product, ProductDutyTreatment


class _CopyOnRead(dict):
    """Hands out a copy of each variant-stem set, so nothing a lookup does can change the cached
    index. mm.lookup_cth_with_source used to take its answer out with set.pop() (fixed 2026-12-25,
    it now only reads); this stays as a guard."""

    def get(self, key, default=None):
        found = dict.get(self, key, default)
        return set(found) if isinstance(found, set) else found


def accel_for(master: dict[str, str]) -> mm.LookupAccel:
    """A LookupAccel safe to reuse for many lookups."""
    accel = mm.LookupAccel(master)
    accel.stem_groups = _CopyOnRead(accel.stem_groups)
    return accel


@dataclass
class _Index:
    master: dict[str, str]
    accel: mm.LookupAccel
    by_part: dict[str, list[tuple[str, str, str]]]      # part_key -> [(description_key, cth, product id)]
    by_desc: dict[str, list[tuple[str, str]]]           # description_key -> [(cth, product id)]


@dataclass
class LineAnswer:
    cth: str = ""
    matched_on: str = ""            # "Part Code" | "Description" | ""
    scope: str = ""                 # "importer" | "company" | ""
    product_id: str | None = None   # None when the match does not name one product (fuzzy, several)
    duties: dict[str, dict] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"cth": self.cth, "matched_on": self.matched_on, "scope": self.scope,
                "product_id": self.product_id, "duties": self.duties}


# (tenant_id, importer_key, group_id or "") -> (version, _Index). The version is the products' count +
# last change, so an edit or a load is seen on the next lookup.
_CACHE: dict[tuple[str, str, str], tuple[tuple, _Index]] = {}


def template_tags(group_id: str) -> tuple[str, str]:
    """The Product.sources tags that let a template use a product: copied from its dump, or given to it."""
    return (f"dump:{group_id}", f"template:{group_id}")


def for_template(sources, group_id: str | None) -> bool:
    """May a line of this template (None = no template: the whole company) use a product with these sources?
    A product tied to templates (copied from a dump, or given to one) is read by those templates only; a
    product added by upload or by hand and tied to none is read by every template of the company."""
    if not group_id:
        return True
    tied = [t for t in (sources or []) if t.startswith(("dump:", "template:"))]
    return not tied or any(t in template_tags(group_id) for t in tied)
_LOCK = threading.Lock()


def _version(db: Session, tenant_id: str, importer_key: str) -> tuple:
    n, last = (db.query(func.count(Product.id), func.max(Product.updated_at))
               .filter(Product.tenant_id == tenant_id, Product.importer_key == importer_key,
                       Product.status == "active").one())
    return (n or 0, str(last or ""))


def build_index(rows) -> _Index:
    """The dump lookup's own index (material_master.load_master), from Product rows:
    (part_code, description, cth, id) in the order they were loaded."""
    part_rows: dict[str, list] = {}
    desc_codes: dict[str, set] = {}
    by_part: dict[str, list] = {}
    by_desc: dict[str, list] = {}
    for part_code, description, cth, pid in rows:
        if not cth:
            continue
        pkey, dkey = mm._norm(part_code), mm._norm(description)
        if pkey:
            part_rows.setdefault(pkey, []).append((description or "", cth))
            by_part.setdefault(pkey, []).append((dkey, cth, pid))
        if dkey:
            desc_codes.setdefault(dkey, set()).add(cth)
            by_desc.setdefault(dkey, []).append((cth, pid))
    materials: dict[str, str] = {}
    multi: dict[str, str] = {}
    for key, rows_of_part in part_rows.items():
        if len({c for _, c in rows_of_part}) == 1:
            materials[key] = rows_of_part[0][1]
            continue
        seen, kept = set(), []
        for text, code in rows_of_part:
            mark = (mm._norm(text), code)
            if mark not in seen:
                seen.add(mark)
                kept.append([text, code])
        multi[mm.PART_ROWS_PREFIX + key] = json.dumps(kept[:mm.MAX_PART_ROWS], ensure_ascii=False)
    master: dict[str, str] = dict(materials)
    master.update(multi)
    for key, codes in desc_codes.items():
        if len(codes) == 1:
            master.setdefault(key, next(iter(codes)))
    return _Index(master=master, accel=accel_for(master), by_part=by_part, by_desc=by_desc)


def _rows(db: Session, tenant_id: str, importer_key: str, group_id: str | None, *extra) -> list:
    """The active products a template may use: (part_code, description, cth, id, sources, dump_rows, *extra).
    This template's dump row order first (what its dump lookup sees), then everything else as loaded."""
    rows = (db.query(Product.part_code, Product.description, Product.cth, Product.id, Product.sources,
                     Product.dump_rows, *extra)
            .filter(Product.tenant_id == tenant_id, Product.importer_key == importer_key, Product.status == "active")
            .order_by(Product.created_at, Product.id).all())
    rows = [r for r in rows if for_template(r[4], group_id)]
    if group_id:
        at = {r[3]: (r[5] or {}).get(group_id) for r in rows}
        rows.sort(key=lambda r: (at[r[3]] is None, at[r[3]] or 0))   # stable: the rest keep their order
    return rows


def _index(db: Session, tenant_id: str, importer_key: str, group_id: str | None = None) -> _Index:
    version = _version(db, tenant_id, importer_key)
    key = (tenant_id, importer_key, group_id or "")
    with _LOCK:
        hit = _CACHE.get(key)
    if hit and hit[0] == version:
        return hit[1]
    rows = _rows(db, tenant_id, importer_key, group_id)
    idx = build_index([(r[0], r[1], r[2], r[3]) for r in rows])
    with _LOCK:
        _CACHE[key] = (version, idx)
    return idx


def _product_of(idx: _Index, part: str, description: str, cth: str, matched_on: str) -> str | None:
    """The one product the answer came from, or None when it is not one product."""
    pkey, dkey = mm._norm(part), mm._norm(description)
    if matched_on == mm.CTH_SOURCE_PART_CODE and pkey in idx.by_part:
        rows = [r for r in idx.by_part[pkey] if r[1] == cth]
        exact = [r for r in rows if r[0] == dkey]
        pick = exact or rows
        return pick[0][2] if len({r[2] for r in pick}) == 1 else None
    if dkey in idx.by_desc:
        ids = {pid for c, pid in idx.by_desc[dkey] if c == cth}
        return next(iter(ids)) if len(ids) == 1 else None
    return None


def _match_in(idx: _Index, part: str, description: str, scope: str = "company") -> LineAnswer:
    """One line against one ready index (no cache check) - _match without the database."""
    if not idx.master:
        return LineAnswer()
    material = mm.material_from(part, description)
    cth, source = mm.lookup_cth_with_source(material, idx.master, description, idx.accel)
    if not cth:
        return LineAnswer()
    return LineAnswer(cth=cth, matched_on=source, scope=scope,
                      product_id=_product_of(idx, material, description, cth, source))


def _match(db: Session, tenant_id: str, importer_key: str, part: str, description: str,
           group_id: str | None = None) -> LineAnswer:
    material = mm.material_from(part, description)
    for scope, ikey in (("importer", importer_key), ("company", "")):
        if scope == "importer" and not importer_key:
            continue
        idx = _index(db, tenant_id, ikey, group_id)
        if not idx.master:
            continue
        cth, source = mm.lookup_cth_with_source(material, idx.master, description, idx.accel)
        if cth:
            return LineAnswer(cth=cth, matched_on=source, scope=scope,
                              product_id=_product_of(idx, material, description, cth, source))
    return LineAnswer()


def _applies(t: ProductDutyTreatment, importer_key: str, group_id: str | None, origin: str, on: date) -> bool:
    if t.status != "active":
        return False
    if t.valid_from and t.valid_from > on:
        return False
    if t.valid_until and t.valid_until < on:
        return False
    if t.importer_key and t.importer_key != importer_key:
        return False
    if t.group_id and t.group_id != (group_id or None):
        return False
    if t.origin_country and t.origin_country != origin:
        return False
    return True


def _rank(t: ProductDutyTreatment) -> tuple:
    return (bool(t.importer_key), bool(t.group_id), bool(t.origin_country), bool(t.verified),
            t.valid_from or date.min)


def duties_for(db: Session, product_id: str, importer_key: str = "", group_id: str | None = None,
               origin: str = "", on: date | None = None) -> dict[str, dict]:
    """duty type -> the value in force for these conditions (narrowest wins)."""
    on = on or date.today()
    rows = db.query(ProductDutyTreatment).filter(ProductDutyTreatment.product_id == product_id).all()
    best: dict[str, ProductDutyTreatment] = {}
    for t in rows:
        if not _applies(t, importer_key, group_id, origin, on):
            continue
        cur = best.get(t.duty_type)
        if cur is None or _rank(t) > _rank(cur):
            best[t.duty_type] = t
    index = pm.notification_index(db)
    return {code: {"notification": t.notification, "serial": t.serial, "flag": t.flag, "type": t.treatment_type,
                   "verified": t.verified, "treatment_id": t.id,
                   "applies_to": {"importer": t.importer_key, "group_id": t.group_id, "origin": t.origin_country},
                   "notification_check": pm.notification_check(index, t.notification, code, on)}
            for code, t in best.items()}


def lookup_line(db: Session, tenant_id: str, part: str = "", description: str = "", importer: str = "",
                origin: str = "", group_id: str | None = None, on: date | None = None) -> LineAnswer:
    """The Product Master's answer for one job line."""
    ikey = pm.importer_key(importer)
    ans = _match(db, tenant_id, ikey, part, description, group_id)
    if ans.product_id:
        ans.duties = duties_for(db, ans.product_id, ikey, group_id, " ".join(origin.split()).upper(), on)
    return ans


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


# ---------------------------------------------------------------- the same-answer check

OUTCOMES = ("same", "different", "new_only", "old_only", "none")
CHECK_SAMPLES = 50
BACKGROUND = True   # False in tests


def run_check(db: Session, check_id: str) -> None:
    """Every row of the Shipment Type's dump: today's dump lookup vs the Product Master engine as a
    line of that Shipment Type would ask it (its own products, no importer). Writes counts + examples;
    never raises."""
    import logging

    from app.core import product_import as pi
    from app.models.product_master import ProductLookupCheck

    chk = db.get(ProductLookupCheck, check_id)
    if chk is None:
        return
    try:
        path = pi.dump_path(chk.group_id)
        if path is None:
            raise pi.ImportError_("This Shipment Type has no CTH dump.")
        headers, _ = pi.read_head(path, 0)
        mapping = pi.check_mapping(headers, pi.suggest_mapping(headers, like_dump=True))
        old_master = mm.load_master(chk.group_id)          # what a job of this Shipment Type uses
        old_accel = accel_for(old_master) if old_master else None
        counts = {k: 0 for k in ("rows",) + OUTCOMES}
        samples: dict[str, list] = {k: [] for k in OUTCOMES if k != "same"}
        seen = set()
        # The Product Master index is built (or taken from the cache) ONCE for the whole run: checking
        # it is still current costs a count over every product, far too slow to repeat per row.
        new_idx = _index(db, chk.tenant_id, "", chk.group_id)
        for n, r in pi.mapped_rows(path, mapping):
            part, desc = r.get("part_code", ""), r.get("description", "")
            key = (mm._norm(part), mm._norm(desc))
            if key in seen or not (key[0] or key[1]):
                continue
            seen.add(key)
            counts["rows"] += 1
            material = mm.material_from(part, desc)
            old_cth, old_on = mm.lookup_cth_with_source(material, old_master, desc, old_accel) if old_master else ("", "")
            new = _match_in(new_idx, part, desc)
            if old_cth and new.cth:
                kind = "same" if old_cth == new.cth else "different"
            else:
                kind = "old_only" if old_cth else ("new_only" if new.cth else "none")
            counts[kind] += 1
            if kind in samples and len(samples[kind]) < CHECK_SAMPLES:
                samples[kind].append({"row": n, "part_code": part, "description": desc[:120], "old": old_cth,
                                      "old_on": old_on, "new": new.cth, "new_on": new.matched_on})
        chk.counts, chk.samples, chk.status, chk.error = counts, samples, "done", ""
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        chk = db.get(ProductLookupCheck, check_id)
        if chk is not None:
            chk.status = "failed"
            chk.error = str(exc) if isinstance(exc, pi.ImportError_) else "Something went wrong during the check."
            db.commit()
        if not isinstance(exc, pi.ImportError_):
            logging.getLogger(__name__).exception("lookup check %s failed", check_id)


def start_check(db: Session, check_id: str) -> None:
    if not BACKGROUND:
        run_check(db, check_id)
        return
    from app.db.session import SessionLocal

    def _run():
        s = SessionLocal()
        try:
            run_check(s, check_id)
        finally:
            s.close()

    threading.Thread(target=_run, daemon=True, name=f"product-lookup-check-{check_id[:8]}").start()
