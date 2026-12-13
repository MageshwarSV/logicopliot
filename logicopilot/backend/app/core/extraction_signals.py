"""Super Admin -> Extraction Corrections, the two views beside "Operator edits" (app/core/field_edits.py).

Operator edits only see a field a person corrected in Cargora. A job sent to the ERP without review (Auto ERP
Submission) is never edited in Cargora, so its extraction errors show only here:

  empty    "Empty at extraction" - per field, on how many jobs the AI left it blank, and whether a person filled
           it later. A field blank on (nearly) every job is most likely not printed on the documents at all
           (IGM No, a branch the operator picks): flagged "always_empty" and listed apart.
  erp      "Changed in the ERP" - per field, on how many jobs the team changed what Cargora sent, after it reached
           the ERP: the learning from ERP (sent vs final, erp_corrections) and the checklist comparisons (checklist
           at entry vs the latest checklist). An ERP format difference is not counted; the ERP's own columns
           (nothing Cargora fills) are left out.

Both read the jobs CREATED in the chosen period (Operator edits reads the time of the edit). Read-only.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.field_edits import EXCLUDED_LABELS

ALWAYS_EMPTY = 0.98      # blank on this share of jobs or more: most likely not on the documents
EXAMPLES = 3
MAX_JOB_ROWS = 300


def _jobs_query(db: Session, *, tenant_id=None, group_id=None, since=None, until=None, auto_only=False):
    from app.models.job import Job

    q = db.query(Job.id).filter(Job.status.notin_(("draft", "duplicate")))
    if tenant_id:
        q = q.filter(Job.tenant_id == tenant_id)
    if group_id:
        q = q.filter(Job.group_id == group_id)
    if since:
        q = q.filter(Job.created_at >= since)
    if until:
        q = q.filter(Job.created_at < until)
    if auto_only:
        q = q.filter(Job.auto_erp_submitted.is_(True))
    return q


def _blank(col):
    return func.coalesce(func.trim(col), "") == ""


def templates(db: Session, tenant_id: str | None = None) -> list[dict]:
    """The templates that have jobs (for the Template filter), with their customer."""
    from app.models.job import Job
    from app.models.template_group import TemplateGroup
    from app.models.tenant import Tenant

    q = (db.query(TemplateGroup.id, TemplateGroup.name, Tenant.name, func.count(Job.id))
         .join(Job, Job.group_id == TemplateGroup.id).join(Tenant, Tenant.id == TemplateGroup.tenant_id)
         .group_by(TemplateGroup.id, TemplateGroup.name, Tenant.name))
    if tenant_id:
        q = q.filter(TemplateGroup.tenant_id == tenant_id)
    return [{"id": i, "name": n, "tenant": t, "jobs": c} for i, n, t, c in sorted(q.all(), key=lambda r: (r[2], r[1]))]


def empty_summary(db: Session, *, min_jobs: int = 3, tenant_id=None, group_id=None, since: datetime | None = None,
                  until: datetime | None = None, include_operator_fields: bool = False, auto_only: bool = False) -> dict:
    """Per field: jobs holding it, jobs where the AI left it blank, of those still blank / filled by a person."""
    from app.models.custom_field import CustomField
    from app.models.job import Job, JobFieldValue
    from app.core.field_edits import _names

    jobs = _jobs_query(db, tenant_id=tenant_id, group_id=group_id, since=since, until=until, auto_only=auto_only).subquery()
    ai_blank = _blank(JobFieldValue.extracted_value)
    final_blank = _blank(func.coalesce(JobFieldValue.corrected_value, JobFieldValue.extracted_value))
    rows = (db.query(Job.group_id, Job.tenant_id, JobFieldValue.template_document_id, JobFieldValue.label_name,
                     JobFieldValue.custom_field_id,
                     func.count(func.distinct(JobFieldValue.job_id)),
                     func.count(func.distinct(case((ai_blank, JobFieldValue.job_id)))),
                     func.count(func.distinct(case((ai_blank & final_blank, JobFieldValue.job_id)))),
                     func.count(func.distinct(case((ai_blank & ~final_blank, JobFieldValue.job_id)))),
                     func.sum(case((ai_blank, 1), else_=0)), func.count(JobFieldValue.id))
            .join(Job, Job.id == JobFieldValue.job_id).join(jobs, jobs.c.id == Job.id)
            .group_by(Job.group_id, Job.tenant_id, JobFieldValue.template_document_id, JobFieldValue.label_name,
                      JobFieldValue.custom_field_id)
            .all())
    operator = set()
    if not include_operator_fields:
        ids = {r[4] for r in rows if r[4]}
        operator = {i for (i,) in db.query(CustomField.id).filter(CustomField.id.in_(ids or {""}),
                                                                  CustomField.kind == "hardcoded").all()}
    # one entry per field: a custom field read on several document kinds still counts once per job
    agg: dict[tuple, dict] = {}
    for g, t, td, label, cf, n, empty, still, filled, rows_empty, rows_all in rows:
        if (label or "").strip().lower() in EXCLUDED_LABELS or (cf and cf in operator):
            continue
        a = agg.setdefault((g, td, label), {"tenant": t, "jobs": 0, "empty": 0, "still": 0, "filled": 0,
                                            "rows_empty": 0, "rows": 0})
        a["jobs"] += n
        a["empty"] += empty
        a["still"] += still
        a["filled"] += filled
        a["rows_empty"] += rows_empty or 0
        a["rows"] += rows_all
    keep = {k: a for k, a in agg.items() if a["empty"] >= max(1, min_jobs)}
    groups, tdocs, tenants = _names(db, {k[0] for k in keep if k[0]}, {k[1] for k in keep if k[1]},
                                    {a["tenant"] for a in keep.values() if a["tenant"]})
    out = []
    for (g, td, label), a in keep.items():
        share = a["empty"] / a["jobs"] if a["jobs"] else 0
        out.append({"group_id": g, "template_document_id": td, "label_name": label,
                    "template": groups.get(g) or "(deleted template)", "document": tdocs.get(td) if td else "Computed field",
                    "tenant": tenants.get(a["tenant"]) or "", "jobs_with_field": a["jobs"], "jobs_empty": a["empty"],
                    "empty_rate": round(share * 100, 1), "still_empty": a["still"], "filled_by_person": a["filled"],
                    "lines_empty": a["rows_empty"], "lines": a["rows"],
                    "always_empty": share >= ALWAYS_EMPTY and a["jobs"] >= 5})
    out.sort(key=lambda r: (r["always_empty"], -r["jobs_empty"], -r["empty_rate"], r["label_name"]))
    return {"fields": out, "jobs": _jobs_query(db, tenant_id=tenant_id, group_id=group_id, since=since, until=until,
                                               auto_only=auto_only).count(), "min_jobs": min_jobs}


def empty_jobs(db: Session, *, group_id: str, label_name: str, template_document_id: str | None = None,
               tenant_id=None, since=None, until=None, auto_only=False) -> dict:
    """The jobs where the AI left one field blank: what stands there now."""
    from app.models.job import Job, JobFieldValue

    jobs = _jobs_query(db, tenant_id=tenant_id, group_id=group_id, since=since, until=until, auto_only=auto_only).subquery()
    q = (db.query(Job.id, Job.reference, Job.created_at, Job.auto_erp_submitted, Job.erp_status,
                  JobFieldValue.row_index, JobFieldValue.corrected_value)
         .join(JobFieldValue, JobFieldValue.job_id == Job.id).join(jobs, jobs.c.id == Job.id)
         .filter(JobFieldValue.label_name == label_name, _blank(JobFieldValue.extracted_value),
                 JobFieldValue.template_document_id.is_(None) if not template_document_id
                 else JobFieldValue.template_document_id == template_document_id)
         .order_by(Job.created_at.desc()))
    lines = [{"job_id": i, "job_reference": ref, "created_at": at.isoformat() if at else None, "auto": bool(auto),
              "erp_status": erp or "", "row_index": row, "final_value": (fin or "").strip()}
             for i, ref, at, auto, erp, row, fin in q.limit(MAX_JOB_ROWS).all()]
    return {"lines": lines, "jobs": len({r["job_id"] for r in lines}), "total_lines": q.count()}


def _checklist_changes(db: Session, job_ids: set) -> list[dict]:
    """The checklist comparisons' differences on these jobs, in the learning's shape."""
    from app.core.checklist_read import current
    from app.models.checklist_compare import ChecklistBatchJob

    out = []
    if not job_ids:
        return out
    for r in db.query(ChecklistBatchJob).filter(ChecklistBatchJob.job_id.in_(job_ids)).all():
        if not current(r):
            continue
        for it in (r.diff or {}).get("items") or []:
            if it.get("nature") == "format":
                continue
            out.append({"job_id": r.job_id, "field": it["field"], "sent": it.get("sent") or "",
                        "final": it.get("checklist") or "", "at": r.compared_at, "source": "checklist",
                        "kind": {"missing": "removed"}.get(it["nature"], it["nature"])})
    return out


def erp_summary(db: Session, *, min_jobs: int = 3, tenant_id=None, group_id=None, since: datetime | None = None,
                until: datetime | None = None, auto_only: bool = False) -> dict:
    """Per field: on how many jobs the team changed (or added) what Cargora sent, after it reached the ERP -
    of the jobs whose final ERP values are known (learning from ERP or a checklist comparison)."""
    from app.models.erp_learning import ErpCorrection
    from app.models.job import Job, JobFieldValue
    from app.core.field_edits import _names

    scope = _jobs_query(db, tenant_id=tenant_id, group_id=group_id, since=since, until=until, auto_only=auto_only)
    job_ids = {i for (i,) in scope.all()}
    changes: list[dict] = []
    for c in (db.query(ErpCorrection).filter(ErpCorrection.job_id.in_(job_ids or {""}),
                                             ErpCorrection.nature != "format").all()):
        if "|" in (c.job_field or "") or not c.job_field:
            continue                                   # the ERP's own column - nothing Cargora fills
        changes.append({"job_id": c.job_id, "field": c.job_field, "sent": c.sent_value or "", "final": c.final_value or "",
                        "at": c.created_at, "source": "erp", "kind": c.kind})
    learned_erp = {i for (i,) in db.query(ErpCorrection.job_id).filter(ErpCorrection.job_id.in_(job_ids or {""})).distinct().all()}
    checklist = _checklist_changes(db, job_ids)
    learned = learned_erp | {c["job_id"] for c in checklist}
    changes += checklist
    info = {j: (g, t, ref) for j, g, t, ref in db.query(Job.id, Job.group_id, Job.tenant_id, Job.reference)
            .filter(Job.id.in_(learned or {""})).all()}
    learned_by_group: dict[str, int] = defaultdict(int)
    for j in learned:
        if j in info:
            learned_by_group[info[j][0]] += 1

    agg: dict[tuple, dict] = {}
    for c in changes:
        if c["job_id"] not in info or (c["field"] or "").strip().lower() in EXCLUDED_LABELS:
            continue
        g, t, ref = info[c["job_id"]]
        a = agg.setdefault((g, c["field"]), {"tenant": t, "changed": set(), "added": set(), "removed": set(),
                                             "sources": set(), "examples": [], "last": None})
        a.setdefault(c["kind"], set()).add(c["job_id"])
        a["sources"].add(c["source"])
        if c["kind"] != "removed" and len(a["examples"]) < EXAMPLES and \
                all((x["sent"], x["final"]) != (c["sent"], c["final"]) for x in a["examples"]):
            a["examples"].append({"job_reference": ref, "sent": c["sent"], "final": c["final"], "source": c["source"]})
        if c["at"] and (a["last"] is None or c["at"] > a["last"]):
            a["last"] = c["at"]
    keep = {k: a for k, a in agg.items() if len(a["changed"] | a["added"]) >= max(1, min_jobs)}
    # the document a field is read from, so Fix can open its prompt: where most of its values come from
    tdoc_of: dict[tuple, str | None] = {}
    if keep:
        counts = (db.query(Job.group_id, JobFieldValue.label_name, JobFieldValue.template_document_id, func.count())
                  .join(Job, Job.id == JobFieldValue.job_id)
                  .filter(Job.group_id.in_({k[0] for k in keep}), JobFieldValue.label_name.in_({k[1] for k in keep}),
                          Job.id.in_(job_ids or {""}))
                  .group_by(Job.group_id, JobFieldValue.label_name, JobFieldValue.template_document_id).all())
        best: dict[tuple, int] = {}
        for g, label, td, n in counts:
            if n > best.get((g, label), -1):
                best[(g, label)], tdoc_of[(g, label)] = n, td
    groups, tdocs, tenants = _names(db, {k[0] for k in keep if k[0]}, {v for v in tdoc_of.values() if v},
                                    {a["tenant"] for a in keep.values() if a["tenant"]})
    out = []
    for (g, field), a in keep.items():
        td = tdoc_of.get((g, field))
        jobs = len(a["changed"] | a["added"])
        base = learned_by_group.get(g) or 0
        out.append({"group_id": g, "template_document_id": td, "label_name": field,
                    "template": groups.get(g) or "(deleted template)",
                    "document": (tdocs.get(td) if td else "Computed field") if (g, field) in tdoc_of else "Not read by Cargora",
                    "in_template": (g, field) in tdoc_of,
                    "tenant": tenants.get(a["tenant"]) or "", "jobs_changed": jobs, "jobs_learned": base,
                    "change_rate": round(jobs / base * 100, 1) if base else None,
                    "changed": len(a["changed"]), "added": len(a["added"]), "removed": len(a["removed"]),
                    "sources": sorted(a["sources"]), "examples": a["examples"],
                    "last_seen": a["last"].isoformat() if a["last"] else None})
    out.sort(key=lambda r: (-r["jobs_changed"], r["label_name"]))
    return {"fields": out, "jobs": len(job_ids), "jobs_learned": len(learned), "min_jobs": min_jobs}
