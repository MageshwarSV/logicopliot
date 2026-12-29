"""Cargora AI Job Buddy, step 1 (24 Dec 2026): what the extension's side panel shows for the job open in the ERP.

Read only: nothing here changes a job or the ERP. The panel knows one thing, the ERP job number on the
screen; job_for_ext() finds the Cargora job behind it and applies the SAME access rule as the website
(jobs._load_job), so a person sees in the panel exactly the jobs they may open in Cargora.

  view   the job (number, customer, Shipment Type, branch, invoices, BL / AWB), when it went into the
         ERP, the values to check (the Auto ERP checklist, app/core/auto_erp_items.py) and the files.
  file   one of those files, by the key the view gave. Served by the website's own file endpoints.

A job that never reached the ERP has no ERP job number, so it cannot show in view(). Those come from
failed() (28 Dec 2026): the jobs the ERP did not take, for the person signed in to the extension. Each opens
in a small window of its own (/fix/<job id>, the job screen without the menu: frontend JobRunPage.tsx, popup) to correct the value and send it again.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import failure_codes

# The same two that count as open on the job screen (AutoErpChecklist.tsx); the rest are for information.
TO_CHECK = ("confirm", "default")


def job_for_ext(db: Session, tenant_id: str, user, erp_job_no: str):
    """(job, reason): the job this person may see, else None with "not_linked" or "no_access"."""
    from app.api.v1.jobs import _load_job
    from app.core.deps import TenantScope
    from app.core.erp_extension import cargora_job_for

    job = cargora_job_for(db, tenant_id, erp_job_no)
    if job is None:
        return None, "not_linked"
    try:
        return _load_job(db, job.id, TenantScope(tenant_id=tenant_id, is_super_admin=False), user), ""
    except HTTPException:
        return None, "no_access"


def _invoices(values: list[tuple[str, str]]) -> list[str]:
    """Every different invoice number read, from the first invoice-number field of the job."""
    label, out = "", []
    for name, raw in values:
        low, v = (name or "").lower(), (raw or "").strip()
        if not v or "invoice" not in low or not ("no" in low.split() or "no." in low or "number" in low):
            continue
        label = label or name
        if name == label and v not in out:
            out.append(v)
    return out


def _names(db: Session, group_id: str, labels: set[str]) -> dict[str, str]:
    """Field name -> what the template calls it on screen (display_label), where it has one."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    if not labels:
        return {}
    marks = (db.query(FieldMark.label_name, FieldMark.display_label)
             .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
             .filter(TemplateDocument.group_id == group_id, FieldMark.label_name.in_(labels)).all())
    fields = db.query(CustomField.label_name, CustomField.display_label).filter(
        CustomField.group_id == group_id, CustomField.label_name.in_(labels)).all()
    return {name: shown.strip() for name, shown in [*marks, *fields] if (shown or "").strip()}


def _checks(db: Session, job) -> tuple[list[dict], list[dict]]:
    """(to check, filled by Cargora). A value a person corrected or confirmed is done and left out."""
    from app.core.auto_erp_items import current_items

    todo, filled = [], []
    items = current_items(db, job)
    names = _names(db, job.group_id, {it.get("label") or "" for it in items})
    for it in items:
        if it["checked"] or it["status"] == "matched":
            continue
        row = {"label": names.get(it.get("label") or "", it.get("label") or ""), "value": it.get("current") or "", "why": it.get("how") or "",
               "where": it.get("where") or "", "fv_ids": it.get("fv_ids") or []}
        (todo if it["status"] in TO_CHECK else filled).append(row)
    return todo, filled


def _missing(db: Session, job) -> list[str]:
    """The required documents of the job's template of which no file came."""
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    came = db.query(JobDocument.template_document_id).filter(
        JobDocument.job_id == job.id, JobDocument.file_path.isnot(None))
    return [n for (n,) in db.query(TemplateDocument.name).filter(
        TemplateDocument.group_id == job.group_id, TemplateDocument.is_required.is_(True),
        TemplateDocument.id.notin_(came)).order_by(TemplateDocument.order_index)]


