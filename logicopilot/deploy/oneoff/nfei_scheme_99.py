"""One-off: set up Scheme Code 99 (NFEI) on an export template - the RBI waiver pair and the
Marks & Nos declaration (4S Sea / Air Export, Dec 2026).

An export that earns NO foreign exchange is filed under Exim Scheme Code 99 - NFEI. Three cells
of the ERP's GENERAL sheet belong to that shipment and to no other:

    IsGRWaived          (column K)   YES when the GR / EDF is waived, NO when it is not
    GR_RBIWaiver_No     (column L)   the EDF / RBI waiver reference, e.g. EDF/41138/2026/T
    GR_RBIWaiver_date   (column M)   the date of that waiver, e.g. 19-Sep-2026
    Marks_&_No.         (column AQ)  the NFEI declaration instead of the RODTEP wording

The product line is NOT touched: NFEI Category FTS and Reward Item N already follow the scheme.

What this writes, per template, all of it ordinary template configuration:
  * three product-line fields on the INVOICE - "GR Waived" (YES / NO), "RBI Waiver No" and
    "RBI Waiver Date" - read by the AI and editable by the operator, each shown only when the
    line's Scheme Code is 99 (show_if), exactly as the DEEC fields work for Scheme Code 03;
  * those three placed in the product card's own "Scheme Details" group, straight under Scheme
    Code (Screen Designer layout of the INVOICE document);
  * GENERAL K, L and M mapped to them, each only_if Scheme Code 99. GENERAL is a one-row sheet,
    so it takes the FIRST product line's answer;
  * K pre-set to YES on a 99 line and NO on any other, which the operator can still change;
  * GENERAL AQ's default_by turned into the two-rule chain: the NFEI declaration on scheme 99,
    otherwise the RODTEP / IGST wording it has always written;
  * "Marks and Numbers" shown on a 99 job as well as a 19 one.

Run it per server - never copy these rows between servers, they carry ids that mean nothing
on the other box.

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/nfei_scheme_99.py \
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
from app.models.custom_field import CustomField
from app.models.field_mark import FieldMark
from app.models.screen_layout import ScreenLayout
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup

SCHEME_FIELD = "Scheme Code"
NFEI = ["99"]

# The declaration a no-foreign-exchange export carries in Marks & Nos. A SETTING, not code: it
# lands in the template's own excel_config, so changing the wording is a template edit.
NFEI_MARKS = ("NO FOREIGN EXCHANGE INVOLVED IN THE TRANSACTION AND VALUE DECLARED "
              "FOR CUSTOMS PURPOSE ONLY")

WAIVER_NO = "RBI Waiver No"
WAIVER_DATE = "RBI Waiver Date"

WAIVER_NO_PROMPT = """Return the RBI / EDF waiver reference for this export, or nothing at all.

An export that earns NO foreign exchange (Exim Scheme Code 99 - NFEI) is filed against a waiver \
of the Export Declaration Form, obtained from the exporter's bank or from the RBI. Its reference \
is printed on the waiver letter / waiver copy that travels with the shipment, and sometimes on \
the invoice itself, under a label such as 'RBI Waiver No', 'RBI Waiver No/Dt', 'RBI WAIVER NO.& \
DT', 'EDF Waiver', 'EDF Waiver No', 'EDF No', 'GR Waiver', 'GR Waiver No' or just 'Waiver No'.

It looks like EDF/41138/2026/T - letters, digits and slashes. Return the REFERENCE ONLY, exactly \
as printed, with no date and no words around it.

Return NOTHING AT ALL when the documents do not print one. Never build it out of the AD Code, \
the IE Code, the GST number, the LUT / ARN number, the invoice number, the shipping bill number \
or any other reference on the page - none of those is the waiver."""

WAIVER_DATE_PROMPT = """Return the DATE of the RBI / EDF waiver whose reference the 'RBI Waiver \
No' field carries - the date printed beside it, or the waiver letter's own date.

'RBI Waiver No/Dt   EDF/41138/2026/T dt.19-Sep-2026' -> 19-Sep-2026

Return it as DD-MMM-YYYY, e.g. 19-Sep-2026.

Return NOTHING AT ALL when no waiver reference is printed, or when one is printed without a \
date. Never use the invoice date, the LUT date, the shipping bill date or any other date on \
the page."""

GR_WAIVED = "GR Waived"
GR_WAIVED_PROMPT = """Is the bank's Export Declaration Form (EDF / GR) waived for this export?

Return exactly YES or NO, nothing else.

YES when the documents show the export earns no foreign exchange - 'NFEI', 'NEFI', 'No Foreign \
Exchange Involved', 'GR waived', 'EDF waived', 'GR Waiver', 'EDF Waiver', or an EDF / RBI \
waiver reference such as EDF/41138/2026/T printed anywhere on the page.

