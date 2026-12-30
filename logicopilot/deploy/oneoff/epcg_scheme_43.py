"""One-off: an export invoice that prints an EPCG licence number is Scheme Code 43 on every line
(4S Sea / Air Export, 30 Dec 2026, RD-0068 - MAA/SE/04473).

Writes one setting on the ITEMS column Exim_Scheme_Code of each template given: `declared`
(app/core/declared_on_invoice.py). A licence NUMBER has to be printed: "EPCG License No:" with nothing
after it, as many invoice forms carry, changes nothing. Readings that name another scheme (03, 21, 41,
60, 99 ...) are kept.

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/epcg_scheme_43.py \
      --group 29beddb9-183a-447f-8301-34cac795303f --group 0f688dfe-cf8a-4c19-95a4-cfa50f5815df
  ... DRY RUN. Add --apply to write, --undo --apply to remove. Safe to run again.
"""
import argparse
import copy

import app.main  # noqa: F401 - loads every model
from sqlalchemy.orm.attributes import flag_modified

from app.core.declared_on_invoice import clean_rule
from app.db.session import SessionLocal
from app.models.template_group import TemplateGroup

# "EPCG LICENCE NO 0431011382", "EPCG SCHEME LICENCE NO. 0431009983", "EPCG / Authorisation No.0431007998",
# "EPCG No: 0431008802": the word, at most 60 characters that are not digits, then a number of exactly ten.
RULE = clean_rule({
    "find": r"(?i)\bE\.?\s?P\.?\s?C\.?\s?G\b[^0-9]{0,60}(?<![0-9A-Za-z/-])([0-9]{10})(?![0-9])",
    "then": "43", "instead_of": ["", "00", "11", "12", "19", "RD"], "what": "EPCG licence number"})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--group", action="append", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    try:
        for gid in a.group:
            g = db.get(TemplateGroup, gid)
            if g is None:
                raise SystemExit(f"no template {gid}")
            cfg = copy.deepcopy(g.excel_config or {})
            cols = [c for s in cfg.get("sheets") or [] for c in s.get("columns") or []
                    if isinstance(c, dict) and c.get("header") == "Exim_Scheme_Code" and c.get("field") == "Scheme Code"]
            if len(cols) != 1:
                raise SystemExit(f"{g.name}: expected one Exim_Scheme_Code column, found {len(cols)}")
            want = None if a.undo else RULE
            if cols[0].get("declared") == want:
                print(f"{g.name}: already set")
                continue
            if want is None:
                cols[0].pop("declared", None)
            else:
                cols[0]["declared"] = want
            print(f"{g.name}: Exim_Scheme_Code declared -> {want}")
            g.excel_config = cfg
            flag_modified(g, "excel_config")
        if a.apply:
            db.commit()
            print("saved")
        else:
            db.rollback()
            print("dry run - nothing saved")
    finally:
        db.close()


if __name__ == "__main__":
    main()
