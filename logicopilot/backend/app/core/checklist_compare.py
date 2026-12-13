"""Acquire skills from checklist comparison - the work behind app/api/v1/checklist_compare.py.

Manual by design (4S, 10 Dec 2026): a person picks the jobs, downloads the latest checklist of each from
Live IMPEX and uploads them; nothing here runs by itself.

  candidates()     the jobs that can be compared: a shipment type's jobs that reached the ERP (they have an
                   ERP job number), narrowed by client, branch and dates.
  saved_checklist  "Before": the checklist PDF Get checklist saved with the job's ERP files (job actions,
                   app/core/job_actions.py). A job without one is compared against what Cargora sent.
  match_job_no     which selected job an uploaded checklist belongs to: the ERP job number printed on it
                   (MAA/AI/37515/26-27), compared without spaces or punctuation; else its file name.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings

MAX_CANDIDATES = 500
BRANCH_SCAN = 400          # newest jobs of a shipment type looked at for its branches


def erp_job_no(job) -> str:
    cap = job.erp_captured if isinstance(job.erp_captured, dict) else {}
    no = cap.get("ERP_Job_No")
    no = no.get("value") if isinstance(no, dict) else no
    return str(no or "").strip()


def saved_checklist(job) -> str | None:
    """The file name (under the job's ERP files) of the checklist PDF saved for this job at entry, or None."""
    cap = job.erp_captured if isinstance(job.erp_captured, dict) else {}
    found = []
    for key, item in cap.items():
        # never a LATEST checklist the comparison downloaded later (app/core/checklist_latest.py)
        if not isinstance(item, dict) or str(key).startswith("Latest checklist"):
            continue
        f = str(item.get("file") or "")
        if f.startswith("latest_checklist/"):
            continue
        if f.lower().endswith(".pdf") and ("checklist" in f.lower() or "checklist" in str(key).lower()):
            found.append(f)
    return found[-1] if found else None


def _entry_at(job) -> str | None:
    """When the checklist at entry was saved (ISO), or None when the job has none on disk."""
    from datetime import datetime as _dt

    name = saved_checklist(job)
    if not name or ".." in name.split("/"):
        return None
    p = captured_path(job, name)
    return _dt.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat() if p.exists() else None


def captured_path(job, file_name: str) -> Path:
    return Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id / file_name


def _squash(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def match_job_no(text: str, file_name: str, job_nos: dict[str, str]) -> str | None:
    """The key of `job_nos` ({key: ERP job number}) whose number is printed in `text` (or, failing that,
    in the file name). Longest number first, so MAA/AI/3751 never wins over MAA/AI/37515."""
    hay, name = _squash(text), _squash(file_name)
    order = sorted(((k, _squash(v)) for k, v in job_nos.items() if _squash(v)), key=lambda kv: -len(kv[1]))
    for where in (hay, name):
        for key, no in order:
            if len(no) >= 6 and no in where:
                return key
    return None


def pdf_text(path: Path, max_pages: int = 8) -> str:
    import fitz  # PyMuPDF

    with fitz.open(path) as doc:
        return "\n".join(doc[i].get_text() for i in range(min(len(doc), max_pages)))


def upload_dir(batch_id: str) -> Path:
    d = Path(get_settings().uploads_dir) / "checklist_compare" / batch_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _range(d1: date | None, d2: date | None):
    lo = datetime.combine(d1, time.min, tzinfo=timezone.utc) if d1 else None
    hi = datetime.combine(d2, time.max, tzinfo=timezone.utc) if d2 else None
    return lo, hi


def candidates(db: Session, tenant_id: str, stream: str, *, client: str = "", branch: str = "",
               date_from: date | None = None, date_to: date | None = None) -> list[dict]:
    """The shipment type's jobs that are in the ERP, newest first, with their client, branch and whether a
    checklist was saved at submission."""
    from app.core.job_owner import job_branch
    from app.core.skill_party import client_key, job_values, party_from, stream_groups
    from app.models.job import Job

    gids = [g.id for g in stream_groups(db, tenant_id, stream)]
    if not gids:
        return []
    q = db.query(Job).filter(Job.tenant_id == tenant_id, Job.group_id.in_(gids), Job.erp_captured.isnot(None))
    lo, hi = _range(date_from, date_to)
    if lo:
        q = q.filter(Job.created_at >= lo)
    if hi:
        q = q.filter(Job.created_at <= hi)
    jobs = [j for j in q.order_by(Job.created_at.desc()).limit(MAX_CANDIDATES * 4).all() if erp_job_no(j)]
    vals = job_values(db, [j.id for j in jobs], stream)
    want_client, want_branch = client_key(client), branch.strip().upper()
    out = []
    for j in jobs:
        party = party_from(vals.get(j.id, {}), stream)
        if want_client and client_key(party) != want_client:
            continue
        br = job_branch(db, j)
        if want_branch and br.strip().upper() != want_branch:
            continue
        out.append({"job_id": j.id, "reference": j.reference, "erp_job_no": erp_job_no(j), "client": party,
                    "branch": br, "created_at": j.created_at.isoformat() if j.created_at else None,
                    "status": j.status, "has_checklist": _entry_at(j) is not None, "checklist_at": _entry_at(j)})
        if len(out) >= MAX_CANDIDATES:
            break
    return out


def branches(db: Session, tenant_id: str, stream: str) -> list[str]:
    """The branches seen on the shipment type's recent ERP jobs."""
    from app.core.job_owner import job_branch
    from app.core.skill_party import stream_groups
    from app.models.job import Job

    gids = [g.id for g in stream_groups(db, tenant_id, stream)]
    if not gids:
        return []
    seen: dict[str, int] = {}
    for j in (db.query(Job).filter(Job.tenant_id == tenant_id, Job.group_id.in_(gids), Job.erp_captured.isnot(None))
              .order_by(Job.created_at.desc()).limit(BRANCH_SCAN).all()):
        br = job_branch(db, j).strip()
        if br:
            seen[br] = seen.get(br, 0) + 1
    return [b for b, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))]
