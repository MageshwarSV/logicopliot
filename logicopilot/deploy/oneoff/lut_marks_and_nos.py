"""One-off: write the LUT sentence into Marks & Nos by itself (4S Sea / Air Export, Dec 2026).

An export shipped WITHOUT payment of IGST goes under a Letter of Undertaking, and the shipping
bill's Marks & Nos has to carry that declaration with the LUT's ARN and its date. Marks & Nos
already writes itself for the other two cases - an NFEI shipment (Scheme Code 99) and one filed
WITH payment of IGST - but a LUT shipment got only the RoDTEP sentence, so an operator typed
the rest by hand on every job: 20 of the last 138 corrections to that field were exactly that.

They were not typing anything Cargora did not already know. The invoice's "LUT Ref.No." line is
read into `LUT no` (filled on 200 of 296 jobs), and the whole declaration lands in `NOTE`
(221 of 224). Only the ARN's DATE had nowhere to go, so this adds a field for it.

The wording is 4S's own, counted off what the operators actually typed in the last 120 days:
    14 x   ... (RODTEP). SUPPLY MEANT FOR EXPORT LETTER OF UNDER TAKING WITHOUT PAYMENT
           OF IGST LUT ARN.NO.<ARN> DT.<DATE>.
     1 x   the same without the date
     4 x   two other wordings
     1 x   the bare ARN
"UNDER TAKING" is two words because that is how they write it.

What this writes, per template, all of it ordinary template configuration:
  * a job-level field "LUT Date" on the INVOICE, read by the AI next to the LUT reference and
    editable, placed beside "LUT No" in the IGST Payment Status block;
  * "LUT No" made visible there too - it was hidden in Screen Designer, which is why the number
    read fine and nobody could see it (MAA/SE/04327/26-27, reported 22 Dec);
  * a third rule on GENERAL AQ (Marks_&_No.) `default_by`: on a LUT job the answer is the
    sentence above, with [[LUT no]] and {{ DT.[[LUT Date]]}} filled from the job's own fields
    (app.core.show_if.expand - a piece in {{ }} is dropped whole when its field is empty, so a
    job whose invoice printed no date does not end in "DT..").

Nothing here touches an IGST job, an NFEI job, or a job whose LUT / IGST is blank: those three
answers are the same strings they were before.

Run it per server - never copy these rows between servers.

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/lut_marks_and_nos.py \
      --group 0f688dfe-cf8a-4c19-95a4-cfa50f5815df \
      --group 29beddb9-183a-447f-8301-34cac795303f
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

INVOICE_DOC = "INVOICE"
LUT_NO = "LUT no"
LUT_DATE = "LUT Date"
LUT_IGST = "LUT / IGST"
MARKS = "Marks and Numbers"
BLOCK = "IGST Payment Status"

RODTEP = ("WE INTEND TO CLAIM REWARDS UNDER REMISSION OF DUTIES OR TAXES ON EXPORT "
          "PRODUCTS (RODTEP).")
LUT_SENTENCE = (RODTEP + " SUPPLY MEANT FOR EXPORT LETTER OF UNDER TAKING WITHOUT PAYMENT OF "
                "IGST{{ LUT ARN.NO.[[LUT no]]}}{{ DT.[[LUT Date]]}}.")

LUT_DATE_PROMPT = """Return the DATE of this shipment's LUT (Letter of Undertaking), or \
nothing at all.

It is printed on the same line as the LUT's ARN reference, which the invoice shows as \
"LUT Ref.No.", "LUT ARN", "LUT No" or inside the export declaration - for example \
"LUT Ref.No.: ARN-AD330326004799Y DATED 03.03.2026" (the date is 03.03.2026), or \
"LUT NO : AD330326043021S DT 14.03.2026" (14.03.2026).

Return the date EXACTLY AS PRINTED, nothing else: no "DATED", no "DT.", no ARN, no brackets.

