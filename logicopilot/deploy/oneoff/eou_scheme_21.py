"""One-off: set up Scheme Code 21 (EOU / EPZ / SEZ / EHTP / STP) on an export template - the
EOU's own IE code and branch serial, and the ANNEXURE_C1 sheet they go on (4S, Dec 2026).

A 100% EOU (or an EPZ / SEZ / EHTP / STP unit) exporting under Exim Scheme Code 21 has to
declare the unit itself on the shipping bill's Annexure C1. Two cells, on a sheet the ERP
workbook has always had and Cargora has never written:

    IEC_of_EOU    (ANNEXURE_C1 column A)   the EOU's IE code,   e.g. 3803000254
    BranchSrNo    (ANNEXURE_C1 column B)   its branch serial,   e.g. 2

Both are the EXPORTER's own IE code and branch serial - on MAA/SE/04282/26-27 the checklist's
"EOU IEC 3803000254 / Branch Sno 2" is exactly the job's own `ie code no` and
`ERP Importer Address / Branch Code`. So the two new boxes fall back to those when nobody
types anything, and the operator still gets a box to correct on the rare job where the EOU
is not the exporter on the invoice.

What this writes, per template, all of it ordinary template configuration:
  * two product-line fields on the INVOICE - "EOU IEC No" and "Branch Sno" - read by the AI and
    editable by the operator, each shown only when the line's Scheme Code is 21 (show_if),
    placed in the product card's "Scheme Details" group under Scheme Code, exactly as the
    scheme 99 fields are (see nfei_scheme_99.py);
  * the ANNEXURE_C1 sheet added to the ERP mapping, one row, written ONLY on a 21 job
    (rows_only_if) - every other job leaves that sheet untouched, as today;
  * its A and B mapped to the two fields, each falling back to the exporter's own values.

Run it per server - never copy these rows between servers.

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/eou_scheme_21.py \
      --group 29beddb9-183a-447f-8301-34cac795303f \
      --group 0f688dfe-cf8a-4c19-95a4-cfa50f5815df
  ... DRY RUN: prints every change. Add --apply to write them.

Safe to run again: everything is matched by name / column letter, and a second run reports
"already set" and writes nothing. --undo removes exactly what it added.
"""
import argparse
import sys

import app.main  # noqa: F401 - loads every model
from sqlalchemy.orm.attributes import flag_modified

from app.db.session import SessionLocal
from app.models.field_mark import FieldMark
from app.models.screen_layout import ScreenLayout
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup

SCHEME_FIELD = "Scheme Code"
EOU = ["21"]

EOU_IEC = "EOU IEC No"
BRANCH_SNO = "Branch Sno"

EOU_IEC_PROMPT = """Return the IE CODE (Importer-Exporter Code) of the EOU / SEZ / EHTP / STP \
unit this shipment is exported from, or nothing at all.

This matters only on an export filed under Exim Scheme Code 21 - a 100% EOU, an EPZ / SEZ / \
EHTP / STP unit. On almost every such shipment the unit IS the exporter on the invoice, so the \
answer is the exporter's own IE code: a 10-digit number, printed as 'IE Code', 'IEC', 'IEC No', \
'IE Code No' or 'EOU IEC'.

Return the 10 DIGITS ONLY, with no spaces, no branch number and no words around them.

Return NOTHING AT ALL when the document prints no IE code. Never use the GSTIN, the PAN, the \
AD Code, the LUT / ARN number or the invoice number - none of those is the IE code."""

BRANCH_SNO_PROMPT = """Return the BRANCH SERIAL NUMBER of the EOU / SEZ / EHTP / STP unit this \
shipment is exported from, or nothing at all.

It is the small whole number that identifies which of the exporter's registered branches under \
its IE code shipped the goods - printed as 'Branch Sno', 'Branch Ser #', 'Branch Serial No', \
'Br Sr No' or 'IEC/Br'. On a checklist it reads like 'Branch Ser #2' or 'EOU IEC 3803000254 \
Branch Sno 2', so the answer there is 2.

Return the NUMBER ONLY - no '#', no 'Branch', no words.

Return NOTHING AT ALL when the document does not print one. Never return the IE code, the \
invoice number or a package count."""

# label, display label, instruction, the existing field it falls back to
FIELDS = [
    (EOU_IEC, "EOU IEC No", EOU_IEC_PROMPT, "ie code no"),
    (BRANCH_SNO, "Branch Sno", BRANCH_SNO_PROMPT, "ERP Importer Address / Branch Code"),
]