NO for an ordinary paid export, and whenever the documents do not say the form is waived."""

# label, display label, instruction, date box?, dropdown options
FIELDS = [
    (GR_WAIVED, "GR Waived", GR_WAIVED_PROMPT, False, ["YES:YES", "NO:NO"]),
    (WAIVER_NO, "RBI Waiver No", WAIVER_NO_PROMPT, False, None),
    (WAIVER_DATE, "RBI Waiver Date", WAIVER_DATE_PROMPT, True, None),
]

# The product-card group the three boxes join, and the field they sit under.
CARD_GROUP = "Scheme Details"
CARD_AFTER = SCHEME_FIELD

# column letter, heading, the field it reads, what pre-fills that field (K only), and what the
# box borrows when no document prints a waiver - 4S file the invoice's own number and date
# there, and `fill_from` puts them in the BOX, so the screen shows what the sheet will send.
COLUMNS = [
    ("K", "IsGRWaived", GR_WAIVED,
     {"field": SCHEME_FIELD, "in": list(NFEI), "then": "YES", "else": "NO"}, None),
    ("L", "GR_RBIWaiver_No", WAIVER_NO, None, ["invoice number"]),
    ("M", "GR_RBIWaiver_date", WAIVER_DATE, None, ["invoice date"]),
]

# The Scheme Code reader already ends a bullet with "no foreign exchange (NFEI) -> 99"; this
# spells out every way an invoice actually says it, the "NEFI" misspelling included (it is in
# 4S's own file names). Matched on the line it replaces, so a template worded differently is
# left alone rather than silently rewritten.
SCHEME_PROMPT_OLD = "- Free shipping bill / no benefit claimed -> 00; no foreign exchange (NFEI) -> 99"
SCHEME_PROMPT_NEW = """- Free shipping bill / no benefit claimed -> 00
- NO FOREIGN EXCHANGE INVOLVED -> 99 (NFEI), but ONLY when the document actually prints it, in \
one of these ways: 'NFEI', 'N.F.E.I.', 'NEFI' (a common misspelling of NFEI), '99 (NFEI)', \
'99-NFEI', 'No Foreign Exchange Involved', 'NO FOREIGN EXCHANGE INVOLVED IN THE TRANSACTION AND \
VALUE DECLARED FOR CUSTOMS PURPOSE ONLY', or an EDF / GR / RBI waiver reference such as \
EDF/41138/2026/T. Never choose 99 because the goods merely look free of charge, a sample, a \
replacement or of no commercial value, and never over a drawback / RoDTEP / licence claim the \
document does make - those stay on their own scheme above."""

# An earlier run of this script wrote a version of the bullet that let NFEI override a
# drawback / RoDTEP claim the document does make. Listed here so a template already carrying
# it is upgraded rather than left on the riskier wording.
SCHEME_PROMPT_SUPERSEDED = [
    """- Free shipping bill / no benefit claimed -> 00
