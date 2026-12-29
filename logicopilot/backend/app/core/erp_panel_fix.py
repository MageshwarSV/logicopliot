"""Cargora AI Job Buddy: correct a job inside the side panel (29 Dec 2026). No other window is needed.

  view       a failed job: a box for each value the ERP refused (job.erp_help, app/core/erp_rejection.py), each
             with the document page its value comes from.
  values     any other value of the job, found by its name ("net weight").
  choices    the list behind a box that is chosen, not typed.
  page       that document page as a picture (the panel opens it in a small window).
  submit     saves the values and sends the failed job to the ERP again.
  in_erp     the person looked: the failed job is in the ERP already.
  update     a job that is in the ERP: the values are saved and changed in that same ERP job
             (app/core/erp_cell_update.py). Never a new one.

Saving and sending go through the website's own endpoints, so the checks, the edit history and who may do it
are the same as on the job screen. Nothing is saved unless every value is good. A job that may already be in
the ERP is sent again only after the person said it is not there.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

LIST_MAX = 300         # a longer list is searched (choices), not sent whole
FOUND_MAX = 40         # values shown for one search
# Boxes the job screen fills from a list written in the website itself (JobRunPage.tsx, FIELD_SELECT_OPTIONS).
_WEBSITE_LISTS = {
    "TransportModeCode": ["S", "A"],
    "Gross Weight Unit": ["KGS", "MTS"],
    "Payment Method": ["T:Transaction", "D:Deferred"],
    "AdvancePriorNormal": ["A:Advance", "P:Prior", "N:Normal"],
    "BETypeCode": ["H:H - Home Consumption", "W:W - Ware House", "X:X - Ex-bond BE", "Z:Z - SEZ BE (FTA - SEZ)",
                   "T:T - SEZ (DTA Sales - Trading)", "M:M - SEZ (DTA Sales - Manufacturing)",
                   "V:V - SEZ Goods Movement (Manufacturing Goods)", "S:S - SEZ (DTA Sales - Stock Clearance)"],
    "ContainerTypeCode": ["22B0", "22G0", "22G1", "22P1", "22P3", "22R1", "22U1", "22UP", "29P0", "42G0", "42G1",
                          "42P1", "42P3", "42R1", "42U1", "42UP", "45G0", "45R1", "49P0", "L5G1", "L5R1"],
}
_TOKENS = {"DD": "%d", "MMM": "%b", "MM": "%m", "YYYY": "%Y"}


def _load(db: Session, tenant_id: str, user, job_id: str):
    from app.api.v1.jobs import _load_job
    from app.core.deps import TenantScope

    scope = TenantScope(tenant_id=tenant_id, is_super_admin=False)
    return _load_job(db, job_id, scope, user), scope


def _py_format(fmt: str | None) -> str:
    """The template's date format for Python: "DD-MMM-YYYY" -> "%d-%b-%Y"."""
    out = (fmt or "").strip().upper() or "DD-MMM-YYYY"
    for token in ("YYYY", "MMM", "MM", "DD"):
        out = out.replace(token, _TOKENS[token]) if token != "MM" or "%b" not in out else out
    return out if "%d" in out and "%Y" in out and ("%b" in out or "%m" in out) else "%d-%b-%Y"


def _iso(value: str, fmt: str) -> str:
    try:
        return datetime.strptime(value.strip(), fmt).date().isoformat()
    except ValueError:
        return ""


def _owner(db: Session, fv):
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark

    if fv.mark_id:
        return db.get(FieldMark, fv.mark_id)
    return db.get(CustomField, fv.custom_field_id) if fv.custom_field_id else None


def _choices(db: Session, job, fv, owner) -> tuple[list[dict], bool]:
    """([{value, label}], only these): the list the job screen shows for this box, [] for a box that is typed.
    "2:MADURAI" shows MADURAI and saves 2, as there."""
    from app.core.auto_erp_items import options_for

    raw = [str(o) for o in (getattr(owner, "fixed_options", None) or []) if str(o).strip()]
    style = getattr(owner, "dropdown_style", None) if raw else None
    if style in ("search", "search_free"):
        return [{"value": o.strip(), "label": o.strip()} for o in raw], style == "search"
    raw = raw or (_WEBSITE_LISTS.get(fv.label_name) or [])
    if raw:
        pairs = [(o.split(":", 1) if ":" in o else [o, o]) for o in raw]
        return [{"value": v.strip(), "label": n.strip()} for v, n in pairs], True
    if fv.custom_field_id and fv.row_index is None:      # a party, a branch, a port, a customs house
        return [{"value": v, "label": v} for v in options_for(db, job, fv.label_name)], True
    return [], False


