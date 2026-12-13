"""Product Master phase 7: the shadow comparison against past jobs - what the Product Master would have put in
each ERP Excel column (phase 6's "Where the answers go") set beside what really went to the ERP.

Read only. For each past job of the Shipment Type that went to the ERP:
    sent      the ERP Excel the robot uploaded, kept in the job's ERP files (uploads/jobs/_erp_captured/<job>/
              <reference>.xlsx - the newest .xlsx there, so an edited copy wins as it did on the day). It holds
              every column: what the operator confirmed and what Fixed value skills set.
    final     the sent value - unless a checklist comparison of the job (Skill Studio) shows the team changed
              that field after entry: then the latest checklist's value. Checklist lines are numbered per Excel
              sheet in item order, as the Excel rows are, so line k is the sheet's k-th item row.
    line      the part code / description are read from the same Excel row (the columns whose field is the
              CTH lookup's key / item_material_code and product_description); the importer is the job's client
              as Fixed value skills see it; the date is the job's.
    new       pl.lookup_line for that line, as a job would ask it once switched on.

Each mapped value counts as: same (new = final) | different | pm_blank (the Product Master has no answer) |
pm_only (only the Product Master has a value); both empty is not counted. Separately, "team_changed": the final
value is not what was sent (a change after entry), and "pm_had_it": the Product Master already gave the final one.
"""
from __future__ import annotations

import logging
import threading
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from app.core import product_lookup as pl
from app.core import product_master as pm
from app.core import product_output as po

logger = logging.getLogger(__name__)

OUTCOMES = ("same", "different", "pm_blank", "pm_only")
SAMPLE_KINDS = ("different", "pm_blank", "pm_only", "team_changed")
SAMPLES = 50
DEFAULT_LIMIT = 200
MAX_LIMIT = 1000
BACKGROUND = True   # False in tests
DESC_FIELDS = ("product_description",)
PART_FIELDS = ("item_material_code",)


def _k(v) -> str:
    return " ".join(str(v or "").split()).upper()


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def norm(slot: str, value) -> str:
    """One spelling per slot: CTH -> 8 digits; notification -> 50/2017; else upper text, leading zeros dropped."""
    v = _text(value)
    if not v:
        return ""
    duty, _, part = slot.partition(".")
    if (duty, part) == po.CTH_SLOT:
        return pm.cth_code(v)
    if part == "notification":
        return pm.notification_key(v)
    v = v.upper()
    return (v.lstrip("0") or "0") if v.isdigit() else v


def excel_file(job) -> Path | None:
    """The ERP Excel the robot uploaded for this job (the newest .xlsx in its ERP files), or None."""
    from app.core.config import get_settings

    d = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
    if not d.is_dir():
        return None
    files = [p for p in d.glob("*.xls*") if p.is_file() and not p.name.startswith("~$")]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def sheet_rows(path: Path, plans: list[dict]) -> dict[str, list[dict]]:
    """sheet key -> its item rows, each {heading key: text}, in order (blank rows left out). Read only."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        out: dict[str, list[dict]] = {}
        for plan in plans:
            name = plan.get("sheet") or wb.sheetnames[0]
            if name not in wb.sheetnames:
                continue
            rows = wb[name].iter_rows(values_only=True)
            hr = int(plan.get("header_row") or 1)
            head = []
            for i, r in enumerate(rows, start=1):
                if i == hr:
                    head = [_k(h) for h in r]
                    break
            items = []
            for r in rows:
                if not any(c not in (None, "") for c in r):
                    continue
                items.append({h: _text(r[i]) for i, h in enumerate(head) if h and i < len(r)})
            out[_k(plan.get("sheet") or name)] = items
        return out
    finally:
        wb.close()


def _key_fields(db: Session, group_id: str) -> tuple[str, ...]:
    """The part code fields: the CTH lookup's own key field(s), then item_material_code."""
    from app.models.custom_field import CustomField

    keys = [c.lookup_key_label for c in db.query(CustomField).filter(
        CustomField.group_id == group_id, CustomField.kind == "lookup", CustomField.per_row.is_(True)).all()
        if (c.lookup_key_label or "").strip()]
    return tuple(dict.fromkeys([k.strip() for k in keys] + list(PART_FIELDS)))