CARD_GROUP = "Scheme Details"
CARD_AFTER = SCHEME_FIELD

SHEET = "ANNEXURE_C1"
COLUMNS = [("A", "IEC_of_EOU", EOU_IEC), ("B", "BranchSrNo", BRANCH_SNO)]

# The Scheme Code reader already says "EOU / SEZ / EHTP / STP unit -> 21" and reads 21 correctly
# on real jobs (MAA/SE/04282/26-27). This only adds EPZ and the "100% EOU" wording exporters put
# in their own name - deliberately a small addition to a bullet that already works.
SCHEME_PROMPT_OLD = "- EOU / SEZ / EHTP / STP unit -> 21; with drawback -> 49"
SCHEME_PROMPT_NEW = ("- EOU / EPZ / SEZ / EHTP / STP unit -> 21 (the exporter's own name often "
                     "says so: '100% EOU', 'EOU Unit', 'SEZ Unit'); with drawback -> 49")


def _say(changes: list[str], text: str) -> None:
    changes.append(text)
    print("   " + text)


def _mark(db, doc: TemplateDocument, model_mark: FieldMark, label: str, display: str,
          prompt: str, changes: list[str], undo: bool) -> FieldMark | None:
    """One product-line box on the INVOICE, built like the scheme 99 boxes: the same page and
    band of the product table as Scheme Code, per line, shown only on a 21 line."""
    m = (db.query(FieldMark).filter(FieldMark.document_id == doc.id,
                                    FieldMark.label_name == label).one_or_none())
    if undo:
        if m is not None:
            _say(changes, f"remove the line field {label!r}")
            db.delete(m)
        return None
    want = {"field": SCHEME_FIELD, "in": list(EOU)}
    if m is None:
        m = FieldMark(
            tenant_id=model_mark.tenant_id, document_id=doc.id, label_name=label,
            page_number=model_mark.page_number, x=model_mark.x, y=model_mark.y,
            width=model_mark.width, height=model_mark.height, color=model_mark.color,
            display_label=display, extraction_prompt=prompt,
            is_multi_value=True, standalone_multi_value=False,
            ask_operator=True, ask_operator_required=False,
            show_if=want, standalone_group_heading=CARD_GROUP,
        )
        db.add(m)
        db.flush()
        _say(changes, f"add the line field {label!r} (shown only when {SCHEME_FIELD} is 21)")
    else:
        if m.show_if != want:
            m.show_if = want
            _say(changes, f"{label}: shown only when {SCHEME_FIELD} is 21")
        if (m.extraction_prompt or "") != prompt:
            m.extraction_prompt = prompt
            _say(changes, f"{label}: instruction updated")
    return m


def _place_on_card(db, doc: TemplateDocument, refs: list[str], changes: list[str],
                   undo: bool) -> None:
    layout = (db.query(ScreenLayout)
              .filter(ScreenLayout.template_document_id == doc.id).one_or_none())
    if layout is None:
        print(f"   (no Screen Designer layout on {doc.name} - the boxes need no placing)")
        return
    lay = layout.layout or {}
    by_id = {m.id: m.label_name
             for m in db.query(FieldMark).filter(FieldMark.document_id == doc.id).all()}
    touched = False
    for g in (lay.get("product_card") or {}).get("groups") or []:
        if (g.get("title") or "").strip().lower() != CARD_GROUP.lower():
            continue
        fields = g.get("fields") or []
        if undo:
            keep = [f for f in fields if f not in refs]
            if len(keep) != len(fields):
                g["fields"] = keep
                touched = True
                _say(changes, f"take the boxes out of the product card's '{g['title']}' group")
            continue
        if all(r in fields for r in refs):
            continue
        # After Scheme Code and anything already placed under it (the scheme 99 boxes).
        at = next((i for i, f in enumerate(fields)
                   if f.startswith("m:") and by_id.get(f[2:]) == CARD_AFTER), -1)
        new_refs = [r for r in refs if r not in fields]
        g["fields"] = fields[:at + 1] + new_refs + fields[at + 1:]
        touched = True
        _say(changes, f"show the boxes in the product card's '{g['title']}' group, under {CARD_AFTER}")
    if touched:
        layout.layout = lay
        flag_modified(layout, "layout")