def _files(db: Session, job) -> list[dict]:
    """[{key, name, title, group}]: the job's documents, the mail's own attachments, files from the ERP."""
    from app.core.job_email import read_email_meta
    from app.models.job import JobDocument
    from app.models.supporting_document import SupportingDocument
    from app.models.template_document import TemplateDocument

    out: list[dict] = []
    seen: set[str] = set()
    rows = (db.query(JobDocument, TemplateDocument.name)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None))
            .order_by(TemplateDocument.order_index, JobDocument.file_index).all())
    for d, title in rows:
        if d.file_path in seen:                       # one Excel file fills several documents (a sheet each)
            continue
        seen.add(d.file_path)
        out.append({"key": f"doc:{d.id}", "title": title, "name": d.original_name or Path(d.file_path).name,
                    "group": "documents"})
    same = Counter(f["title"] for f in out)            # ten invoices: "Invoice 1" ... "Invoice 10"
    at: Counter = Counter()
    for f in out:
        if same[f["title"]] > 1:
            at[f["title"]] += 1
            f["title"] = f"{f['title']} {at[f['title']]}"
    for s in db.query(SupportingDocument).filter(SupportingDocument.job_id == job.id).order_by(
            SupportingDocument.created_at).all():
        for f in s.files or []:
            if f.get("stored_as"):
                out.append({"key": f"sup:{s.id}:{f['stored_as']}", "title": s.label,
                            "name": f.get("original_name") or f["stored_as"], "group": "documents"})
    for a in (read_email_meta(job.id) or {}).get("attachments") or []:
        if a.get("stored_as"):
            out.append({"key": f"mail:{a['stored_as']}", "title": "", "name": a.get("name") or a["stored_as"],
                        "group": "mail"})
    for name, item in (job.erp_captured or {}).items():
        if isinstance(item, dict) and item.get("file") and item.get("usage") != "internal" \
                and "screenshot" not in name.lower():
            out.append({"key": f"erp:{item['file']}", "title": name, "name": Path(item["file"]).name, "group": "erp"})
    for f in out:
        f["name"] = " ".join(str(f["name"]).split())    # a mail can break a file name over two lines
    return out


def view(db: Session, tenant_id: str, user, erp_job_no: str) -> dict:
    from app.core.operator_todo import _row, _values

    job, reason = job_for_ext(db, tenant_id, user, erp_job_no)
    if job is None:
        return {"erp_job_no": erp_job_no, "linked": False, "reason": reason}
    values = _values(db, [job.id]).get(job.id, [])
    r = _row(db, job, {}, values=values)
    todo, filled = _checks(db, job)
    from app.core import erp_cell_update, erp_panel_fix

    erp_panel_fix.assumed_fields(db, job, [*todo, *filled])
    return {"erp_job_no": erp_job_no, "linked": True, "no_update": erp_cell_update.why_not(db, job), "job_id": job.id, "reference": job.reference,
            "customer": r["client"], "shipment_type": r["stream"], "branch": r["branch"],
            "invoices": _invoices(values), "bl_no": r["bl_no"], "bl_label": r["bl_label"],
            "received_at": r["created_at"], "in_erp_at": r["in_erp_at"], "checklist_sent_at": r["checklist_sent_at"],
            "to_check": todo, "filled": filled, "files": _files(db, job), "missing": _missing(db, job)}


def file(db: Session, tenant_id: str, user, erp_job_no: str, key: str):
    """The file behind one of view()'s keys, through the website's endpoint for that kind of file."""
    from app.api.v1 import jobs as api
    from app.core.deps import TenantScope

    job, _reason = job_for_ext(db, tenant_id, user, erp_job_no)
    if job is None:
        raise HTTPException(status_code=404, detail="This job is not linked to Cargora.")
    scope = TenantScope(tenant_id=tenant_id, is_super_admin=False)
    kind, _, rest = key.partition(":")
    if kind == "doc":
        return api.download_document_file(job.id, rest, db=db, scope=scope, user=user)
    if kind == "sup":
        doc_id, _, stored = rest.partition(":")
        return api.download_supporting_document_file(job.id, doc_id, stored, db=db, scope=scope, user=user)
    if kind == "mail":
        return api.download_prealert_attachment(job.id, rest, db=db, scope=scope, user=user)
    if kind == "erp":
        return api.get_captured_file(job.id, rest, db=db, scope=scope, user=user)
    raise HTTPException(status_code=404, detail="File not found")