Return NOTHING AT ALL when the LUT line carries no date, and never use the invoice date, the \
shipment date or any other date on the page."""


def _say(changes: list[str], text: str) -> None:
    changes.append(text)
    print(f"   {text}")


def _invoice_doc(db, group: TemplateGroup) -> TemplateDocument | None:
    docs = db.query(TemplateDocument).filter(TemplateDocument.group_id == group.id).all()
    for d in docs:
        if (d.name or "").strip().upper() == INVOICE_DOC:
            return d
    return None


def _lut_date_mark(db, doc: TemplateDocument, changes: list[str], undo: bool) -> FieldMark | None:
    """A job-level box beside LUT No, built from the LUT No mark so it sits on the same page and
    the same part of the invoice - that is where the AI looks."""
    model = (db.query(FieldMark).filter(FieldMark.document_id == doc.id,
                                        FieldMark.label_name == LUT_NO).one_or_none())
    if model is None:
        print(f"   ({doc.name} has no {LUT_NO!r} box - nothing to hang {LUT_DATE!r} on)")
        return None
    m = (db.query(FieldMark).filter(FieldMark.document_id == doc.id,
                                    FieldMark.label_name == LUT_DATE).one_or_none())
    if undo:
        if m is not None:
            _say(changes, f"remove the field {LUT_DATE!r}")
            db.delete(m)
        return None
    if m is None:
        m = FieldMark(
            tenant_id=model.tenant_id, document_id=doc.id, label_name=LUT_DATE,
            page_number=model.page_number, x=model.x, y=model.y,
            width=model.width, height=model.height, color=model.color,
            display_label="LUT Date", extraction_prompt=LUT_DATE_PROMPT,
            is_multi_value=False, standalone_multi_value=False,
            ask_operator=True, ask_operator_required=False,
        )
        db.add(m)
        db.flush()
        _say(changes, f"add the field {LUT_DATE!r} on {doc.name}")
    elif (m.extraction_prompt or "") != LUT_DATE_PROMPT:
        m.extraction_prompt = LUT_DATE_PROMPT
        _say(changes, f"{LUT_DATE}: instruction updated")
    return m


def _show_in_block(db, doc: TemplateDocument, marks: list[FieldMark],
                   changes: list[str], undo: bool) -> None:
    """Put the boxes in the INVOICE's "IGST Payment Status" block, after LUT / IGST, and take
    them off the Screen Designer's hidden list."""
    layout = (db.query(ScreenLayout)
              .filter(ScreenLayout.template_document_id == doc.id).one_or_none())
    if layout is None:
        print(f"   (no Screen Designer layout on {doc.name} - the boxes need no placing)")
        return
    lay = layout.layout or {}
    refs = [f"m:{m.id}" for m in marks if m is not None]
    if not refs:
        return
    anchor = (db.query(FieldMark).filter(FieldMark.document_id == doc.id,
                                         FieldMark.label_name == LUT_IGST).one_or_none())
    touched = False

    hidden = [h for h in (lay.get("hidden") or []) if str(h) not in refs]
    if undo:
        hidden = list(dict.fromkeys(list(hidden) + refs))
    if hidden != (lay.get("hidden") or []):
        lay["hidden"] = hidden
        touched = True
        _say(changes, f"{doc.name}: {'hide' if undo else 'stop hiding'} the LUT boxes")

    for sec in lay.get("sections") or []:
        if (sec.get("title") or "").strip().lower() != BLOCK.lower():
            continue
        fields = list(sec.get("fields") or [])
        if undo:
            keep = [f for f in fields if f not in refs]
            if keep != fields:
                sec["fields"] = keep
                touched = True
                _say(changes, f"{doc.name}: take the LUT boxes out of {BLOCK!r}")
            break
        at = fields.index(f"m:{anchor.id}") + 1 if anchor is not None and f"m:{anchor.id}" in fields else len(fields)
        for ref in refs:
            if ref not in fields:
                fields.insert(at, ref)
                at += 1
                touched = True
        if touched and sec.get("fields") != fields:
            sec["fields"] = fields
            _say(changes, f"{doc.name}: show the LUT boxes in {BLOCK!r}")
        break

    if touched:
        layout.layout = lay
        flag_modified(layout, "layout")


def _marks_rule(db, group: TemplateGroup, changes: list[str], undo: bool) -> None:
    """The third rule on GENERAL AQ: what a LUT job's Marks & Nos says."""
    cfg = group.excel_config or {}
    for sheet in cfg.get("sheets") or []:
        if (sheet.get("sheet") or "").strip().upper() != "GENERAL":
            continue
        for col in sheet.get("columns") or []:
            if str(col.get("field") or "").strip() != MARKS:
                continue
            chain = col.get("default_by")
            chain = list(chain) if isinstance(chain, list) else ([chain] if chain else [])
            lut = {"field": LUT_IGST, "in": ["LUT"], "then": LUT_SENTENCE, "else": RODTEP}
            without = [c for c in chain
                       if not (isinstance(c, dict) and c.get("field") == LUT_IGST
                               and [str(v).upper() for v in (c.get("in") or [])] == ["LUT"])]
            if undo:
                if without != chain:
                    for c in without:
                        if isinstance(c, dict) and c.get("field") == LUT_IGST:
                            c["else"] = RODTEP
                    col["default_by"] = without
                    _say(changes, "Marks & Nos: LUT rule removed")
                    flag_modified(group, "excel_config")
                else:
                    print("   already set - nothing to change")
                return
            if chain and chain[-1] == lut:
                print("   already set - nothing to change")
                return
            # The LUT rule goes LAST: its `else` is the answer when no rule matched at all,
            # which is the plain RoDTEP sentence this column has always ended on.
            for c in without:
                if isinstance(c, dict) and c.get("field") == LUT_IGST:
                    c["else"] = ""
            col["default_by"] = without + [lut]
            _say(changes, "Marks & Nos: a LUT job now writes the letter-of-undertaking sentence")
            flag_modified(group, "excel_config")
            return
    print(f"   (no GENERAL column for {MARKS!r} - nothing to change)")


def do_group(db, group: TemplateGroup, undo: bool) -> list[str]:
    print(f"\n== {group.name}")
    changes: list[str] = []
    doc = _invoice_doc(db, group)
    if doc is None:
        print(f"   (no {INVOICE_DOC!r} document - skipped)")
        return changes
    date_mark = _lut_date_mark(db, doc, changes, undo)
    lut_no = (db.query(FieldMark).filter(FieldMark.document_id == doc.id,
                                         FieldMark.label_name == LUT_NO).one_or_none())
    _show_in_block(db, doc, [m for m in (lut_no, date_mark) if m is not None], changes, undo)
    _marks_rule(db, group, changes, undo)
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