def checklist_finals(db: Session, job_id: str) -> dict[tuple, str]:
    """(sheet key, line, field) -> the latest checklist's value, for fields the team changed after entry
    (the job's newest finished checklist comparison). {} when there is none."""
    from app.models.checklist_compare import ChecklistBatchJob

    rows = (db.query(ChecklistBatchJob).filter(ChecklistBatchJob.job_id == job_id,
                                               ChecklistBatchJob.compared_at.isnot(None))
            .order_by(ChecklistBatchJob.compared_at.desc()).all())
    for r in rows:
        diff = r.diff if isinstance(r.diff, dict) else {}
        if diff.get("state") != "done":
            continue
        out = {}
        for it in diff.get("items") or []:
            if it.get("line") and it.get("nature") in ("changed", "added", "missing"):
                out[(_k(it.get("sheet")), int(it["line"]), it.get("field") or "")] = it.get("checklist") or ""
        return out
    return {}


def _jobs(db: Session, tenant_id: str, group_id: str, options: dict) -> list:
    from app.models.job import Job

    q = db.query(Job).filter(Job.tenant_id == tenant_id, Job.group_id == group_id,
                             Job.erp_submitted_at.isnot(None))
    if options.get("date_from"):
        q = q.filter(Job.created_at >= pm.parse_date(options["date_from"]))
    if options.get("date_to"):
        to = pm.parse_date(options["date_to"])
        q = q.filter(Job.created_at < date.fromordinal(to.toordinal() + 1))
    limit = max(1, min(int(options.get("limit") or DEFAULT_LIMIT), MAX_LIMIT))
    return q.order_by(Job.created_at.desc()).limit(limit).all()


