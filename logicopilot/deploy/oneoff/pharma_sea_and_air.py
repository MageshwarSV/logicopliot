"""4S "Sea/Air Export Pharma": an air job goes to the ERP as air (dry run unless --apply; --undo puts back).

The template serves sea and air, but since 28 Dec 2026 its Excel has the Sea Export settings only:
TransportMode always "S" and the sea ports' list. Per column a "by_mode" is added (excel_entry._for_mode),
so a job whose Transport Mode Code is A takes these instead, and a sea job stays as it is:
  TransportMode                    A
  CustomHouseCode, Loading_Port    the ai_map of the Air Export template (INHYD4, INBOM4, ...)

Its air ERP script: "A job already exists for the Importer" -> "A job already exists for the" (an export says
"... for the Exporter"), so an invoice already in the ERP stops there instead of failing.

    PYTHONPATH=. venv/bin/python ../deploy/oneoff/pharma_sea_and_air.py --air "4S - Air Export" [--apply | --undo]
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


def columns(config, header):
    return [c for s in (config or {}).get("sheets") or [] for c in s.get("columns") or [] if c.get("header") == header]


def new_config(config: dict, air: dict) -> dict:
    cfg = copy.deepcopy(config)
    for col in columns(cfg, "TransportMode"):
        col["by_mode"] = {"A": {"value": "A"}}
    for head in ("CustomHouseCode", "Loading_Port"):
        theirs = [c for c in columns(air, head) if isinstance(c.get("ai_map"), dict)]
        for col, src in zip(columns(cfg, head), theirs):
            # Air codes end in 4 (an ICD in 6): "Mumbai (INBOM1)" on an air job must become INBOM4.
            col["by_mode"] = {"A": {"ai_map": {**copy.deepcopy(src["ai_map"]), "pattern": "IN[A-Z]{3}[46]"}}}
    return cfg


def new_steps(steps):
    if isinstance(steps, dict):
        return {k: new_steps(v) for k, v in steps.items()}
    if isinstance(steps, list):
        return [new_steps(v) for v in steps]
    return NEW if steps == OLD else steps


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", default="Sea/Air Export Pharma")
    ap.add_argument("--air", required=True, help="the Air Export template whose airport list is used")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    group = db.query(TemplateGroup).filter(TemplateGroup.name == a.template).one()
    air = db.query(TemplateGroup).filter(TemplateGroup.name == a.air, TemplateGroup.tenant_id == group.tenant_id).one()
    scripts = [s for s in db.query(ErpScript).filter(ErpScript.tenant_id == group.tenant_id).all()
               if group.id in (s.template_ids or [])]
    keep = Path(get_settings().uploads_dir) / "oneoff" / f"pharma_sea_and_air.{group.id}.json"
    if a.undo:
        old = json.loads(keep.read_text())
        cfg = copy.deepcopy(group.excel_config)     # only what this script added, later edits stay
        for head in ("TransportMode", "CustomHouseCode", "Loading_Port"):
            for col in columns(cfg, head):
                col.pop("by_mode", None)
        group.excel_config = cfg
        flag_modified(group, "excel_config")
        for s in scripts:
            if s.id in old["steps"]:
                s.steps = old["steps"][s.id]
                flag_modified(s, "steps")
        db.commit()
        print("put back")
        return
    cfg = new_config(group.excel_config, air.excel_config)
    for head in ("TransportMode", "CustomHouseCode", "Loading_Port"):
        for col in columns(cfg, head):
            m = (col.get("by_mode") or {}).get("A")
            if not m:
                raise SystemExit(f"{head}: nothing to take from {air.name} - nothing changed")
            print(head, "air:", m.get("value") or [o["code"] for o in m["ai_map"]["options"]])
    changed = [(s, new_steps(s.steps)) for s in scripts]
    changed = [(s, st) for s, st in changed if st != s.steps]
    for s, _st in changed:
        print(f"ERP script {s.name}: {OLD!r} -> {NEW!r}")
    if cfg == group.excel_config and not changed:
        print("nothing to change")
        return
    if not a.apply:
        print("DRY RUN - nothing written")
        return
    if not keep.exists():
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_text(json.dumps({"steps": {s.id: s.steps for s, _ in changed}}))
    group.excel_config = cfg
    flag_modified(group, "excel_config")
    for s, st in changed:
        s.steps = st
        flag_modified(s, "steps")
    db.commit()
    print(f"written; before kept in {keep}")


if __name__ == "__main__":
    main()