def _items(job) -> list[dict]:
    help_ = job.erp_help if isinstance(job.erp_help, dict) else {}
    # "Sheet" is the heading of the ERP's own error table, read as a value on some older failures.
    return [i for i in help_.get("items") or [] if str(i.get("display") or "").strip() != "Sheet"]


def _boxes(db: Session, job) -> list[dict]:
    """One box per value to type: [{item, fvs}]. Two values of the same invoice and line are one box."""
    from app.models.job import JobFieldValue

    items = _items(job)
    ids = {i for it in items for i in it.get("field_value_ids") or []}
    fvs = {f.id: f for f in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.id.in_(ids)).all()} if ids else {}
    out = []
    for it in items:
        if it.get("fixable"):
            out += _group([fvs[i] for i in it.get("field_value_ids") or [] if i in fvs], it)
    return out


def _prepare(db: Session, job, boxes: list[dict]) -> None:
    """Each box gets its field's settings and its list; the same field on 40 lines is looked up once."""
    seen: dict = {}
    for b in boxes:
        fv = b["fvs"][0]
        key = (fv.mark_id, fv.custom_field_id, fv.row_index is None)
        if key not in seen:
            owner = _owner(db, fv)
            seen[key] = (owner, *_choices(db, job, fv, owner))
        b["owner"], b["choices"], b["only"] = seen[key]


def _group(fvs: list, item: dict) -> list[dict]:
    """One box for each invoice and line."""
    groups: dict[tuple, list] = {}
    for f in fvs:
        groups.setdefault((f.set_index or 1, f.row_index or 0), []).append(f)
    return [{"item": item, "at": at, "fvs": group} for at, group in sorted(groups.items())]


class _Papers:
    """The page each value comes from. A value that was read has its document; an empty one is looked for on the
    document its field is read from, then on the document the rest of its line came from."""

    def __init__(self, db: Session, job):
        from app.models.job import JobDocument, JobFieldValue
        from app.models.template_document import TemplateDocument

        self.docs = (db.query(JobDocument).filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None))
                     .order_by(JobDocument.file_index).all())
        self.names = dict(db.query(TemplateDocument.id, TemplateDocument.name)
                          .filter(TemplateDocument.group_id == job.group_id))
        self.found = (db.query(JobFieldValue.job_document_id, JobFieldValue.set_index, JobFieldValue.row_index,
                               JobFieldValue.found_page)
                      .filter(JobFieldValue.job_id == job.id, JobFieldValue.job_document_id.isnot(None)).all())

    def _has(self, doc, page: int) -> bool:
        from app.api.v1.jobs import _job_doc_dir

        return page >= 1 and (_job_doc_dir(doc.id) / "pages" / f"page_{page}.png").exists()

    def of(self, fv, owner) -> tuple[dict | None, str]:
        """(the page to show, the name of the document that did not come)."""
        at, row = fv.set_index or 1, fv.row_index
        by_id = {d.id: d for d in self.docs}
        slots = [s for s in [fv.template_document_id, *(getattr(owner, "source_document_ids", None) or [])] if s]
        docs = [by_id[fv.job_document_id]] if fv.job_document_id in by_id else []
        for slot in slots:
            mine = [d for d in self.docs if d.template_document_id == slot]
            docs += [d for d in mine if (d.set_index or 1) == at] or mine
        if row is not None:
            docs += [by_id[d] for d, s, r, _p in self.found if (s or 1) == at and r == row and d in by_id]
        for d in dict.fromkeys(docs):
            line = [p for i, s, r, p in self.found if i == d.id and p and r == row and (s or 1) == at]
            pages = [fv.found_page if fv.job_document_id == d.id else None, *(line if row is not None else []), 1]
            page = next((p for p in pages if p and self._has(d, p)), None)
            if page is None:
                continue
            box = None
            if fv.job_document_id == d.id and fv.found_page == page and None not in (
                    fv.found_x, fv.found_y, fv.found_width, fv.found_height):
                box = [fv.found_x, fv.found_y, fv.found_width, fv.found_height]
            return {"document_id": d.id, "page": page, "pages": d.page_count or 1,
                    "title": self.names.get(d.template_document_id) or "Document", "box": box}, ""
        came = {d.template_document_id for d in self.docs}
        lost = next((self.names[s] for s in slots if s in self.names and s not in came), "")
        return None, "" if docs else lost