# ------------------------------------------------------------ jobs that did not go into the ERP
FAILED_DAYS = 7
FAILED_MAX = 50
ERRORS_MAX = 3


# A run that ended without the ERP naming a value: a few words, not the robot's own.
_PLAIN = {
    "not_confirmed": "No job number came from the ERP",
    "robot_stuck": "The entry stopped halfway",
    "popup": "A message in the ERP stopped the entry",
    "timeout": "The ERP was too slow",
    "interrupted": "The entry was cut off",
    "login_dropped": "The ERP login dropped",
    "no_login_setup": "No ERP login is set up for this branch",
    "duplicate_shipment": "The same shipment is already in the ERP",
    "record_exists": "It is already in the ERP",
}
# The run ended after data may have gone in: the person looks in the ERP before sending it again.
CHECK_ERP = {"not_confirmed", "robot_stuck", "popup", "timeout", "interrupted", "login_dropped", "duplicate_shipment",
             "record_exists", "stopped_by_hand"}
_LOGIN_DOWN = re.compile(r"ERP login for branch (.+?) is not live", re.I)
_CODES = {"RITC", "SQC", "CTH", "HSN", "BE", "BL", "AWB", "IEC", "GST", "UQC", "FOB", "CIF", "ERP", "ID", "AD"}


def _short(text: str, most: int = 80) -> str:
    return text if len(text) <= most else text[:most - 3].rstrip() + "..."


def _words(name: str) -> str:
    """The ERP's column name as words: Destination_Port_Code -> Destination port code."""
    parts = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", (name or "").replace("_", " ")).split()
    out = [w if w.upper() in _CODES or (w.isupper() and len(w) <= 4) else w.lower() for w in parts]
    return " ".join([out[0][:1].upper() + out[0][1:], *out[1:]]) if out else ""


def _bullet(name: str, rule: str) -> str:
    """One refused value in a few words, from the ERP's own rule: "CTH is missing"."""
    name, low = _words(name), rule.lower()
    size = re.search(r"(\d+) characters?", low)
    if "mandatory" in low or "required" in low:
        return f"{name} is missing"
    if size:
        return f"{name}: at most {size.group(1)} characters" if "maximum" in low else f"{name} must have {size.group(1)} characters"
    if "2-letter" in low:
        return f"{name} must be a 2-letter code"
    if "not available" in low:
        return f"{name} is not available in the ERP"
    if "not present in" in low:
        return f"{name} is not in the ERP's list"
    return f"{name} is wrong"


def _errors(job) -> tuple[list[str], bool]:
    """(what is wrong in this job, a few words for each error; whether to look in the ERP first)."""
    help_ = job.erp_help if isinstance(job.erp_help, dict) else {}
    out: list[str] = []
    for i in help_.get("items") or []:
        name = str(i.get("display") or "").strip()
        rules = [" ".join(str(r).split()) for r in i.get("rules") or []]
        # An export job that failed before 28 Dec 2026 was read one column off: "Error" as the sheet, the
        # sheet as the value's name, and the name in front of the rule. "Sheet" is the table's heading.
        if name == "Sheet":
            continue
        if i.get("sheet") == "Error":
            lines = [_bullet(*r.split(" ", 1)) for r in rules if " " in r]
        else:
            lines = [_bullet(name, rules[0] if rules else "")] if name else []
        out += [x for x in (_short(x) for x in lines) if x not in out]
    if out:
        return out, False
    if help_.get("items"):
        return ["The ERP refused some values"], False
    why = " ".join(str(job.erp_reason or "").split())
    down = _LOGIN_DOWN.search(why)
    if down:
        return [f"The ERP login for {down.group(1)} was not working"], False
    code = failure_codes.classify(why, job.erp_diagnosis)
    return [_PLAIN.get(code) or _short(why) or "The ERP entry failed"], code in CHECK_ERP


