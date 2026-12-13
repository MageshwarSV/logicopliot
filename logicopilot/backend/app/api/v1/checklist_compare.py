"""Acquire skills from checklist comparison (Dec 2026, 4S) - manual. Part A: pick jobs, upload the latest
Live IMPEX checklists, match each to its job. (Comparison, suggestions and review follow.)

Open to the company's Tenant Admin, Manager and Operators once the SaaS Admin has switched Skills from
Checklists on for the company (Tenant.checklist_skills_enabled, Skill Studio > Customer access) - its own
switch, separate from the Skills page. The suggestions it makes become skills through the normal Skills flow.

  GET    /checklist-compare/options?stream=          shipment types; for one: its clients and branches
  GET    /checklist-compare/jobs?stream=&client=&branch=&date_from=&date_to=
                                                     jobs in the ERP that can be compared
  POST   /checklist-compare/batches                  a new comparison of the selected jobs
  GET    /checklist-compare/batches                  the company's comparisons
  GET    /checklist-compare/batches/{id}             one comparison: its jobs, their Before / After
  DELETE /checklist-compare/batches/{id}
  POST   /checklist-compare/batches/{id}/uploads     the latest checklists (several PDFs at once);
                                                     each is matched by the ERP job number on it
  PUT    /checklist-compare/batches/{id}/uploads/{upload_id}   match by hand (batch_job_id, or null)
  DELETE /checklist-compare/batches/{id}/uploads/{upload_id}
  GET    /checklist-compare/batches/{id}/uploads/{upload_id}/file     the uploaded PDF
  GET    /checklist-compare/batches/{id}/jobs/{batch_job_id}/before   the checklist saved at submission
  POST   /checklist-compare/batches/{id}/download    the robot downloads the latest checklists (all, or the
                                                     rows given - Retry); app/core/checklist_latest.py
  GET    /checklist-compare/batches/{id}/jobs/{batch_job_id}/latest   the latest checklist the robot downloaded
  POST   /checklist-compare/batches/{id}/compare     step 3: compare each job's checklist at entry with its
                                                     latest checklist, PDF against PDF (all ready jobs, or the rows given);
                                                     runs in the background - app/core/checklist_read.py
  GET    /checklist-compare/batches/{id}/suggestions step 4: suggested skills from the compared jobs
  POST   /checklist-compare/batches/{id}/suggestions/{sid}/draft   make one a DRAFT skill of the company
                                                     (tested and approved in Skills) - app/core/checklist_suggest.py
"""
from __future__ import annotations

import re
import uuid
from datetime import date
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import checklist_compare as core
from app.core.config import get_settings
from app.core.deps import get_db, require_role
from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob, ChecklistUpload
from app.models.job import Job
from app.models.tenant import Tenant
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN, User

router = APIRouter(prefix="/checklist-compare", tags=["checklist comparison"])
_user = require_role(TENANT_ADMIN, MANAGER, OPERATOR)
MAX_UPLOAD_MB = 25


def _tenant(db: Session, user: User) -> Tenant:
    t = db.get(Tenant, user.tenant_id) if user.tenant_id else None
    if t is None:
        raise HTTPException(status_code=403, detail="No company")
    if not t.checklist_skills_enabled:
        raise HTTPException(status_code=403, detail="Skills from Checklists is not switched on for your company yet - ask the Cargora team.")
    return t


def _name(user: User) -> str:
    return (user.full_name or user.email or "")[:255]


def _batch(db: Session, t: Tenant, batch_id: str) -> ChecklistBatch:
    b = db.get(ChecklistBatch, batch_id)
    if b is None or b.tenant_id != t.id:
        raise HTTPException(status_code=404, detail="Comparison not found")
    return b


