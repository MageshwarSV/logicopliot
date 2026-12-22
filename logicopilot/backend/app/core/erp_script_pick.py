"""Which ERP script runs for a job.

Almost always there is one: a template is linked to a single script, and that is the answer -
exactly as it has been. One template is linked to TWO, and then the job itself decides.

4S's pharma exports (Dec 2026) are read on ONE template, "Sea/Air Export Pharma": the paperwork
and the fields are the same whichever way the goods travel - only the customer is different.
But a sea shipping bill and an air shipping bill are filed through different SOFTLINK screens,
so the template is linked to both scripts and the one that runs is chosen by how this shipment
actually moves: the job's own `Transport Mode Code`, read off the invoice's port of loading
(S = sea, A = air). On 45 days of real export jobs that field read S on 215 sea jobs and A on
all 22 air jobs.

A script is "for air" or "for sea" by the templates it serves: the script linked to a template
whose mode is Air Export is the air one. Nothing new is configured anywhere.

When a template has ONE script that script always answers, exactly as before. When it has two
and the job does not say which way the goods move, there is no answer: the job waits for a
person rather than being filed the wrong way round.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

# What Transport Mode Code says, and the shipment modes that match it.
_BY_CODE = {"A": "air", "S": "sea"}


def ready_scripts(db: Session, job) -> list:
    """Every ready script this job's template is linked to, in the order the database gives."""
    from app.models.erp_script import ErpScript

    return [s for s in db.query(ErpScript).filter(
        ErpScript.tenant_id == job.tenant_id, ErpScript.status == "ready").all()
        if job.group_id in (s.template_ids or [])]


def transport_code(db: Session, job) -> str:
    """"A" (air), "S" (sea), or "" when the documents did not say."""
    from app.models.job import JobFieldValue

    for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id,
            JobFieldValue.label_name == "Transport Mode Code").all():
        value = (fv.corrected_value if fv.corrected_value is not None else fv.extracted_value) or ""
        head = value.strip().upper()[:1]
        if head in _BY_CODE:
            return head
    return ""


def _modes(db: Session, scripts: list) -> dict:
    """The mode of every template these scripts serve, by template id - one query."""
    from app.models.template_group import TemplateGroup

    ids = sorted({i for s in scripts for i in (s.template_ids or [])})
    if not ids:
        return {}
    return {g.id: (g.mode or "").strip().lower()
            for g in db.query(TemplateGroup).filter(TemplateGroup.id.in_(ids)).all()}


def script_for(db: Session, job, scripts: list | None = None):
    """The script to run for this job, or None when its template has none."""
    linked = scripts if scripts is not None else ready_scripts(db, job)
    if len(linked) <= 1:
        return linked[0] if linked else None
    way = _BY_CODE.get(transport_code(db, job))
    if way:
        modes = _modes(db, linked)
        for s in linked:
            # What a script is FOR comes from the OTHER templates it serves. The job's own
            # template says nothing - the pharma template carries one mode but is filed both
            # ways, and counting it made every script look like a sea script (SIT, 22 Dec).
            others = [i for i in (s.template_ids or []) if i != job.group_id]
            if any(modes.get(i, "").startswith(way) for i in others):
                return s
    # Several scripts and nothing to choose between them: no script. A shipping bill filed
    # the wrong way round is worse than one that waits, so the job is held and a person
    # sends it. No template was linked to two ready scripts before this, so nothing that
    # already worked is changed.
    return None