def _line_name(db: Session, job, at: tuple) -> str:
    """The goods of a product line, so the person knows which one is asked for."""
    from app.models.job import JobFieldValue

    rows = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index == at[1],
                                          JobFieldValue.label_name.ilike("%description%")).all()
    text = next((" ".join(f.value.split()) for f in rows if (f.set_index or 1) == at[0] and (f.value or "").strip()), "")
    return text if len(text) <= 60 else text[:57].rstrip() + "..."


def _state(job) -> str:
    if job.gk2_status in ("submitted", "already_submitted"):
        return "in_erp"
    return "failed" if job.gk2_status == "failed" else "sending"


def _fields(db: Session, job, boxes: list[dict]) -> list[dict]:
    """The boxes for the panel."""
    if not boxes:
        return []
    _prepare(db, job, boxes)
    papers = _Papers(db, job)
    sets = {b["at"][0] for b in boxes} | {d.set_index for d in papers.docs if d.set_index}
    goods: dict = {}
    out = []
    for b in boxes:
        fv, it, at = b["fvs"][0], b["item"], b["at"]
        owner, fmt = b["owner"], _py_format(getattr(b["owner"], "date_format", None))
        value, suggest = (fv.value or "").strip(), str(it.get("suggest") or "").strip()
        is_date = bool(getattr(owner, "date_picker", False))
        if is_date:
            value, suggest = _iso(value, fmt), _iso(suggest, fmt)
        elif b["only"] and suggest not in [o["value"] for o in b["choices"]]:
            suggest = ""
        if at[1] and at not in goods:
            goods[at] = _line_name(db, job, at)
        source, lost = papers.of(fv, owner)
        where = [f"Invoice {at[0]}" if len(sets) > 1 else "", f"line {at[1]}" if at[1] else "", goods.get(at, "")]
        long = len(b["choices"]) > LIST_MAX
        out.append({
            "id": fv.id, "label": it["display"], "where": ", ".join(w for w in where if w), "line": at[1],
            "type": "date" if is_date else "text",
            "value": value, "why": it.get("why") or "",
            "needs": it.get("needs") or "", "example": it.get("example") or "", "suggest": suggest,
            "options": [] if long else b["choices"], "only_options": b["only"] and bool(b["choices"]), "search": long,
            "source": source, "missing_document": lost,
        })
    return out


def view(db: Session, tenant_id: str, user, job_id: str) -> dict:
    from app.core.erp_panel import _errors
    from app.core.erp_resubmit import erp_job_no

    job, _scope = _load(db, tenant_id, user, job_id)
    out = {"job_id": job.id, "reference": job.reference, "state": _state(job), "check_erp": False, "fields": []}
    if out["state"] != "failed":
        return {**out, "erp_job_no": (erp_job_no(job) or "") if out["state"] == "in_erp" else ""}
    errors, look_first = _errors(job)
    out["check_erp"] = look_first or bool(erp_job_no(job))
    boxes = _boxes(db, job)
    out["fields"] = _fields(db, job, boxes)
    # What the ERP said about a value that has no box of its own: shown, and looked for below by its name.
    asked = {id(b["item"]) for b in boxes}
    lost = [i for i in _items(job) if id(i) not in asked]
    out["errors"] = errors if lost or not boxes else []
    return out


def _all_values(db: Session, job) -> list:
    """The job's values a person can see on the job screen."""
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue

    hidden = {i for (i,) in db.query(CustomField.id).filter(CustomField.group_id == job.group_id,
                                                            CustomField.hidden_from_capture.is_(True))}
    return [f for f in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
            if (f.mark_id or f.custom_field_id) and f.custom_field_id not in hidden]


def values(db: Session, tenant_id: str, user, job_id: str, q: str) -> dict:
    """The job's values whose name has these words, in the order of the lines."""
    from app.core.erp_panel import _names
    from app.core.erp_rejection import _pretty

    job, _scope = _load(db, tenant_id, user, job_id)
    words = q.lower().replace("_", " ").split()
    if not words:
        return {"fields": [], "more": 0}
    all_ = _all_values(db, job)
    names = _names(db, job.group_id, {f.label_name for f in all_})
    found: dict[str, list] = {}
    for f in all_:
        shown = names.get(f.label_name) or _pretty(f.label_name)
        if all(w in f"{shown} {f.label_name}".lower().replace("_", " ") for w in words):
            found.setdefault(shown, []).append(f)
    boxes = [b for name in sorted(found, key=lambda n: (len(n), n)) for b in _group(found[name], {"display": name})]
    return {"fields": _fields(db, job, boxes[:FOUND_MAX]), "more": max(0, len(boxes) - FOUND_MAX)}


