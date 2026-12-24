"""Product Master phase 8: each product line's duty notifications in the ERP Excel.

Senthil, 25 Dec 2026: "what the dump has is what applies; where the dump has no value, what goes today
keeps going". Until now every line carried the template's fixed values (009/2025, 001/2017 / 56 ...) and
the IGST serial number and the basic duty columns went out empty.

A Shipment Type uses this when BOTH are true, so nothing changes anywhere else:
  - its Product Master switch is On (product_master.mode_for), and
  - its duty slots are pointed at Excel columns (ProductOutputMapping - Super Admin > Product Master,
    product_output.py). Taking the mapping away is the off switch.

For one line: the product with the line's own part code AND the line's own CTH (exact, never a similar
part or a description match), and its duty values in force today. Then, column by column:
  1. a duty the operator typed on the line (or the job) is left alone - all its columns;
  2. a column a live Fixed Value Skill fills is left alone;
  3. the Product Master's value, when it has one;
  4. else what goes today.
Products of the same part and CTH that disagree on a duty give no value for it.

The result travels as rows[LINE_COLUMNS_KEY] (one {(sheet, column): value} per line), read by
excel_entry._rows_for_plan - so every place that builds the workbook writes the same values. The job's
own fields are not changed.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.core import product_lookup as pl
from app.core import product_master as pm
from app.core import product_output as po
from app.models.product_master import MODE_ON, Product, ProductDutyTreatment

_PARTS = {"notification": "notification", "serial": "serial", "flag": "flag", "type": "treatment_type"}


def _duties(db: Session, tenant_id: str, group_id: str, wanted: set[tuple[str, str]]) -> dict[tuple, dict]:
    """{(part key, CTH): {duty type: treatment}} for the lines' own part codes and CTHs."""
    keys = sorted({k for k, _ in wanted})
    products: dict[str, tuple] = {}
    for i in range(0, len(keys), 500):
        for pid, key, cth, sources in db.query(Product.id, Product.part_key, Product.cth, Product.sources).filter(
                Product.tenant_id == tenant_id, Product.importer_key == "", Product.status == "active",
                Product.part_key.in_(keys[i:i + 500])):
            if (key, cth) in wanted and pl.for_template(sources, group_id):
                products[pid] = (key, cth)
    ids, today = list(products), date.today()
    best: dict[tuple, ProductDutyTreatment] = {}              # one per product and duty: the narrowest in force
    for i in range(0, len(ids), 500):
        for t in db.query(ProductDutyTreatment).filter(ProductDutyTreatment.product_id.in_(ids[i:i + 500])):
            if not pl._applies(t, "", group_id, "", today):
                continue
            k = (t.product_id, t.duty_type)
            if k not in best or pl._rank(t) > pl._rank(best[k]):
                best[k] = t
    out: dict[tuple, dict] = {}
    clash: set[tuple] = set()
    for (pid, duty), t in best.items():
        line = products[pid]
        had = out.setdefault(line, {}).get(duty)
        if had is not None and any(getattr(had, a) != getattr(t, a) for a in _PARTS.values()):
            clash.add((line, duty))
        out[line][duty] = t
    for line, duty in clash:
        out[line].pop(duty, None)
    return out


def line_columns(db: Session, job, group, *, lines: list[dict], typed: set[tuple]) -> list[dict]:
    """[{(SHEET, COLUMN): value}] - one per line, in line order; [] when there is nothing to write.

    lines: [{"parts": [codes, the line's own first], "cth": "85423200"}]
    typed: {(field label, line index or None for the whole job)} the operator typed himself."""
    from app.core import fixed_value_skills as fvs
    from app.core.erp_rules import effective_config
    from app.core.excel_entry import sheet_plans

    if not lines or group is None or (group.entry_mode or "fields") != "excel":
        return []
    slots = [r for r in po.mapping(db, group.id) if (r.duty_type, r.part) != po.CTH_SLOT and r.part in _PARTS]
    if not slots or pm.mode_for(db, job.tenant_id, group.id) != MODE_ON:
        return []
    fields = {(po._key(p.get("sheet")), po._key(c.get("header") or c.get("field"))): (c.get("field") or "").strip()
              for p in sheet_plans(effective_config(group)) for c in p["columns"]}
    skills = {k[1:] for k in fvs.winners(db, job) if k[0] == "excel"}
    by_duty: dict[str, list[tuple]] = {}
    for r in slots:
        col = (po._key(r.excel_sheet), po._key(r.excel_column))
        if col in fields:
            by_duty.setdefault(r.duty_type, []).append((r.part, col))
    keyed = [([k for k in dict.fromkeys(pm.part_key(p) for p in ln["parts"]) if k], pm.cth_code(ln["cth"]))
             for ln in lines]
    known = _duties(db, job.tenant_id, group.id, {(k, cth) for keys, cth in keyed if cth for k in keys})
    out: list[dict] = []
    for i, (keys, cth) in enumerate(keyed):
        duties = next((known[(k, cth)] for k in keys if known.get((k, cth))), {})
        row: dict = {}
        for duty, cols in by_duty.items():
            t = duties.get(duty)
            if t is None or any((fields[c], i) in typed or (fields[c], None) in typed for _, c in cols if fields[c]):
                continue
            if any(c in skills for _, c in cols):
                continue
            for part, col in cols:
                value = (getattr(t, _PARTS[part]) or "").strip()
                if value:
                    row[col] = value
        out.append(row)
    return out if any(out) else []