def run(db: Session, check_id: str) -> None:
    """Fill one "jobs" check: counts + examples. Writes its status; never raises."""
    from app.core import fixed_value_skills as fvs
    from app.core import skill_party
    from app.core.erp_rules import effective_config
    from app.core.excel_entry import sheet_plans
    from app.models.product_master import ProductLookupCheck
    from app.models.template_group import TemplateGroup

    chk = db.get(ProductLookupCheck, check_id)
    if chk is None:
        return
    try:
        grp = db.get(TemplateGroup, chk.group_id)
        if grp is None:
            raise ValueError("The Shipment Type was deleted.")
        mapped = po.mapping(db, grp.id)
        if not mapped:
            raise ValueError('Choose the columns first ("Where the answers go").')
        labels = {f"{s['duty_type']}.{s['part']}": s["label"] for s in po.slots(db)}
        field_of = {(_k(c["sheet"]), _k(c["column"])): c.get("field") or "" for c in fvs.excel_columns(db, grp.id)}
        plans = [p for p in sheet_plans(effective_config(grp)) if p.get("scope") != "job"]
        by_sheet: dict[str, list[tuple]] = {}
        for m in mapped:
            sk = _k(m.excel_sheet)
            by_sheet.setdefault(sk, []).append((f"{m.duty_type}.{m.part}", _k(m.excel_column),
                                                field_of.get((sk, _k(m.excel_column)), "")))
        part_fields, stream = _key_fields(db, grp.id), (grp.mode or "")
        cols_of: dict[str, tuple] = {}
        for plan in plans:
            sk = _k(plan.get("sheet"))
            by_field = {(c.get("field") or "").strip(): _k(c.get("header") or c.get("field"))
                        for c in plan.get("columns") or [] if isinstance(c, dict)}
            part_col = next((by_field[f] for f in part_fields if f in by_field), "")
            desc_col = next((by_field[f] for f in DESC_FIELDS if f in by_field), "")
            cols_of[sk] = (part_col, desc_col)

        counts = {"jobs": 0, "jobs_no_excel": 0, "lines": 0, "values": 0, "team_changed": 0, "pm_had_it": 0,
                  **{k: 0 for k in OUTCOMES}}
        per_slot: dict[str, dict] = {}
        samples: dict[str, list] = {k: [] for k in SAMPLE_KINDS}
        no_columns: set[str] = set()
        answers: dict[tuple, object] = {}
        for job in _jobs(db, chk.tenant_id, grp.id, chk.options or {}):
            path = excel_file(job)
            if path is None:
                counts["jobs_no_excel"] += 1
                continue
            try:
                rows = sheet_rows(path, plans)
            except Exception:  # noqa: BLE001 - one unreadable file never stops the rest
                counts["jobs_no_excel"] += 1
                continue
            counts["jobs"] += 1
            try:
                importer = skill_party.job_party(db, job, stream) or ""
            except Exception:  # noqa: BLE001
                importer = ""
            finals = checklist_finals(db, job.id)
            on = (job.created_at.date() if job.created_at else None)
            for sk, slots in by_sheet.items():
                part_col, desc_col = cols_of.get(sk, ("", ""))
                if not part_col and not desc_col:
                    no_columns.add(sk)
                    continue
                for line, row in enumerate(rows.get(sk, []), start=1):
                    part, desc = row.get(part_col, "") if part_col else "", row.get(desc_col, "") if desc_col else ""
                    if not part and not desc:
                        continue
                    counts["lines"] += 1
                    key = (part, desc, importer, on)
                    if key not in answers:
                        answers[key] = pl.lookup_line(db, chk.tenant_id, part, desc, importer=importer,
                                                      group_id=grp.id, on=on)
                    ans = answers[key]
                    for slot, col, field in slots:
                        duty, _, part_name = slot.partition(".")
                        new_raw = ans.cth if (duty, part_name) == po.CTH_SLOT else \
                            ((ans.duties or {}).get(duty) or {}).get(part_name, "")
                        sent_raw = row.get(col, "")
                        final_raw = finals.get((sk, line, field), sent_raw) if field else sent_raw
                        new, sent, final = norm(slot, new_raw), norm(slot, sent_raw), norm(slot, final_raw)
                        if not new and not final:
                            continue
                        kind = ("same" if new == final else "pm_blank" if not new
                                else "pm_only" if not final else "different")
                        counts["values"] += 1
                        counts[kind] += 1
                        s = per_slot.setdefault(slot, {k: 0 for k in OUTCOMES})
                        s[kind] += 1
                        item = {"job": job.reference, "job_id": job.id, "sheet": sk, "line": line, "part_code": part,
                                "description": desc[:120], "slot": slot, "label": labels.get(slot, slot),
                                "sent": _text(sent_raw), "final": _text(final_raw), "new": _text(new_raw)}
                        if kind in samples and len(samples[kind]) < SAMPLES:
                            samples[kind].append(item)
                        if final != sent:
                            counts["team_changed"] += 1
                            counts["pm_had_it"] += int(new == final)
                            if len(samples["team_changed"]) < SAMPLES:
                                samples["team_changed"].append(item)
        counts["slots"] = per_slot
        counts["no_product_columns"] = sorted(no_columns)
        chk.counts, chk.samples, chk.status, chk.error = counts, samples, "done", ""
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        chk = db.get(ProductLookupCheck, check_id)
        if chk is not None:
            chk.status = "failed"
            chk.error = str(exc) if isinstance(exc, ValueError) else "Something went wrong during the comparison."
            db.commit()
        if not isinstance(exc, ValueError):
            logger.exception("product shadow check %s failed", check_id)


def start(db: Session, check_id: str) -> None:
    if not BACKGROUND:
        run(db, check_id)
        return
    from app.db.session import SessionLocal

    def _run():
        s = SessionLocal()
        try:
            run(s, check_id)
        finally:
            s.close()

    threading.Thread(target=_run, daemon=True, name=f"product-shadow-{check_id[:8]}").start()