def choices(db: Session, tenant_id: str, user, job_id: str, value_id: str, q: str) -> dict:
    from app.models.job import JobFieldValue

    job, _scope = _load(db, tenant_id, user, job_id)
    fv = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.id == value_id).first()
    if fv is None:
        raise HTTPException(status_code=404, detail="This value is not on the job.")
    words = q.lower().split()
    got = [o for o in _choices(db, job, fv, _owner(db, fv))[0] if all(w in o["label"].lower() for w in words)]
    return {"options": got[:30]}


def page(db: Session, tenant_id: str, user, job_id: str, document_id: str, number: int):
    from app.api.v1.jobs import get_job_document_page

    job, scope = _load(db, tenant_id, user, job_id)
    return get_job_document_page(job.id, document_id, number, db=db, scope=scope, user=user)


def _save(db: Session, job, scope, user, typed: dict[str, str], boxes: list[dict]) -> list[str]:
    """Check every value, then save them all. `boxes` are the ones that must be filled; any other value of the
    job may come with them. Returns what was saved."""
    from app.api.v1 import jobs as api
    from app.schemas.jobs import FieldValueBulkItem, FieldValueCorrect, FieldValuesBulk

    asked = {f.id for b in boxes for f in b["fvs"]}
    extra = [f for f in _all_values(db, job) if f.id in typed and f.id not in asked]
    if set(typed) - asked - {f.id for f in extra}:
        raise HTTPException(status_code=409, detail="The job has changed. Reload the page and try again.")
    more = [b for f in extra for b in _group([f], {"display": ""})]
    _prepare(db, job, boxes + more)
    if more:
        from app.core.erp_panel import _names

        names = _names(db, job.group_id, {f.label_name for f in extra})
        for b in more:
            b["item"]["display"] = names.get(b["fvs"][0].label_name) or b["fvs"][0].label_name
    ready: list[tuple] = []
    cache: dict = {}
    for b in boxes + more:
        fv, it, owner = b["fvs"][0], b["item"], b["owner"]
        name = it["display"] + (f" (line {b['at'][1]})" if b["at"][1] else "")
        value = " ".join(str(typed.get(fv.id, "")).split())
        if not value:
            raise HTTPException(status_code=422, detail=f"Enter {name}.")
        if getattr(owner, "date_picker", False):
            try:
                value = datetime.strptime(value, "%Y-%m-%d").strftime(_py_format(owner.date_format))
            except ValueError:
                raise HTTPException(status_code=422, detail=f"{name}: this is not a date.")
        if b["only"] and b["choices"] and value not in [o["value"] for o in b["choices"]]:
            raise HTTPException(status_code=422, detail=f"{name}: choose a value from the list.")
        if value in [str(s).strip() for s in it.get("sent") or []]:
            raise HTTPException(status_code=422, detail=f"{name}: the ERP refused this value. Enter another one.")
        for one in b["fvs"]:
            try:                                       # every value is checked before the first one is saved
                saved = api._prepare_correction(db, job, one, value, cache)
            except HTTPException as exc:
                raise HTTPException(status_code=422, detail=f"{name}: {exc.detail}") from exc
            ready.append((one.id, saved, one.row_index is not None))
    lines = [FieldValueBulkItem(id=i, value=v) for i, v, line in ready if line]
    for i, v, line in ready:
        if not line:
            api.correct_field_value(i, FieldValueCorrect(corrected_value=v), db=db, scope=scope, user=user)
    if lines:
        api.correct_field_values_bulk(job.id, FieldValuesBulk(updates=lines), db=db, scope=scope, user=user)
    return [v for _i, v, _line in ready]


def _lock(db: Session, job) -> None:
    """Two people, or two presses: the second one waits here and then finds the job already sent."""
    from app.models.job import Job

    db.query(Job.id).filter(Job.id == job.id).with_for_update().one()
    db.refresh(job)


def _by_hand(db: Session, tenant_id: str, job) -> bool:
    from app.core.erp_panel import _entered_by_hand
    from app.core.job_owner import facts_many
    from app.core.operator_todo import _row, _values

    row = _row(db, job, {}, facts_many(db, [job])[job.id], values=_values(db, [job.id]).get(job.id, []))
    return bool(_entered_by_hand(db, tenant_id, [{"job_id": job.id, "customer": row["client"],
                                                  "shipment_type": row["stream"], "invoice_no": row["invoice_no"]}]))