def do_group(db, group: TemplateGroup, undo: bool) -> list[str]:
    changes: list[str] = []
    print(f"\n== {group.name}  ({group.mode})")
    cfg = group.excel_config or {}
    sheets = cfg.get("sheets")
    if not isinstance(sheets, list):
        print("   this template has no multi-sheet ERP mapping - skipped")
        return changes

    invoice = next((d for d in db.query(TemplateDocument)
                    .filter(TemplateDocument.group_id == group.id).all()
                    if (d.name or "").strip().upper() == "INVOICE"), None)
    if invoice is None:
        print("   no INVOICE document in this template - skipped")
        return changes
    model = (db.query(FieldMark).filter(FieldMark.document_id == invoice.id,
                                        FieldMark.label_name == SCHEME_FIELD).one_or_none())
    if model is None:
        print(f"   no {SCHEME_FIELD} box on the INVOICE - nothing to hang the 21 fields on")
        return changes

    refs = []
    for label, display, prompt, _fallback in FIELDS:
        m = _mark(db, invoice, model, label, display, prompt, changes, undo)
        if m is not None:
            refs.append(f"m:{m.id}")
    if undo:
        refs = [f"m:{m.id}" for m in db.query(FieldMark).filter(
            FieldMark.document_id == invoice.id,
            FieldMark.label_name.in_([EOU_IEC, BRANCH_SNO])).all()]
    _place_on_card(db, invoice, refs, changes, undo)

    # ---- the ANNEXURE_C1 sheet ------------------------------------------------------------
    plan = next((p for p in sheets if (p.get("sheet") or "").strip().upper() == SHEET), None)
    if undo:
        if plan is not None and len(plan.get("columns") or []) <= len(COLUMNS):
            sheets.remove(plan)
            _say(changes, f"remove the {SHEET} sheet from the ERP mapping")
    else:
        want_cols = [{"column": c, "header": h, "field": f,
                      "fallback_fields": [fb for lbl, _d, _p, fb in FIELDS if lbl == f]}
                     for c, h, f in COLUMNS]
        want_plan = {"sheet": SHEET, "header_row": 1, "scope": "job",
                     "rows_only_if": {"field": SCHEME_FIELD, "in": list(EOU)},
                     "columns": want_cols}
        if plan is None:
            sheets.append(want_plan)
            _say(changes, f"add the {SHEET} sheet - one row, only on a {SCHEME_FIELD} 21 job")
            for c, h, f in COLUMNS:
                _say(changes, f"{SHEET} {c} {h} <- {f}")
        else:
            for key in ("header_row", "scope", "rows_only_if"):
                if plan.get(key) != want_plan[key]:
                    plan[key] = want_plan[key]
                    _say(changes, f"{SHEET}: {key} set")
            cols = plan.setdefault("columns", [])
            for want in want_cols:
                col = next((c for c in cols if (c.get("column") or "").upper() == want["column"]
                            or (c.get("header") or "").strip() == want["header"]), None)
                if col is None:
                    cols.append(want)
                    _say(changes, f"{SHEET} {want['column']} {want['header']} <- {want['field']}")
                elif {k: col.get(k) for k in want} != want:
                    col.update(want)
                    _say(changes, f"{SHEET} {want['column']} {want['header']} re-pointed")

    for mark in (db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
                 .filter(TemplateDocument.group_id == group.id,
                         FieldMark.label_name == SCHEME_FIELD).all()):
        prompt = mark.extraction_prompt or ""
        frm, to = (SCHEME_PROMPT_NEW, SCHEME_PROMPT_OLD) if undo else (SCHEME_PROMPT_OLD, SCHEME_PROMPT_NEW)
        if frm in prompt:
            mark.extraction_prompt = prompt.replace(frm, to)
            _say(changes, f"{SCHEME_FIELD} on {mark.document_id[:8]}: "
                          f"{'shorten' if undo else 'name EPZ and 100% EOU'} in how 21 is recognised")

    if changes:
        flag_modified(group, "excel_config")
    else:
        print("   already set - nothing to change")
    return changes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--group", action="append", default=[], metavar="ID",
                    help="template group id (repeatable)")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    ap.add_argument("--undo", action="store_true", help="remove what this script adds")
    args = ap.parse_args()
    if not args.group:
        print("Name at least one template with --group <id>.")
        return 2

    db = SessionLocal()
    try:
        total = 0
        for gid in args.group:
            group = db.get(TemplateGroup, gid)
            if group is None:
                print(f"\n== {gid}: no such template - skipped")
                continue
            total += len(do_group(db, group, args.undo))
        if not args.apply:
            db.rollback()
            print(f"\nDRY RUN - {total} change(s) above were NOT written. Add --apply.")
        else:
            db.commit()
            print(f"\nWritten: {total} change(s).")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
