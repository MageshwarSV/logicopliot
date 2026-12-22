"""Who owns a job that arrived with no owner (auto-forwarded pre-alerts) - 8 Dec 2026, 4S.

Each operator can carry a rule (User.job_owner_rule): the clients (importer on an import, exporter on
an export - app/core/skill_party.py), the branches and the shipment types they handle, several of
each; an empty list means any. A job goes to the operator whose rule matches all three, and when
several match, to the most SPECIFIC rule (a rule naming the client beats one for "all clients", a
branch beats "all branches"; equal rules: the operator with fewer open jobs today, then by name).
No rule matching = the job stays unassigned and shows in the manager's Unassigned list.

A job that already has an owner (an operator forwarded it from their own address, or someone
assigned it) is never touched. Called after extraction, when the client is known.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.skill_party import client_key, job_party

# How much each named part counts when several rules match (client is the most specific)
WEIGHT = {"clients": 4, "branches": 2, "streams": 1}


def clean_rule(raw) -> dict:
    """{"clients": [...], "branches": [...], "streams": [...]}: trimmed, each value once, at most 200."""
    out: dict[str, list[str]] = {}
    raw = raw if isinstance(raw, dict) else {}
    for k in WEIGHT:
        seen: list[str] = []
        for v in raw.get(k) or []:
            v = str(v or "").strip()[:255]
            key = client_key(v) if k == "clients" else v.casefold()
            if v and key and key not in {(client_key(x) if k == "clients" else x.casefold()) for x in seen}:
                seen.append(v)
        out[k] = seen[:200]
    return out


def _ckey(name: str | None) -> str:
    """client_key with a closing INDIA left out: "ABC Industries (I) Pvt Ltd" = "ABC Industries"."""
    k = client_key(name)
    return k[:-6].strip() if k.endswith(" INDIA") else k


def is_empty(rule: dict | None) -> bool:
    r = clean_rule(rule)
    return not any(r[k] for k in WEIGHT)


def _same_branch(a: str, b: str) -> bool:
    """Branch names as people write them: Chennai = MAA (the ERP's code), case ignored."""
    from app.core.erp_learning_queue import branch_name

    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    if a.casefold() == b.casefold():
        return True
    return (branch_name(a).casefold() or "-") == b.casefold() or (branch_name(b).casefold() or "-") == a.casefold()


def matches(rule: dict | None, facts: dict) -> int:
    """How specifically `rule` matches the job `facts` {"client", "branch", "stream"}: 0 = not at all
    (or an empty rule), else the sum of the named parts' weights (+1, so "any, any, any" never wins)."""
    r = clean_rule(rule)
    if not any(r[k] for k in WEIGHT):
        return 0
    score = 1
    if r["clients"]:
        want = _ckey(facts.get("client"))
        if not want or want not in {_ckey(c) for c in r["clients"]}:
            return 0
        score += WEIGHT["clients"]
    if r["branches"]:
        if not any(_same_branch(b, facts.get("branch") or "") for b in r["branches"]):
            return 0
        score += WEIGHT["branches"]
    if r["streams"]:
        if (facts.get("stream") or "").strip().casefold() not in {s.casefold() for s in r["streams"]}:
            return 0
        score += WEIGHT["streams"]
    return score


def job_branch(db: Session, job) -> str:
    """The job's branch: the value in its ERP script's branch field (the branch login it is entered
    on), else the start of its ERP job number (MAA/AI/04512 -> MAA)."""
    from app.core.auto_erp import ready_script
    from app.models.job import JobFieldValue

    try:
        script = ready_script(db, job)
    except Exception:  # noqa: BLE001
        script = None
    field = (getattr(script, "branch_field", None) or "").strip()
    if field:
        fv = (db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                                             JobFieldValue.label_name == field).first())
        if fv is not None and (fv.value or "").strip():
            return fv.value.strip()
    cap = job.erp_captured if isinstance(job.erp_captured, dict) else {}
    no = cap.get("ERP_Job_No")
    no = no.get("value") if isinstance(no, dict) else no
    no = str(no or "")
    return no.split("/", 1)[0].strip().upper() if "/" in no else ""


def job_facts(db: Session, job) -> dict:
    from app.models.template_group import TemplateGroup

    g = db.get(TemplateGroup, job.group_id) if job.group_id else None
    stream = (g.mode or "").strip() if g else ""
    return {"stream": stream, "branch": job_branch(db, job), "client": job_party(db, job, stream)}