def submit(db: Session, tenant_id: str, user, job_id: str, typed: dict[str, str], not_in_erp: bool = False) -> dict:
    """Save what was typed ({field id: value}) and send the failed job to the ERP again."""
    from app.api.v1 import jobs as api
    from app.core import erp_cell_update as cells
    from app.core import erp_excel_edit
    from app.core.erp_panel import _errors
    from app.core.erp_resubmit import erp_job_no

    job, scope = _load(db, tenant_id, user, job_id)
    _lock(db, job)
    if job.gk2_status != "failed":
        raise HTTPException(status_code=409, detail="This job is not waiting for a correction.")
    if erp_job_no(job):
        raise HTTPException(status_code=409, detail=f"This job is in the ERP as {erp_job_no(job)}. Open it there.")
    if _errors(job)[1] and not not_in_erp:
        raise HTTPException(status_code=409, detail="This job may already be in the ERP. Check there first.")
    if _by_hand(db, tenant_id, job):
        raise HTTPException(status_code=409, detail="This invoice is already in the ERP. Check there first.")
    # Somebody edited this job's ERP Excel by hand: that copy is what goes in, so the correction goes into it too.
    edited = erp_excel_edit.edited_file(job.id)
    try:
        before = cells.snapshot(db, job) if edited and typed else None
        saved = _save(db, job, scope, user, typed, _boxes(db, job))
        if before is not None:
            cells.apply(edited, cells.diff(before, cells.snapshot(db, job)), edited, saved)
    except (cells.UpdateRefused, api.ExcelBuildFailed) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # Saving let go of the lock above, so somebody else may have sent the job meanwhile: looked at once more.
    _lock(db, job)
    if job.gk2_status != "failed":
        raise HTTPException(status_code=409, detail="This job was already sent again.")
    api.gk2_approve(job.id, db=db, scope=scope, user=user)
    return {"ok": True, "state": _state(job)}


def in_erp(db: Session, tenant_id: str, user, job_id: str) -> dict:
    from app.api.v1.jobs import already_in_erp

    job, scope = _load(db, tenant_id, user, job_id)
    already_in_erp(job.id, db=db, scope=scope, user=user)
    return {"ok": True}


# ------------------------------------------------------------ a job that is in the ERP
def assumed_fields(db: Session, job, rows: list[dict]) -> None:
    """Give each "AI assumed" row of the panel its box ("fields"); a row that is no value of the job gets none."""
    from app.models.job import JobFieldValue

    ids = {i for r in rows for i in r.get("fv_ids") or []}
    fvs = {f.id: f for f in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.id.in_(ids)).all()} if ids else {}
    boxes, at = [], []
    for r in rows:
        mine = _group([fvs[i] for i in r.pop("fv_ids", None) or [] if i in fvs], {"display": r["label"], "why": r["why"]})
        r["fields"] = []
        boxes += mine
        at += [r] * len(mine)
    for r, f in zip(at, _fields(db, job, boxes)):
        r["fields"].append(f)


def update(db: Session, tenant_id: str, user, job_id: str, typed: dict[str, str]) -> dict:
    """Save the values and change them in the job's own ERP job. Never a new job, never the whole Excel."""
    from app.api.v1.jobs import ExcelBuildFailed
    from app.core import erp_cell_update as cells

    job, scope = _load(db, tenant_id, user, job_id)
    _lock(db, job)
    why = cells.why_not(db, job)
    if why:
        raise HTTPException(status_code=409, detail=why)
    try:
        before = cells.snapshot(db, job)
        saved = _save(db, job, scope, user, typed, [])
        waiting = cells.save_change(job, before, cells.snapshot(db, job), saved)
    except (cells.UpdateRefused, ExcelBuildFailed) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not waiting:
        raise HTTPException(status_code=409, detail="Saved in Cargora. The ERP does not use this value, so nothing changes there.")
    _lock(db, job)
    why = cells.why_not(db, job)
    if why:
        raise HTTPException(status_code=409, detail=why)
    cells.start(db, job, user)
    return {"ok": True, "state": "sending"}


def update_state(db: Session, tenant_id: str, user, job_id: str) -> dict:
    """How the last update of this ERP job went: state "" (none) / sending / done / failed."""
    from app.core import erp_cell_update as cells

    job, _scope = _load(db, tenant_id, user, job_id)
    if job.gk2_status == "failed":
        cells.finish(db, job.id)              # the run was cut off (a restart) before it could say so
    data = cells.read(job.id) or {}
    return {"state": data.get("state") or "", "error": data.get("error") or "", "changed": data.get("done") or [],
            "at": data.get("at") or ""}
