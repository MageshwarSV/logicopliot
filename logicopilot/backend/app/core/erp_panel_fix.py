"""Cargora AI Job Buddy: correct a failed job inside the side panel (29 Dec 2026).

Until now every failed job was opened in a window of its own. Most of them wait for one or two values, so the
panel asks for exactly those: the values the ERP refused (job.erp_help, app/core/erp_rejection.py).

  view     the boxes to ask for, each with the document page its value comes from. can_fix False = the job is
           opened in its window as before, with the reason in words.
  page     that document page as a picture (the panel opens it in a small window).
  submit   saves the values and sends the job to the ERP again - both through the website's own endpoints, so
           the checks, the edit history and who may do it are the same as on the job screen.

Nothing is saved unless every box has a good value, and a job that may already be in the ERP is never sent
from here: the person has to look in the ERP first.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

BOXES_MAX = 6          # more than this is easier beside the documents, in the job's own window
BRANCH_LABEL, CONSIGNEE_LABEL, COUNTRY_LABEL = (
    "ERP Importer Address / Branch Code", "ERP Consignee Name", "ERP Consignee Country")
# Boxes the job screen fills from a list written in the website itself (JobRunPage.tsx, FIELD_SELECT_OPTIONS).
_WEBSITE_LISTS = {"TransportModeCode", "Gross Weight Unit", "Payment Method", "AdvancePriorNormal",
                  "BETypeCode", "ContainerTypeCode"}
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


def _header(db: Session, job, label: str) -> str:
    """A job-level value by its field name."""
    from app.models.job import JobFieldValue

    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == label,
                                         JobFieldValue.row_index.is_(None)).all()
    return next(((f.value or "").strip() for f in fvs if (f.value or "").strip()), "")


def _choices(db: Session, job, fv, owner) -> tuple[list[dict], bool]:
    """([{value, label}], only these): the list the job screen shows for this box, [] for a box that is typed.
    "2:MADURAI" shows MADURAI and saves 2, as there."""
    raw = [str(o) for o in (getattr(owner, "fixed_options", None) or []) if str(o).strip()]
    if raw:
        style = getattr(owner, "dropdown_style", None)
        if style in ("search", "search_free"):
            return [{"value": o.strip(), "label": o.strip()} for o in raw], style == "search"
        pairs = [(o.split(":", 1) if ":" in o else [o, o]) for o in raw]
        return [{"value": v.strip(), "label": n.strip()} for v, n in pairs], True
    if fv.label_name == BRANCH_LABEL and fv.custom_field_id:
        from app.api.v1.jobs import _reference_options_payload
        from app.core.importer_gstin import gstin_rule
        from app.models.template_group import TemplateGroup

        party = _header(db, job, CONSIGNEE_LABEL)
        if party:                              # the branches of this importer only, never the whole table
            got = _reference_options_payload(
                db, fv.custom_field_id, key=party, country=_header(db, job, COUNTRY_LABEL),
                gstin=gstin_rule(db, db.get(TemplateGroup, job.group_id), owner))
            return [{"value": v, "label": v} for v in dict.fromkeys(o["value"] for o in got["options"])], True
    return [], False


def _needs_job_screen(db: Session, fv, choices: list[dict]) -> bool:
    """A box whose list only the job screen can show (a party name, a customs house): never typed blind here."""
    if choices or fv.row_index is not None:
        return False
    if fv.label_name in _WEBSITE_LISTS or fv.label_name == BRANCH_LABEL:
        return True
    if not fv.custom_field_id:
        return False
    from app.api.v1.jobs import party_owner_filter
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref

    return db.query(Ref.id).filter(*party_owner_filter(db, fv.custom_field_id), Ref.is_active.is_(True)).first() is not None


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
        groups: dict[tuple, list] = {}
        for i in it.get("field_value_ids") or []:
            if i in fvs:
                groups.setdefault((fvs[i].set_index or 1, fvs[i].row_index or 0), []).append(fvs[i])
        out += [{"item": it, "at": at, "fvs": group} for at, group in sorted(groups.items())]
    return out


def _why_not(db: Session, job, boxes: list[dict]) -> str:
    """Why this job cannot be corrected in the panel, in words for the person; "" when it can."""
    from app.core.erp_panel import _errors

    items = _items(job)
    if job.gk2_status != "failed":
        return "This job is not waiting for a correction."
    if _errors(job)[1]:
        return "This job may already be in the ERP. Check there first."
    if not items:
        return "Open the job to see what went wrong."
    if (job.erp_help or {}).get("excel_edited"):
        return "The ERP Excel of this job was edited by hand. Correct it in the job."
    if any(not i.get("fixable") for i in items) or {id(b["item"]) for b in boxes} != {id(i) for i in items}:
        return "One of these values cannot be typed here."
    if len(boxes) > BOXES_MAX:
        return "Many values are to be corrected. It is easier beside the documents."
    for b in boxes:
        b["owner"] = _owner(db, b["fvs"][0])
        b["choices"], b["only"] = _choices(db, job, b["fvs"][0], b["owner"])
        if _needs_job_screen(db, b["fvs"][0], b["choices"]):
            return f"{b['item']['display']} is chosen from a list in the job."
    return ""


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


def view(db: Session, tenant_id: str, user, job_id: str) -> dict:
    from app.core.erp_panel import _errors
    from app.core.erp_resubmit import erp_job_no

    job, _scope = _load(db, tenant_id, user, job_id)
    out = {"job_id": job.id, "reference": job.reference, "state": _state(job), "can_fix": False, "reason": "", "fields": []}
    if out["state"] != "failed":
        return {**out, "erp_job_no": (erp_job_no(job) or "") if out["state"] == "in_erp" else ""}
    boxes = _boxes(db, job)
    out["reason"] = _why_not(db, job, boxes)
    if out["reason"]:
        return out
    papers = _Papers(db, job)
    sets = {b["at"][0] for b in boxes} | {d.set_index for d in papers.docs if d.set_index}
    for b in boxes:
        fv, it = b["fvs"][0], b["item"]
        owner, fmt = b["owner"], _py_format(getattr(b["owner"], "date_format", None))
        value, suggest = (fv.value or "").strip(), (it.get("suggest") or "").strip()
        is_date = bool(getattr(owner, "date_picker", False))
        if is_date:
            value, suggest = _iso(value, fmt), _iso(suggest, fmt)
        elif b["only"] and suggest not in [o["value"] for o in b["choices"]]:
            suggest = ""
        source, lost = papers.of(fv, owner)
        where = [f"Invoice {b['at'][0]}" if len(sets) > 1 else "",
                 f"line {b['at'][1]}" if b["at"][1] else "", _line_name(db, job, b["at"]) if b["at"][1] else ""]
        out["fields"].append({
            "id": fv.id, "label": it["display"], "where": ", ".join(w for w in where if w),
            "type": "date" if is_date else "text",
            "value": value,
            "needs": it.get("needs") or "", "example": it.get("example") or "", "suggest": suggest,
            "options": b["choices"], "only_options": b["only"],
            "source": source, "missing_document": lost,
        })
    out["can_fix"], out["errors"] = True, _errors(job)[0]
    return out


def page(db: Session, tenant_id: str, user, job_id: str, document_id: str, number: int):
    from app.api.v1.jobs import get_job_document_page

    job, scope = _load(db, tenant_id, user, job_id)
    return get_job_document_page(job.id, document_id, number, db=db, scope=scope, user=user)


def submit(db: Session, tenant_id: str, user, job_id: str, values: dict[str, str]) -> dict:
    """Save what was typed ({field id: value}, the ids view() gave) and send the job to the ERP again."""
    from app.api.v1 import jobs as api
    from app.core.erp_panel import _entered_by_hand
    from app.core.job_owner import facts_many
    from app.core.operator_todo import _row, _values
    from app.models.job import Job
    from app.schemas.jobs import FieldValueCorrect

    job, scope = _load(db, tenant_id, user, job_id)
    # Two people, or two presses: the second one waits here and then finds the job already sent.
    db.query(Job.id).filter(Job.id == job.id).with_for_update().one()
    db.refresh(job)
    boxes = _boxes(db, job)
    why = _why_not(db, job, boxes)
    if why:
        raise HTTPException(status_code=409, detail=why)
    row = _row(db, job, {}, facts_many(db, [job])[job.id], values=_values(db, [job.id]).get(job.id, []))
    if _entered_by_hand(db, tenant_id, [{"job_id": job.id, "customer": row["client"], "shipment_type": row["stream"],
                                         "invoice_no": row["invoice_no"]}]):
        raise HTTPException(status_code=409, detail="This invoice is already in the ERP. Check there first.")

    ready: list[tuple] = []
    cache: dict = {}
    for b in boxes:
        fv, it = b["fvs"][0], b["item"]
        name = it["display"] + (f" (line {b['at'][1]})" if b["at"][1] else "")
        owner = b["owner"]
        typed = " ".join(str(values.get(fv.id, "")).split())
        if not typed:
            raise HTTPException(status_code=422, detail=f"Enter {name}.")
        if getattr(owner, "date_picker", False):
            try:
                typed = datetime.strptime(typed, "%Y-%m-%d").strftime(_py_format(owner.date_format))
            except ValueError:
                raise HTTPException(status_code=422, detail=f"{name}: this is not a date.")
        if b["only"] and typed not in [o["value"] for o in b["choices"]]:
            raise HTTPException(status_code=422, detail=f"{name}: choose a value from the list.")
        if typed in [str(s).strip() for s in it.get("sent") or []]:
            raise HTTPException(status_code=422, detail=f"{name}: the ERP refused this value. Enter another one.")
        for one in b["fvs"]:
            try:                                       # every value is checked before the first one is saved
                saved = api._prepare_correction(db, job, one, typed, cache)
            except HTTPException as exc:
                raise HTTPException(status_code=422, detail=f"{name}: {exc.detail}") from exc
            ready.append((one.id, saved))
    for i, saved in ready:
        api.correct_field_value(i, FieldValueCorrect(corrected_value=saved), db=db, scope=scope, user=user)
    # Saving let go of the lock above, so somebody else may have sent the job meanwhile: looked at once more.
    db.query(Job.id).filter(Job.id == job.id).with_for_update().one()
    db.refresh(job)
    if job.gk2_status != "failed":
        raise HTTPException(status_code=409, detail="This job was already sent again.")
    api.gk2_approve(job.id, db=db, scope=scope, user=user)
    return {"ok": True, "state": _state(job)}