def facts_many(db: Session, jobs: list) -> dict[str, dict]:
    """job_facts for many jobs in a few queries (the phone's job list, 19 Dec 2026: one query per job
    made it take 5 s). Same answers as job_facts: stream from the template's mode, branch from the
    ERP script's branch field (else the ERP job number), client from the importer / exporter labels."""
    from sqlalchemy import func

    from app.core.skill_party import EXPORT_LABELS, IMPORT_LABELS, party_from
    from app.models.erp_script import ErpScript
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    if not jobs:
        return {}
    gids = {j.group_id for j in jobs if j.group_id}
    modes = {g.id: (g.mode or "").strip() for g in db.query(TemplateGroup).filter(TemplateGroup.id.in_(gids)).all()} \
        if gids else {}
    scripts: dict[str, list] = {}
    for t in {j.tenant_id for j in jobs}:
        scripts[t] = db.query(ErpScript).filter(ErpScript.tenant_id == t, ErpScript.status == "ready").all()

    def script_of(j):
        from app.core.erp_script_pick import script_for

        return script_for(db, j, [x for x in scripts.get(j.tenant_id, [])
                                  if j.group_id in (x.template_ids or [])])

    branch_field = {j.id: (getattr(script_of(j), "branch_field", None) or "").strip() for j in jobs}
    want = {x.lower() for x in IMPORT_LABELS + EXPORT_LABELS} | {f.lower() for f in branch_field.values() if f}
    values: dict[str, dict[str, str]] = {}
    ids = [j.id for j in jobs]
    for i in range(0, len(ids), 500):
        for jid, label, corrected, extracted in db.query(
                JobFieldValue.job_id, JobFieldValue.label_name, JobFieldValue.corrected_value,
                JobFieldValue.extracted_value).filter(
                JobFieldValue.job_id.in_(ids[i:i + 500]), JobFieldValue.row_index.is_(None),
                func.lower(JobFieldValue.label_name).in_(want)).all():
            v = corrected if corrected is not None else extracted
            values.setdefault(jid, {})[label] = v or ""      # the last one wins, as in skill_party.job_values
    out = {}
    for j in jobs:
        stream = modes.get(j.group_id or "", "")
        vals = values.get(j.id, {})
        branch = (vals.get(branch_field[j.id]) or "").strip() if branch_field[j.id] else ""
        if not branch:
            cap = j.erp_captured if isinstance(j.erp_captured, dict) else {}
            no = cap.get("ERP_Job_No")
            no = str((no.get("value") if isinstance(no, dict) else no) or "")
            branch = no.split("/", 1)[0].strip().upper() if "/" in no else ""
        out[j.id] = {"stream": stream, "branch": branch, "client": party_from(vals, stream)}
    return out


def _open_today(db: Session, user_ids: list[str]) -> dict[str, int]:
    from sqlalchemy import func

    from app.models.job import Job

    since = datetime.now(timezone.utc) - timedelta(hours=24)
    return dict(db.query(Job.assigned_operator_id, func.count(Job.id)).filter(
        Job.assigned_operator_id.in_(user_ids), Job.created_at >= since, Job.checklist_sent_at.is_(None))
        .group_by(Job.assigned_operator_id).all())


def operators(db: Session, tenant_id: str) -> list:
    from app.models.user import OPERATOR, User

    return (db.query(User).filter(User.tenant_id == tenant_id, User.role == OPERATOR, User.is_active.is_(True))
            .order_by(User.full_name, User.email).all())


def pick_owner(db: Session, job, facts: dict | None = None) -> str | None:
    """The operator who owns this job by the rules, or None."""
    facts = facts or job_facts(db, job)
    scored = [(matches(u.job_owner_rule, facts), u) for u in operators(db, job.tenant_id)]
    scored = [(s, u) for s, u in scored if s > 0]
    if not scored:
        return None
    best = max(s for s, _ in scored)
    tied = [u for s, u in scored if s == best]
    if len(tied) == 1:
        return tied[0].id
    load = _open_today(db, [u.id for u in tied])
    tied.sort(key=lambda u: (load.get(u.id, 0), (u.full_name or u.email or "").casefold()))
    return tied[0].id


def assign_if_unowned(db: Session, job) -> str | None:
    """Give an unowned job its owner by the rules. Returns the operator id set, or None (already
    owned, or no rule matches). Never raises - ownership must not stop a job."""
    if job.assigned_operator_id:
        return None
    try:
        uid = pick_owner(db, job)
    except Exception:  # noqa: BLE001
        return None
    if uid:
        job.assigned_operator_id = uid
    return uid


def suggest(db: Session, tenant_id: str, days: int = 60) -> dict[str, dict]:
    """A starting rule per operator from the jobs they owned in the last `days` (they forwarded the
    pre-alert themselves, or were assigned): the clients, branches and shipment types seen."""
    from app.models.job import Job

    since = datetime.now(timezone.utc) - timedelta(days=days)
    ops = {u.id for u in operators(db, tenant_id)}
    out: dict[str, dict[str, dict[str, int]]] = {}
    jobs = (db.query(Job).filter(Job.tenant_id == tenant_id, Job.assigned_operator_id.in_(ops), Job.created_at >= since)
            .order_by(Job.created_at.desc()).limit(3000).all()) if ops else []
    for j in jobs:
        f = job_facts(db, j)
        x = out.setdefault(j.assigned_operator_id, {"clients": {}, "branches": {}, "streams": {}})
        for k, v in (("clients", f["client"]), ("branches", f["branch"]), ("streams", f["stream"])):
            if v:
                x[k][v] = x[k].get(v, 0) + 1
    return {uid: clean_rule({k: [n for n, _ in sorted(v.items(), key=lambda kv: -kv[1])] for k, v in x.items()})
            for uid, x in out.items()}


def safe_assign(db: Session, job) -> None:
    """assign_if_unowned + commit, for the end of extraction. Never raises."""
    try:
        if assign_if_unowned(db, job):
            db.commit()
    except Exception:  # noqa: BLE001 - ownership must never stop a job
        db.rollback()
