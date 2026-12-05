"""Who a job is for, as skills see it (2026-12-05) - the "client" a skill can be limited to.

An IMPORT job's client is its importer (the consignee). An EXPORT job's client is its exporter:
its consignee is the buyer abroad (the same rule as the Jobs list's Importer/Exporter column,
app/api/v1/jobs.py _EXPORTER_LABELS). The template's mode (stream) decides which.

Used by: My Skills' teach flow (streams with their job counts, the clients of a stream to pick
from), skill_apply.skills_for_job (does a client skill cover this job) and skill_library.test_rule."""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.erp_learning import PARTY_LABELS

IMPORT_LABELS = tuple(PARTY_LABELS)
EXPORT_LABELS = ("ERP Exporter Name", "Exporter Full Name", "Exporter Name", "Name of Exporter")
SCAN_JOBS = 3000            # newest jobs looked at for a stream's clients


def is_export(stream: str | None) -> bool:
    return "export" in (stream or "").lower()


def labels_for(stream: str | None) -> tuple[str, ...]:
    return EXPORT_LABELS if is_export(stream) else IMPORT_LABELS


def party_from(values: dict[str, str], stream: str | None) -> str:
    """The client's name from a job's job-level values {label: value} (labels matched without case)."""
    low = {(k or "").strip().lower(): (v or "").strip() for k, v in values.items()}
    for lbl in labels_for(stream):
        if low.get(lbl.lower()):
            return low[lbl.lower()][:255]
    return ""


def job_values(db: Session, job_ids: list[str], stream: str | None, extra: tuple[str, ...] = ()) -> dict[str, dict[str, str]]:
    """job_id -> {label: value} for the client labels (and `extra` labels), job-level values only."""
    from app.models.job import JobFieldValue

    want = {x.lower() for x in labels_for(stream)} | {x.lower() for x in extra}
    out: dict[str, dict[str, str]] = {}
    for i in range(0, len(job_ids), 500):
        for fv in (db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(job_ids[i:i + 500]),
                                                  JobFieldValue.row_index.is_(None),
                                                  func.lower(JobFieldValue.label_name).in_(want)).all()):
            out.setdefault(fv.job_id, {})[fv.label_name] = fv.value or ""
    return out


def job_party(db: Session, job, stream: str | None) -> str:
    return party_from(job_values(db, [job.id], stream).get(job.id, {}), stream)


def stream_groups(db: Session, tenant_id: str, stream: str) -> list:
    from app.models.template_group import TemplateGroup

    return [g for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all()
            if (g.mode or "").strip().lower() == (stream or "").strip().lower()]


def streams(db: Session, tenant_id: str) -> list[dict]:
    """The company's streams (its templates' modes), busiest first: [{stream, jobs, templates}]."""
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    groups = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all()
    per_group = dict(db.query(Job.group_id, func.count(Job.id)).filter(Job.tenant_id == tenant_id)
                     .group_by(Job.group_id).all())
    out: dict[str, dict] = {}
    for g in groups:
        name = (g.mode or "").strip()
        if not name:
            continue
        x = out.setdefault(name.lower(), {"stream": name, "jobs": 0, "templates": 0})
        x["jobs"] += int(per_group.get(g.id, 0))
        x["templates"] += 1
    return sorted(out.values(), key=lambda x: (-x["jobs"], x["stream"]))


_LEGAL = {"PRIVATE", "LIMITED", "LLP", "COMPANY", "INCORPORATED", "CORPORATION", "PLC", "GMBH", "AND"}


def client_key(name: str | None) -> str:
    """One key for every spelling of a client (6 Dec 2026: FLEXTRONICS ... (INDIA) PRIVATELIMITED,
    (I) PVT LTD. and INDIA PRIV LIMITED were three clients): norm_company, then "(I)" = INDIA, glued
    PRIVATELIMITED split, and the legal words (Private, Limited, LLP, Company...) left out. For
    grouping clients and matching a client skill only - ERP name matching keeps norm_company."""
    from app.core.auto_erp_match import norm_company

    s = norm_company(name).replace("PRIVATELIMITED", "PRIVATE LIMITED").replace("PVTLTD", "PRIVATE LIMITED")
    words = ["INDIA" if w == "I" else w for w in s.split()]
    return " ".join(w for w in words if w not in _LEGAL)


def clients(db: Session, tenant_id: str, stream: str, q: str = "", limit: int = 30) -> list[dict]:
    """The clients on the company's jobs of one stream, most jobs first: [{name, jobs}]. Names that
    differ only in spelling (Pvt / Private, (I) / India, dots) count as one (client_key), shown in
    their most common form."""
    from app.models.job import Job

    gids = [g.id for g in stream_groups(db, tenant_id, stream)]
    if not gids:
        return []
    ids = [j for (j,) in db.query(Job.id).filter(Job.tenant_id == tenant_id, Job.group_id.in_(gids))
           .order_by(Job.created_at.desc()).limit(SCAN_JOBS).all()]
    vals = job_values(db, ids, stream)
    seen: dict[str, dict] = {}
    for jid in ids:
        name = party_from(vals.get(jid, {}), stream)
        key = client_key(name)
        if not key:
            continue
        x = seen.setdefault(key, {"jobs": 0, "forms": {}})
        x["jobs"] += 1
        x["forms"][name] = x["forms"].get(name, 0) + 1
    words = [w for w in client_key(q).split() if w]
    rows = []
    for key, x in seen.items():
        if words and not all(w in key for w in words):
            continue
        name = max(x["forms"].items(), key=lambda kv: (kv[1], len(kv[0])))[0]
        rows.append({"name": name, "jobs": x["jobs"]})
    rows.sort(key=lambda r: (-r["jobs"], r["name"]))
    return rows[:limit]
