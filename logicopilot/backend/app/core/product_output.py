"""Product Master phase 6: where the Product Master's answers go, per Shipment Type (template).

A slot is the CTH or one part of one duty type (BCD notification, IGST levy serial ...). Each slot can be
pointed at one column of the template's ERP Excel (ProductOutputMapping). The column list is the one the
Fixed Value Skills screen offers (fixed_value_skills.excel_columns - read only), and for each column the
page shows how many live Fixed Value Skills fill it today: those are what the Product Master would take
over when the Shipment Type is switched On (phase 8). Nothing writes the Excel from here yet.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core import product_import as pi
from app.core import product_master as pm
from app.models.product_master import ProductOutputMapping

CTH_SLOT = ("CTH", "code")


def _key(v) -> str:
    return " ".join(str(v or "").split()).upper()


def slots(db: Session) -> list[dict]:
    """CTH first, then every part of every active duty type, in the Duty Types list's order."""
    out = [{"duty_type": CTH_SLOT[0], "part": CTH_SLOT[1], "label": "CTH", "duty_name": "CTH", "part_label": "CTH"}]
    for d in pm.ensure_duty_types(db):
        if not d.is_active:
            continue
        for part in pm.valid_parts(d.parts):
            out.append({"duty_type": d.code, "part": part, "label": f"{d.name} - {pi.PART_LABELS[part]}",
                        "duty_name": d.name, "part_label": pi.PART_LABELS[part]})
    return out


def columns(db: Session, group_id: str) -> list[dict]:
    """The template's ERP Excel columns [{sheet, column, field, on_screen, now}] plus how many live
    Fixed Value Skills (this template's or the company's / trade's for any template) fill each."""
    from app.core import fixed_value_skills as fvs
    from app.models.fixed_value_skill import FixedValueSkill
    from app.models.template_group import TemplateGroup

    g = db.get(TemplateGroup, group_id)
    if g is None:
        return []
    cols = fvs.excel_columns(db, group_id)
    live = (db.query(FixedValueSkill.excel_sheet, FixedValueSkill.excel_column, FixedValueSkill.group_id,
                     FixedValueSkill.tenant_id)
            .filter(FixedValueSkill.status == "live", FixedValueSkill.target == "excel").all())
    counts: dict[tuple, int] = {}
    for sheet, column, gid, tid in live:
        if (gid and gid != group_id) or (tid and tid != g.tenant_id):
            continue
        k = (_key(sheet), _key(column))
        counts[k] = counts.get(k, 0) + 1
    return [{**c, "fixed_skills": counts.get((_key(c["sheet"]), _key(c["column"])), 0)} for c in cols]


def suggest(db: Session, cols: list[dict]) -> dict[str, dict]:
    """slot "DUTY.part" -> {sheet, column} by the column headings (IGST_LevyNotn, BCD Sr No, CTH ...)."""
    codes = {d.code: d.name for d in pm.ensure_duty_types(db) if d.is_active}
    valid = {(s["duty_type"], s["part"]) for s in slots(db)}
    out: dict[str, dict] = {}
    for c in cols:
        tokens = pi._tokens(c["column"])
        if any(pi._has(tokens, w) for w in pi._CTH_STRONG) and not pi._duty_of(tokens, codes):
            slot = CTH_SLOT
        else:
            code = pi._duty_of(tokens, codes)
            parts = [p for p, words in pi._PART_WORDS.items() if any(pi._has(tokens, w) for w in words)]
            if code is None or len(parts) != 1:
                continue
            slot = (code, parts[0])
        k = f"{slot[0]}.{slot[1]}"
        if slot in valid and k not in out:
            out[k] = {"sheet": c["sheet"], "column": c["column"]}
    return out


def mapping(db: Session, group_id: str) -> list[ProductOutputMapping]:
    return db.query(ProductOutputMapping).filter(ProductOutputMapping.group_id == group_id).all()


def mapping_dict(rows) -> dict[str, dict]:
    return {f"{r.duty_type}.{r.part}": {"sheet": r.excel_sheet, "column": r.excel_column} for r in rows}


def save(db: Session, tenant_id: str, group_id: str, wanted: dict[str, dict], by_name: str = "") -> dict:
    """Replace the Shipment Type's mapping. Raises ValueError with a message for the person."""
    valid = {f"{s['duty_type']}.{s['part']}" for s in slots(db)}
    cols = {(_key(c["sheet"]), _key(c["column"])): c for c in columns(db, group_id)}
    clean: dict[str, dict] = {}
    used: dict[tuple, str] = {}
    for slot, target in (wanted or {}).items():
        if not target or not (target.get("column") or "").strip():
            continue
        if slot not in valid:
            raise ValueError(f"Unknown slot {slot}.")
        k = (_key(target.get("sheet")), _key(target.get("column")))
        col = cols.get(k)
        if col is None:
            raise ValueError(f"{target.get('column')} is not a column of this Shipment Type's ERP Excel.")
        if k in used:
            raise ValueError(f"{col['column']} is picked twice.")
        used[k] = slot
        clean[slot] = {"sheet": col["sheet"], "column": col["column"]}
    before = mapping_dict(mapping(db, group_id))
    for r in mapping(db, group_id):
        db.delete(r)
    db.flush()
    for slot, t in clean.items():
        duty, part = slot.split(".", 1)
        db.add(ProductOutputMapping(tenant_id=tenant_id, group_id=group_id, duty_type=duty, part=part,
                                    excel_sheet=t["sheet"], excel_column=t["column"]))
    if before != clean:
        pm.record_change(db, tenant_id, "output_mapping", group_id, "edited", before, clean, by_name=by_name)
    db.flush()
    return clean


def outputs(db: Session, group_id: str, answer) -> list[dict]:
    """What a line's answer would put in each mapped column: [{sheet, column, slot, label, value}]."""
    labels = {f"{s['duty_type']}.{s['part']}": s["label"] for s in slots(db)}
    out = []
    for r in sorted(mapping(db, group_id), key=lambda r: list(labels).index(f"{r.duty_type}.{r.part}")
                    if f"{r.duty_type}.{r.part}" in labels else 999):
        if (r.duty_type, r.part) == CTH_SLOT:
            value = answer.cth
        else:
            d = (answer.duties or {}).get(r.duty_type) or {}
            value = d.get(r.part, "") or ""
        out.append({"sheet": r.excel_sheet, "column": r.excel_column, "slot": f"{r.duty_type}.{r.part}",
                    "label": labels.get(f"{r.duty_type}.{r.part}", r.part), "value": value})
    return out