def _first_word(name: str) -> str:
    return (re.findall(r"[a-z0-9]+", (name or "").lower().replace("m/s", " ")) or [""])[0]


def _entered_by_hand(db: Session, tenant_id: str, rows: list[dict]) -> set[str]:
    """Which of these failed jobs someone has entered in the ERP since: the ERP's own job register (read
    twice a day) has the same invoice number, for the same party, in the same direction. Sent again they
    would be in the ERP twice."""
    from app.models.erp_job_register import ErpJobRegister as Reg

    invoice = {r["job_id"]: (r["invoice_no"] or "").split(",")[0].strip() for r in rows}
    wanted = {v for v in invoice.values() if len(v) >= 5}
    if not wanted:
        return set()
    there: dict[str, list] = {}
    for no, party, kind in db.query(Reg.invoice_no, Reg.party_name, Reg.job_type).filter(
            Reg.tenant_id == tenant_id, Reg.invoice_no.in_(wanted)):
        there.setdefault(no, []).append((_first_word(party), (kind or "").lower()))
    out = set()
    for r in rows:
        party, stream = _first_word(r["customer"]), (r["shipment_type"] or "").lower()
        if any(party and party == p and k and k in stream for p, k in there.get(invoice[r["job_id"]], [])):
            out.add(r["job_id"])
    return out


def failed(db: Session, tenant_id: str, user, now: datetime | None = None) -> dict:
    """{"count", "jobs", "by_hand"}: jobs the ERP did not take in the last FAILED_DAYS, newest first.

    Which jobs: exactly those the person's Jobs list shows (their Shipment Types / templates -
    jobs._jobs_visible_query), and, when branches are set for them (Job Owners / My work), only those
    branches. Every client of the branch shows. A job whose branch is not known yet is always shown:
    a missing branch can be the very thing that failed. Jobs entered in the ERP by hand since are left out
    and only counted (by_hand)."""
    from sqlalchemy.orm import defer

    from app.api.v1.jobs import _erp_failed_when, _jobs_visible_query
    from app.core.deps import TenantScope
    from app.core.job_owner import _same_branch, clean_rule, facts_many
    from app.core.operator_todo import _HEAVY, _row, _values
    from app.models.job import Job

    since = (now or datetime.now(timezone.utc)) - timedelta(days=FAILED_DAYS)
    when = _erp_failed_when()
    ids = [i for (i,) in _jobs_visible_query(db, TenantScope(tenant_id=tenant_id, is_super_admin=False), user)
           .filter(Job.gk2_status == "failed", when >= since).order_by(when.desc()).limit(500).with_entities(Job.id)]
    # The large columns stay in the database (asked every minute by every open browser), but for the reason.
    jobs = (db.query(Job).filter(Job.id.in_(ids)).order_by(when.desc())
            .options(*[defer(getattr(Job, c)) for c in _HEAVY if hasattr(Job, c) and c != "erp_help"]).all())
    facts = facts_many(db, jobs)
    branches = clean_rule(user.job_owner_rule)["branches"] if user.role == "operator" else []
    if branches:
        jobs = [j for j in jobs if not facts[j.id]["branch"]
                or any(_same_branch(b, facts[j.id]["branch"]) for b in branches)]
    values = _values(db, [j.id for j in jobs])
    out = []
    for j in jobs:
        r = _row(db, j, {}, facts[j.id], values=values.get(j.id, []))
        errors, check_erp = _errors(j)
        at = j.erp_submitted_at or j.erp_failed_at or j.created_at
        out.append({"job_id": j.id, "reference": j.reference, "customer": r["client"], "shipment_type": r["stream"],
                    "branch": r["branch"], "invoice_no": r["invoice_no"], "why": errors[0], "errors": errors[:ERRORS_MAX], "error_count": len(errors), "check_erp": check_erp,
                    "failed_at": (at.replace(tzinfo=at.tzinfo or timezone.utc)).isoformat() if at else None})
    by_hand = _entered_by_hand(db, tenant_id, out)
    out = [r for r in out if r["job_id"] not in by_hand]
    return {"count": len(out), "jobs": out[:FAILED_MAX], "by_hand": len(by_hand)}