@router.get("/options")
def options(stream: str = "", db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    from app.core.skill_party import clients, streams

    t = _tenant(db, user)
    out: dict = {"streams": [s["stream"] for s in streams(db, t.id)]}
    if stream:
        out["clients"] = [c["name"] for c in clients(db, t.id, stream, limit=300)]
        out["branches"] = core.branches(db, t.id, stream)
    return out


@router.get("/jobs")
def jobs(stream: str, client: str = "", branch: str = "", date_from: date | None = None, date_to: date | None = None,
         db: Session = Depends(get_db), user: User = Depends(_user)) -> list[dict]:
    t = _tenant(db, user)
    return core.candidates(db, t.id, stream, client=client, branch=branch, date_from=date_from, date_to=date_to)


class BatchIn(BaseModel):
    stream: str
    client: str = ""
    branch: str = ""
    date_from: date | None = None
    date_to: date | None = None
    job_ids: list[str] = Field(min_length=1, max_length=core.MAX_CANDIDATES)
    name: str = ""


def _upload_out(u: ChecklistUpload) -> dict:
    return {"id": u.id, "file_name": u.file_name, "erp_job_no": u.erp_job_no, "batch_job_id": u.batch_job_id,
            "matched_by": u.matched_by, "uploaded_by": u.uploaded_by_name,
            "uploaded_at": u.created_at.isoformat() if u.created_at else None}


def _batch_out(db: Session, b: ChecklistBatch, full: bool = False) -> dict:
    from app.core import checklist_read

    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    states = ["done" if checklist_read.current(r) else (r.diff or {}).get("state") if isinstance(r.diff, dict) else None for r in rows]
    out = {"id": b.id, "name": b.name, "stream": b.stream, "client": b.client, "branch": b.branch,
           "date_from": b.date_from.isoformat() if b.date_from else None,
           "date_to": b.date_to.isoformat() if b.date_to else None, "status": b.status,
           "created_by": b.created_by_name, "created_at": b.created_at.isoformat() if b.created_at else None,
           "jobs": len(rows), "uploaded": sum(1 for r in rows if r.upload_id),
           # the "After" side: downloaded by the robot, or uploaded by hand
           "downloaded": sum(1 for r in rows if r.latest_status == "done"),
           "download_waiting": sum(1 for r in rows if r.latest_status in ("waiting", "running")),
           "download_failed": sum(1 for r in rows if r.latest_status == "failed"),
           "ready": sum(1 for r in rows if r.upload_id or r.latest_status == "done"),
           # step 3: compared (done), comparing now, could not be compared
           "compared": states.count("done"), "compare_failed": states.count("failed"),
           "comparing": sum(1 for r in rows if checklist_read.is_running(r))}
    if not full:
        return out
    uploads = {u.id: u for u in db.query(ChecklistUpload).filter(ChecklistUpload.batch_id == b.id).all()}
    jobs_by = {j.id: j for j in db.query(Job).filter(Job.id.in_([r.job_id for r in rows])).all()} if rows else {}
    refs = {k: j.reference for k, j in jobs_by.items()}
    out["job_rows"] = sorted(({
        "id": r.id, "job_id": r.job_id, "reference": refs.get(r.job_id, ""), "erp_job_no": r.erp_job_no,
        "before_source": r.before_source, "before_file": r.before_file,
        # when the checklist at entry was saved (the robot saves it right after it creates the job)
        "before_at": checklist_read.file_time(core.captured_path(jobs_by.get(r.job_id), r.before_file))
        if r.before_file and jobs_by.get(r.job_id) is not None and ".." not in r.before_file.split("/") else None,
        "after": _upload_out(uploads[r.upload_id]) if r.upload_id in uploads else None,
        "compared_at": r.compared_at.isoformat() if r.compared_at else None,
        "compare": _compare_out(r),
        "latest": {"status": r.latest_status or "", "reason": r.latest_reason, "file": r.latest_file,
                   "at": r.latest_at.isoformat() if r.latest_at else None, "tries": r.latest_tries or 0,
                   "queued_at": r.latest_queued_at.isoformat() if r.latest_queued_at else None},
    } for r in rows), key=lambda x: x["erp_job_no"])
    # where each waiting job stands in the company's checklist queue (1 = next)
    from app.core.checklist_latest import waiting_count

    order = [x.id for x in db.query(ChecklistBatchJob).join(ChecklistBatch, ChecklistBatch.id == ChecklistBatchJob.batch_id)
             .filter(ChecklistBatch.tenant_id == b.tenant_id, ChecklistBatchJob.latest_status == "waiting")
             .order_by(ChecklistBatchJob.latest_queued_at).all()]
    for row in out["job_rows"]:
        row["latest"]["position"] = order.index(row["id"]) + 1 if row["id"] in order else None
    t = db.get(Tenant, b.tenant_id)
    out["download"] = {"script_ready": bool(t and t.checklist_latest_script_id),
                       "queue": waiting_count(db, b.tenant_id)}
    out["waiting"] = [_upload_out(u) for u in uploads.values() if not u.batch_job_id]
    out["by_field"] = checklist_read.by_field(rows)
    return out


def _compare_out(r: ChecklistBatchJob) -> dict:
    from app.core import checklist_read

    d = r.diff if isinstance(r.diff, dict) else {}
    state = d.get("state") or ""
    if state == "running" and not checklist_read.is_running(r):
        state = "failed"                         # cut off (a restart) - may be compared again
    if state == "done" and not checklist_read.current(r):
        state = ""                               # made the older way (against an Excel): compare again
    return {"state": state, "error": r.compare_error if state == "failed" else None,
            "at": r.compared_at.isoformat() if r.compared_at else None,
            "counts": d.get("counts") or {}, "fields_read": d.get("fields_read") or 0,
            "same": bool(d.get("same")) if state == "done" else False,     # the two checklists print the same
            "entry_at": (r.before_data or {}).get("file_at") if state == "done" and isinstance(r.before_data, dict) else None,
            "items": (d.get("items") or []) if state == "done" else [],
            "other": (d.get("other") or []) if state == "done" else [],
            "pages": (d.get("pages") or {}) if state == "done" else {}}


@router.post("/batches")
def create_batch(payload: BatchIn, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    """A comparison of the selected jobs: each job's checklist saved when it was created in the ERP against its
    latest checklist. Jobs without a checklist at entry are left out."""
    t = _tenant(db, user)
    picked = db.query(Job).filter(Job.tenant_id == t.id, Job.id.in_(payload.job_ids)).all()
    picked = [j for j in picked if core.erp_job_no(j)]
    if not picked:
        raise HTTPException(status_code=400, detail="None of the selected jobs is in the ERP yet.")
    # the comparison is checklist at entry against the latest checklist: a job without the first cannot be compared
    picked = [j for j in picked if core.saved_checklist(j) and core.captured_path(j, core.saved_checklist(j)).exists()]
    if not picked:
        raise HTTPException(status_code=400, detail="None of the selected jobs has a checklist saved when it was created in the ERP - they cannot be compared.")
    name = payload.name.strip() or f"{payload.stream}{' · ' + payload.client if payload.client else ''}{' · ' + payload.branch if payload.branch else ''}"
    b = ChecklistBatch(tenant_id=t.id, name=name[:255], stream=payload.stream[:50], client=payload.client[:255],
                       branch=payload.branch[:100], date_from=payload.date_from, date_to=payload.date_to,
                       created_by_id=user.id, created_by_name=_name(user))
    db.add(b)
    db.flush()
    for j in picked:
        saved = core.saved_checklist(j)
        if saved and not core.captured_path(j, saved).exists():
            saved = None
        db.add(ChecklistBatchJob(batch_id=b.id, job_id=j.id, erp_job_no=core.erp_job_no(j)[:100],
                                 before_source="checklist" if saved else "sent", before_file=saved))
    db.commit()
    return _batch_out(db, b, full=True)


@router.get("/batches")
def list_batches(db: Session = Depends(get_db), user: User = Depends(_user)) -> list[dict]:
    t = _tenant(db, user)
    return [_batch_out(db, b) for b in db.query(ChecklistBatch).filter(ChecklistBatch.tenant_id == t.id)
            .order_by(ChecklistBatch.created_at.desc()).limit(200).all()]


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    t = _tenant(db, user)
    return _batch_out(db, _batch(db, t, batch_id), full=True)


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: str, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    for u in db.query(ChecklistUpload).filter(ChecklistUpload.batch_id == b.id).all():
        (Path(get_settings().uploads_dir) / u.path).unlink(missing_ok=True)
    db.query(ChecklistUpload).filter(ChecklistUpload.batch_id == b.id).delete()
    db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).delete()
    db.delete(b)
    db.commit()
    return {"deleted": True}


def _attach(db: Session, rows: list[ChecklistBatchJob], u: ChecklistUpload, bj_id: str | None, how: str) -> None:
    """Point the upload at a job (or at none); the job's earlier upload, if another, waits again."""
    for r in rows:
        if r.upload_id == u.id:
            r.upload_id, r.compared_at, r.after_data, r.diff = None, None, None, None
    if bj_id:
        target = next((r for r in rows if r.id == bj_id), None)
        if target is None:
            raise HTTPException(status_code=400, detail="That job is not in this comparison.")
        if target.upload_id and target.upload_id != u.id:
            old = db.get(ChecklistUpload, target.upload_id)
            if old is not None:
                old.batch_job_id, old.matched_by = None, ""
        target.upload_id, target.compared_at, target.after_data, target.diff = u.id, None, None, None
    u.batch_job_id, u.matched_by = bj_id, (how if bj_id else "")


@router.post("/batches/{batch_id}/uploads")
async def upload(batch_id: str, files: list[UploadFile] = File(...), db: Session = Depends(get_db),
                 user: User = Depends(_user)) -> dict:
    """The latest Live IMPEX checklists, several at once. Each is matched to its job by the ERP job number
    printed on it; one that cannot be matched waits to be matched by hand."""
    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    job_nos = {r.id: r.erp_job_no for r in rows}
    folder = core.upload_dir(b.id)
    out = []
    for f in files:
        data = await f.read()
        name = Path(f.filename or "checklist.pdf").name[:200]
        if not name.lower().endswith(".pdf") or not data.startswith(b"%PDF"):
            out.append({"file_name": name, "error": "Not a PDF - download the checklist from Live IMPEX as PDF."})
            continue
        if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
            out.append({"file_name": name, "error": f"Larger than {MAX_UPLOAD_MB} MB."})
            continue
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
        path = folder / f"{uuid.uuid4().hex[:8]}_{safe}"
        path.write_bytes(data)
        try:
            text = core.pdf_text(path)
        except Exception:  # noqa: BLE001 - an unreadable PDF waits for a match by hand
            text = ""
        key = core.match_job_no(text, name, job_nos)
        u = ChecklistUpload(batch_id=b.id, file_name=name, path=str(path.relative_to(get_settings().uploads_dir)),
                            erp_job_no=job_nos.get(key, "") if key else "", uploaded_by_name=_name(user))
        db.add(u)
        db.flush()
        if key:
            _attach(db, rows, u, key, "auto")
        out.append({"file_name": name, "matched": job_nos.get(key) if key else None})
    db.commit()
    return {"files": out, "batch": _batch_out(db, b, full=True)}


class MatchIn(BaseModel):
    batch_job_id: str | None = None


@router.put("/batches/{batch_id}/uploads/{upload_id}")
def match(batch_id: str, upload_id: str, payload: MatchIn, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    u = db.get(ChecklistUpload, upload_id)
    if u is None or u.batch_id != b.id:
        raise HTTPException(status_code=404, detail="Upload not found")
    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    _attach(db, rows, u, payload.batch_job_id, "hand")
    db.commit()
    return _batch_out(db, b, full=True)


@router.delete("/batches/{batch_id}/uploads/{upload_id}")
def delete_upload(batch_id: str, upload_id: str, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    u = db.get(ChecklistUpload, upload_id)
    if u is None or u.batch_id != b.id:
        raise HTTPException(status_code=404, detail="Upload not found")
    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    _attach(db, rows, u, None, "")
    (Path(get_settings().uploads_dir) / u.path).unlink(missing_ok=True)
    db.delete(u)
    db.commit()
    return _batch_out(db, b, full=True)


@router.get("/batches/{batch_id}/uploads/{upload_id}/file")
def upload_file(batch_id: str, upload_id: str, db: Session = Depends(get_db), user: User = Depends(_user)):
    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    u = db.get(ChecklistUpload, upload_id)
    if u is None or u.batch_id != b.id:
        raise HTTPException(status_code=404, detail="Upload not found")
    path = Path(get_settings().uploads_dir) / u.path
    if not path.exists():
        raise HTTPException(status_code=404, detail="File missing")
    return FileResponse(path, media_type="application/pdf", filename=u.file_name, content_disposition_type="inline")


@router.get("/batches/{batch_id}/jobs/{batch_job_id}/before")
def before_file(batch_id: str, batch_job_id: str, db: Session = Depends(get_db), user: User = Depends(_user)):
    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    r = db.get(ChecklistBatchJob, batch_job_id)
    if r is None or r.batch_id != b.id or not r.before_file:
        raise HTTPException(status_code=404, detail="No checklist was saved for this job at submission")
    job = db.get(Job, r.job_id)
    path = core.captured_path(job, r.before_file)
    if job is None or ".." in r.before_file.split("/") or not path.exists():
        raise HTTPException(status_code=404, detail="File missing")
    return FileResponse(path, media_type="application/pdf", filename=Path(r.before_file).name,
                        content_disposition_type="inline")


class DownloadIn(BaseModel):
    batch_job_ids: list[str] | None = None      # None = every job of the comparison without a downloaded checklist


@router.post("/batches/{batch_id}/download")
def download(batch_id: str, payload: DownloadIn | None = None, db: Session = Depends(get_db),
             user: User = Depends(_user)) -> dict:
    """Queue the robot download of the latest Live IMPEX checklists: every job of the comparison that has none
    yet (or failed), or the rows given (Retry - also re-downloads a done one). ERP entry always goes first: the
    queue runs on the branch logins only while they are idle (app/core/checklist_latest.py)."""
    from app.core import checklist_latest

    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    if not t.checklist_latest_script_id:
        raise HTTPException(status_code=400, detail="The latest checklist download is not set up for your company yet - ask the Cargora team.")
    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    ids = payload.batch_job_ids if payload and payload.batch_job_ids is not None else None
    pick = [r for r in rows if r.id in set(ids)] if ids is not None else [r for r in rows if r.latest_status != "done"]
    checklist_latest.queue(db, pick)
    return _batch_out(db, b, full=True)


@router.get("/batches/{batch_id}/jobs/{batch_job_id}/latest")
def latest_file(batch_id: str, batch_job_id: str, db: Session = Depends(get_db), user: User = Depends(_user)):
    from app.core.checklist_latest import latest_path

    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    r = db.get(ChecklistBatchJob, batch_job_id)
    if r is None or r.batch_id != b.id or not r.latest_file or ".." in r.latest_file.split("/"):
        raise HTTPException(status_code=404, detail="No latest checklist was downloaded for this job")
    path = latest_path(r.job_id, r.latest_file)
    if not path.exists():
        raise HTTPException(status_code=404, detail="File missing")
    return FileResponse(path, media_type="application/pdf", filename=Path(r.latest_file).name,
                        content_disposition_type="inline")


class CompareIn(BaseModel):
    batch_job_ids: list[str] | None = None      # None = every job with a latest checklist not being compared now


@router.post("/batches/{batch_id}/compare")
def compare(batch_id: str, background: BackgroundTasks, payload: CompareIn | None = None,
            db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    """Step 3: each job's checklist at entry against its latest checklist - one AI call reads both PDFs into the
    template's fields. Runs in the background (about half a minute a job); the page shows each job as it finishes.
    Comparing again replaces the earlier result. The Excel sheet is never read here."""
    from datetime import datetime, timezone

    from app.core import checklist_read

    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    ids = set(payload.batch_job_ids) if payload and payload.batch_job_ids is not None else None
    pick = [r for r in rows if (ids is None or r.id in ids) and (r.upload_id or r.latest_status == "done")
            and not checklist_read.is_running(r)]
    if not pick:
        raise HTTPException(status_code=400, detail="No job is ready to compare - each needs its latest checklist first.")
    now = datetime.now(timezone.utc).isoformat()
    for r in pick:
        r.diff, r.compare_error = {"state": "running", "started": now}, None
    db.commit()
    background.add_task(checklist_read.run_batch, b.id, [r.id for r in pick])
    return _batch_out(db, b, full=True)


@router.get("/batches/{batch_id}/suggestions")
def suggestions(batch_id: str, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    """Step 4: what the compared jobs suggest - skills to make, ones held (one shipment), ones that can never
    be a skill, and changes a person has to teach by hand."""
    from app.core import checklist_suggest

    t = _tenant(db, user)
    out = checklist_suggest.suggestions(db, _batch(db, t, batch_id))
    out["skills_on"] = bool(t.skills_customer_access)
    for k in ("suggested", "held", "never"):
        for s in out[k]:
            s.pop("job_ids", None)
    return out


@router.post("/batches/{batch_id}/suggestions/{suggestion_id}/draft")
def make_draft(batch_id: str, suggestion_id: str, db: Session = Depends(get_db), user: User = Depends(_user)) -> dict:
    """Make a suggestion a DRAFT skill of the company. Nothing changes on any job: the draft is tested, sent to the
    Tenant Admin and approved by the Cargora team in Skills, like any skill the team teaches."""
    from app.core import checklist_suggest

    t = _tenant(db, user)
    b = _batch(db, t, batch_id)
    try:
        res = checklist_suggest.make_draft(db, b, suggestion_id, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**res, "suggestions": suggestions(batch_id, db, user)}
