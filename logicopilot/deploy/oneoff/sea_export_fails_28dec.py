"""4S Sea Export settings that made jobs fail on 28 Dec 2026 (dry run unless --apply; --undo puts back).

Run per server, from logicopilot/backend:
    PYTHONPATH=. venv/bin/python ../deploy/oneoff/sea_export_fails_28dec.py --template "4S - Sea Export" [--apply | --undo]

Template's ERP Excel, sheet GENERAL / ITEMS:
  TransportMode        always "S" (the reading was "A" when the papers say AIR; people changed all of them to S)
  IsGRWaived           YES -> Y, NO -> N          (the ERP: "Expected values are Y for Yes and N for No")
  NFEI_Category_Code   FTS -> 01                  (the ERP: "from 01 to 08"; ICES message format: 01 = Free Trade Sample)
Its ERP script:
  "A job already exists for the Importer" -> "A job already exists for the"   (an export says "... for the Exporter")

The values before are kept in uploads/oneoff/sea_export_fails_28dec.<template id>.json for --undo.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from sqlalchemy.orm.attributes import flag_modified

import app.db.base  # noqa: F401 - every model, so the relationships resolve
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.erp_script import ErpScript
from app.models.template_group import TemplateGroup

OLD, NEW = "A job already exists for the Importer", "A job already exists for the"


def new_config(config: dict) -> tuple[dict, list[str]]:
    cfg, notes = copy.deepcopy(config or {}), []
    for sheet in cfg.get("sheets") or []:
        for col in sheet.get("columns") or []:
            before = json.dumps(col, sort_keys=True)
            head = col.get("header")
            if head == "TransportMode":
                col.pop("field", None)
                col["value"] = "S"
            elif head == "IsGRWaived":
                col["value_map"] = {"YES": "Y", "NO": "N"}
            elif head == "NFEI_Category_Code":
                col["value_map"] = {"FTS": "01"}
            if json.dumps(col, sort_keys=True) != before:
                notes.append(f"Excel {head}: {before} -> {json.dumps(col, sort_keys=True)}")
    return cfg, notes


def new_steps(steps):
    """Every text of the steps that is exactly OLD (the test, and the message the stop reads)."""
    if isinstance(steps, dict):
        return {k: new_steps(v) for k, v in steps.items()}
    if isinstance(steps, list):
        return [new_steps(v) for v in steps]
    return NEW if steps == OLD else steps


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    group = db.query(TemplateGroup).filter(TemplateGroup.name == a.template).one()
    if "export" not in (group.mode or "").lower() or "sea" not in (group.mode or "").lower():
        raise SystemExit(f"{group.name} is {group.mode}, not Sea Export - nothing changed")
    scripts = [s for s in db.query(ErpScript).filter(ErpScript.tenant_id == group.tenant_id).all()
               if group.id in (s.template_ids or [])]
    keep = Path(get_settings().uploads_dir) / "oneoff" / f"sea_export_fails_28dec.{group.id}.json"
    if a.undo:
        old = json.loads(keep.read_text())
        group.excel_config = old["excel_config"]
        for s in scripts:
            if s.id in old["steps"]:
                s.steps = old["steps"][s.id]
                flag_modified(s, "steps")
        flag_modified(group, "excel_config")
        db.commit()
        print("put back")
        return
    cfg, notes = new_config(group.excel_config)
    changed = [(s, new_steps(s.steps)) for s in scripts]
    changed = [(s, st) for s, st in changed if st != s.steps]
    for n in notes:
        print(n)
    for s, _st in changed:
        print(f"ERP script {s.name}: {OLD!r} -> {NEW!r}")
    if not notes and not changed:
        print("nothing to change")
        return
    if not a.apply:
        print("DRY RUN - nothing written")
        return
    if not keep.exists():           # the first run's "before" is the one to go back to
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_text(json.dumps({"excel_config": group.excel_config, "steps": {s.id: s.steps for s, _ in changed}}))
    group.excel_config = cfg
    flag_modified(group, "excel_config")
    for s, st in changed:
        s.steps = st
        flag_modified(s, "steps")
    db.commit()
    print(f"written; before kept in {keep}")


if __name__ == "__main__":
    main()