- NO FOREIGN EXCHANGE INVOLVED -> 99 (NFEI). The documents say so in one of these ways: \
'NFEI', 'N.F.E.I.', 'NEFI' (a common misspelling of NFEI), '99 (NFEI)', '99-NFEI', 'No Foreign \
Exchange Involved', 'NO FOREIGN EXCHANGE INVOLVED IN THE TRANSACTION AND VALUE DECLARED FOR \
CUSTOMS PURPOSE ONLY', or an EDF / GR / RBI waiver reference such as EDF/41138/2026/T. When one \
of those is printed the scheme is 99 whatever else the declaration claims - no payment comes \
back, so no benefit is being claimed.""",
]

MARKS_FIELD = "Marks and Numbers"
MARKS_HEADER = "Marks_&_No."
PLACE_AFTER = "AD Code"      # the shipping bill puts the waiver straight under the AD Code


def _say(changes: list[str], text: str) -> None:
    changes.append(text)
    print("   " + text)


def _general(group: TemplateGroup) -> dict | None:
    for plan in (group.excel_config or {}).get("sheets") or []:
        if (plan.get("sheet") or "").strip().upper() == "GENERAL":
            return plan
    return None


def _marks_chain(existing) -> list[dict]:
    """The NFEI rule in front of whatever Marks & Nos decided by before (the LUT / IGST rule)."""
    nfei = {"field": SCHEME_FIELD, "in": list(NFEI), "then": NFEI_MARKS, "else": ""}
    rest = [c for c in (existing if isinstance(existing, list) else [existing])
            if isinstance(c, dict) and str(c.get("field") or "").strip()
            and str(c.get("field")).strip() != SCHEME_FIELD]
    return [nfei] + rest if rest else [nfei]


def _drop_old_job_level_fields(db, group: TemplateGroup, changes: list[str]) -> list[str]:
    """The first cut of this made RBI Waiver No / Date JOB-LEVEL custom fields in a section.
    They belong on the product line instead, beside Scheme Code. Removes those, and returns
    their layout refs so the section they were put in is tidied too."""
    refs = []
    for cf in db.query(CustomField).filter(CustomField.group_id == group.id,
                                           CustomField.label_name.in_([WAIVER_NO, WAIVER_DATE, GR_WAIVED])).all():
        refs.append(f"c:{cf.id}")
        _say(changes, f"remove the job-level field {cf.label_name!r} (it belongs on the line)")
        db.delete(cf)
    return refs


def _mark(db, doc: TemplateDocument, model_mark: FieldMark, label: str, display: str,
          prompt: str, is_date: bool, options, changes: list[str], undo: bool) -> FieldMark | None:
    """One product-line box on the INVOICE, built like the DEEC boxes: the same page and the
    same band of the product table as Scheme Code (the box is where the AI looks, and these
    read from the line the scheme is on), per line, shown only on a 99 line."""
    m = (db.query(FieldMark).filter(FieldMark.document_id == doc.id,
                                    FieldMark.label_name == label).one_or_none())
    if undo:
        if m is not None:
            _say(changes, f"remove the line field {label!r}")
            db.delete(m)
        return None
    want = {"field": SCHEME_FIELD, "in": list(NFEI)}
    if m is None:
        m = FieldMark(
            tenant_id=model_mark.tenant_id, document_id=doc.id, label_name=label,
            page_number=model_mark.page_number, x=model_mark.x, y=model_mark.y,
            width=model_mark.width, height=model_mark.height, color=model_mark.color,
            display_label=display, extraction_prompt=prompt,
            is_multi_value=True, standalone_multi_value=False,
            ask_operator=True, ask_operator_required=False,
            show_if=want, date_picker=is_date,
            fixed_options=list(options) if options else None,
            standalone_group_heading=CARD_GROUP,
        )
        db.add(m)
        db.flush()
        _say(changes, f"add the line field {label!r} (shown only when {SCHEME_FIELD} is 99)")
    else:
        if m.show_if != want:
            m.show_if = want
            _say(changes, f"{label}: shown only when {SCHEME_FIELD} is 99")
        if (m.extraction_prompt or "") != prompt:
            m.extraction_prompt = prompt
            _say(changes, f"{label}: instruction updated")
    return m


def _place_on_card(db, doc: TemplateDocument, refs: list[str], changes: list[str],
                   undo: bool) -> None:
    """Put the three boxes in the product card's "Scheme Details" group, straight under Scheme
    Code - or take them out again."""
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
        at = next((i for i, f in enumerate(fields)
                   if f.startswith("m:") and by_id.get(f[2:]) == CARD_AFTER), -1)
        new_refs = [r for r in refs if r not in fields]
        g["fields"] = fields[:at + 1] + new_refs + fields[at + 1:]
        touched = True
        _say(changes, f"show the boxes in the product card's '{g['title']}' group, under {CARD_AFTER}")
    if touched:
        layout.layout = lay
        flag_modified(layout, "layout")


def _tidy_sections(db, doc: TemplateDocument, refs: list[str], changes: list[str]) -> None:
    """Take the old job-level refs out of whatever section they were put in."""
    if not refs:
        return
    layout = (db.query(ScreenLayout)
              .filter(ScreenLayout.template_document_id == doc.id).one_or_none())
    if layout is None:
        return
    lay = layout.layout or {}
    touched = False
    for section in lay.get("sections") or []:
        keep = [f for f in (section.get("fields") or []) if f not in refs]
        if len(keep) != len(section.get("fields") or []):
            section["fields"] = keep
            touched = True
            _say(changes, f"take the old boxes off '{section.get('title')}'")
    if touched:
        layout.layout = lay
        flag_modified(layout, "layout")


def do_group(db, group: TemplateGroup, undo: bool) -> list[str]:
    changes: list[str] = []
    print(f"\n== {group.name}  ({group.mode})")
    plan = _general(group)
    if plan is None:
        print("   no GENERAL sheet in this template's ERP mapping - skipped")
        return changes

    invoice = next((d for d in db.query(TemplateDocument)
                    .filter(TemplateDocument.group_id == group.id).all()
                    if (d.name or "").strip().upper() == "INVOICE"), None)

    if invoice is None:
        print("   no INVOICE document in this template - skipped")
        return changes

    # The first cut put two of these in a section as job-level fields. Clear that away first,
    # whichever direction we are going, so a template never carries both shapes.
    old_refs = _drop_old_job_level_fields(db, group, changes)
    _tidy_sections(db, invoice, old_refs, changes)

    model = (db.query(FieldMark).filter(FieldMark.document_id == invoice.id,
                                        FieldMark.label_name == SCHEME_FIELD).one_or_none())
    if model is None:
        print(f"   no {SCHEME_FIELD} box on the INVOICE - nothing to hang the 99 fields on")
        return changes

    refs = []
    for label, display, prompt, is_date, options in FIELDS:
        m = _mark(db, invoice, model, label, display, prompt, is_date, options, changes, undo)
        if m is not None:
            refs.append(f"m:{m.id}")
    if undo:
        refs = [f"m:{m.id}" for m in db.query(FieldMark).filter(
            FieldMark.document_id == invoice.id,
            FieldMark.label_name.in_([GR_WAIVED, WAIVER_NO, WAIVER_DATE])).all()]
    _place_on_card(db, invoice, refs, changes, undo)

    cols = plan.setdefault("columns", [])
    for letter, header, field_label, pre_fill, fill_from in COLUMNS:
        col = next((c for c in cols if (c.get("column") or "").upper() == letter
                    or (c.get("header") or "").strip() == header), None)
        if undo:
            if col is not None and col.get("field") == field_label:
                cols.remove(col)
                _say(changes, f"unmap GENERAL {letter} ({header})")
            continue
        want = {"column": letter, "header": header, "field": field_label,
                "only_if": {"field": SCHEME_FIELD, "in": list(NFEI)}}
        if pre_fill:
            want["default_by"] = dict(pre_fill)
        if fill_from:
            want["fill_from"] = list(fill_from)
        if col is None:
            cols.append(want)
            _say(changes, f"GENERAL {letter} {header} <- {field_label}, only when {SCHEME_FIELD} is 99"
                          + (f" (pre-set {pre_fill['then']} / {pre_fill['else']})" if pre_fill else "")
                          + (f", else takes {', '.join(fill_from)}" if fill_from else ""))
        elif {k: col.get(k) for k in want} != want:
            col.update(want)
            _say(changes, f"GENERAL {letter} {header} re-pointed at {field_label}")

    marks_col = next((c for c in cols if (c.get("header") or "").strip() == MARKS_HEADER), None)
    if marks_col is not None:
        before = marks_col.get("default_by")
        if undo:
            # Back to whatever decided it before - the LUT / IGST rule on its own, in the plain
            # single-rule shape it was written in.
            after = [c for c in (before if isinstance(before, list) else [before])
                     if isinstance(c, dict) and str(c.get("field") or "").strip() != SCHEME_FIELD]
            after = after[0] if len(after) == 1 else (after or None)
        else:
            after = _marks_chain(before)
        if after != before:
            marks_col["default_by"] = after
            _say(changes, f"{MARKS_HEADER}: {'drop' if undo else 'add'} the Scheme Code 99 declaration")
    else:
        print(f"   no {MARKS_HEADER} column mapped - the declaration has nowhere to go")

    for mark in (db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
                 .filter(TemplateDocument.group_id == group.id,
                         FieldMark.label_name == SCHEME_FIELD).all()):
        prompt = mark.extraction_prompt or ""
        if undo:
            froms, to = [SCHEME_PROMPT_NEW, *SCHEME_PROMPT_SUPERSEDED], SCHEME_PROMPT_OLD
        else:
            froms, to = [SCHEME_PROMPT_OLD, *SCHEME_PROMPT_SUPERSEDED], SCHEME_PROMPT_NEW
        for frm in froms:
            if frm in prompt and frm != to:
                mark.extraction_prompt = prompt.replace(frm, to)
                _say(changes, f"{SCHEME_FIELD} on {mark.document_id[:8]}: "
                              f"{'shorten' if undo else 'spell out'} how NFEI is recognised")
                break

    marks_cf = (db.query(CustomField).filter(CustomField.group_id == group.id,
                                             CustomField.label_name == MARKS_FIELD).one_or_none())
    if marks_cf is not None and isinstance(marks_cf.show_if, dict):
        seen = [str(v) for v in (marks_cf.show_if.get("in") or [])]
        want_in = [v for v in seen if v != "99"] if undo else (seen + ["99"] if "99" not in seen else seen)
        if want_in != seen and want_in:
            marks_cf.show_if = {**marks_cf.show_if, "in": want_in}
            flag_modified(marks_cf, "show_if")
            _say(changes, f"{MARKS_FIELD}: shown when {SCHEME_FIELD} is {', '.join(want_in)}")

    if changes:
        group.excel_config = group.excel_config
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
