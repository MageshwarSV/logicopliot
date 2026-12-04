"""Self-learning ERP, phase 6 (2026-12-04): repeated ERP corrections -> SUGGESTED skills.

6.1 find_patterns: a job-level field the team corrected in the ERP again and again to the same
    value. Judged on the ERP's FINAL values of every job of that template (not only the corrected
    ones), so a value that is "usually" right but often different is not suggested:
      - at least ERP_LEARNING_MIN_JOBS corrected jobs ended with that value (default 3), and
      - at least ERP_LEARNING_MIN_SHARE of the jobs in scope ended with it (default 0.8).
    Scope: the whole template (tenant + stream) when the corrections come from 2+ importers and the
    value holds template-wide; else one importer of that template.
6.2 suggest_skills: each pattern becomes a DRAFT skill in Skill Studio (ERP Preparation >
    "Learned from ERP corrections"), on the template's field, scoped tenant ->
    importer -> stream, with its evidence jobs in a note (source "erp"). The same suggestion is never
    made twice; one the team retired (rejected) never comes back.
6.3 The Cargora team tests it on the jobs (Skill Studio: Test on jobs) and approves or retires it.

Effect today: none. Skills are only stored; nothing applies them to jobs (that is phase 7).
Only "business" corrections count (a "format" one is the ERP's spelling - the ERP map's part).
Line-level fields (items) and ERP-only columns are left out for now."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
import re

from app.models.erp_learning import ErpCorrection, ErpJobSnapshot, ErpLearningRun, ErpSkipField

LEARNED_SKILL_KEY = "learned_from_erp"
LEARNED_BY = "Cargora ERP learning"
EVIDENCE_LINES = 12


def _key(v: str) -> str:
    """Compare values the way the ERP means them: numbers as numbers, text without case/spaces."""
    t = " ".join(str(v or "").split())
    try:
        return repr(float(t.replace(",", "")))
    except ValueError:
        return t.upper()


def _final_fields(db: Session, template_id: str) -> dict[str, dict]:
    """job_id -> the latest FINAL snapshot's job-level values, for every job of the template."""
    from app.models.job import Job

    rows = (db.query(ErpJobSnapshot.job_id, ErpJobSnapshot.fields, ErpJobSnapshot.created_at)
            .join(Job, Job.id == ErpJobSnapshot.job_id)
            .filter(Job.group_id == template_id, ErpJobSnapshot.kind == "final")
            .order_by(ErpJobSnapshot.created_at).all())
    out: dict[str, dict] = {}
    for job_id, fields, _ in rows:                    # oldest first: the newest wins
        out[job_id] = (fields or {}).get("job") or {}
    return out


def _importers(db: Session, job_ids: set[str]) -> dict[str, str]:
    """job_id -> importer: from its corrections (saved at compare time), else read from the job."""
    from app.core.erp_learning import _importer
    from app.models.job import Job

    out = {j: imp for j, imp in db.query(ErpCorrection.job_id, ErpCorrection.importer)
           .filter(ErpCorrection.job_id.in_(job_ids), ErpCorrection.importer != "").distinct()}
    for jid in job_ids - set(out):
        job = db.get(Job, jid)
        out[jid] = _importer(db, job) if job is not None else ""
    return out


def _judge(finals: dict[str, str], corrected: list[ErpCorrection], min_jobs: int, min_share: float) -> dict | None:
    """The value most of these jobs ended with, if it is a pattern."""
    if not finals:
        return None
    counts = Counter(_key(v) for v in finals.values())
    top, n = counts.most_common(1)[0]
    if not top or top == _key(""):
        return None
    hits = [c for c in corrected if c.job_id in finals and _key(c.final_value) == top]
    share = n / len(finals)
    if len({c.job_id for c in hits}) < min_jobs or share < min_share:
        return None
    shown = Counter(" ".join(v.split()) for v in finals.values() if _key(v) == top).most_common(1)[0][0]
    return {"value": shown, "key": top, "jobs_total": len(finals), "jobs_agree": n, "share": round(share, 3),
            "corrected": hits}


def find_patterns(db: Session, *, tenant_id: str | None = None, min_jobs: int | None = None,
                  min_share: float | None = None) -> list[dict]:
    """6.1 - see the module docstring. Newest evidence first in each pattern."""
    s = get_settings()
    min_jobs = int(min_jobs or s.erp_learning_min_jobs)
    min_share = float(min_share or s.erp_learning_min_share)
    q = db.query(ErpCorrection).filter(ErpCorrection.nature == "business", ErpCorrection.kind.in_(["changed", "added"]),
                                       ErpCorrection.line_key == "", ErpCorrection.final_value != "",
                                       ErpCorrection.template_id != "", ~ErpCorrection.job_field.contains("|"))
    if tenant_id:
        q = q.filter(ErpCorrection.tenant_id == tenant_id)
    groups: dict[tuple[str, str, str], list[ErpCorrection]] = defaultdict(list)
    for c in q.order_by(ErpCorrection.created_at.desc()).all():
        groups[(c.tenant_id, c.template_id, c.job_field)].append(c)

    patterns: list[dict] = []
    finals_by_template: dict[str, dict[str, dict]] = {}
    for (tid, template_id, field), rows in groups.items():
        if len({r.job_id for r in rows}) < min_jobs:
            continue
        if template_id not in finals_by_template:
            finals_by_template[template_id] = _final_fields(db, template_id)
        jobs = finals_by_template[template_id]
        finals = {j: str(f.get(field, "") or "") for j, f in jobs.items()}
        base = {"tenant_id": tid, "template_id": template_id, "job_field": field, "stream": rows[0].stream,
                "standard_field": next((r.standard_field for r in rows if r.standard_field), ""),
                "erp_name": rows[0].erp_name}
        wide = _judge(finals, rows, min_jobs, min_share)
        if wide and len({(c.importer or "").casefold() for c in wide["corrected"]}) >= 2:
            patterns.append({**base, "importer": "", **wide})
            continue
        importer_of = _importers(db, set(finals))
        by_importer: dict[str, list[ErpCorrection]] = defaultdict(list)
        for r in rows:
            if r.importer:
                by_importer[r.importer.casefold()].append(r)
        for imp, imp_rows in by_importer.items():
            mine = {j: v for j, v in finals.items() if (importer_of.get(j) or "").casefold() == imp}
            hit = _judge(mine, imp_rows, min_jobs, min_share)
            if hit:
                patterns.append({**base, "importer": imp_rows[0].importer, **hit})
    return patterns


def _field_place(db: Session, template_id: str, job_field: str) -> dict:
    """How the job screen names the field, and on which page (for the skill's Where it applies)."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    docs = {d.id: d for d in db.query(TemplateDocument).filter(TemplateDocument.group_id == template_id).all()}
    if docs:
        m = db.query(FieldMark).filter(FieldMark.document_id.in_(list(docs)), FieldMark.label_name == job_field).first()
        if m is not None:
            return {"display": (m.display_label or "").strip() or job_field, "page_key": m.document_id,
                    "page_name": docs[m.document_id].name}
    c = db.query(CustomField).filter(CustomField.group_id == template_id, CustomField.label_name == job_field).first()
    if c is not None:
        d = docs.get(c.display_document_id or "")
        return {"display": (c.display_label or "").strip() or job_field,
                "page_key": d.id if d else "additional", "page_name": d.name if d else "Additional Details"}
    return {"display": job_field, "page_key": "", "page_name": ""}


def _learned_skill(db: Session):
    from app.core import skill_library as sl
    from app.models.skill import Skill

    sl.ensure_catalog(db)
    return db.query(Skill).filter(Skill.key == LEARNED_SKILL_KEY).first()


# ---- fields that are never a skill (2026-12-04)

_DATE = re.compile(r"^\s*(\d{1,2}[-/. ](\d{1,2}|[A-Za-z]{3,9})[-/. ]\d{2,4}|\d{4}[-/.]\d{1,2}[-/.]\d{1,2})(\s+\d{1,2}:\d{2}(:\d{2})?)?\s*$")
ONE_SHIPMENT_DAYS = 2      # agreeing jobs all sent within this many days = most likely one flight / vessel


def looks_like_date(value: str) -> bool:
    """A fixed date is never a skill - a date is a fact of one shipment (20-Nov-2026, 2026-11-20 ...)."""
    return bool(_DATE.match(str(value or "")))


def skip_marks(db: Session) -> list[ErpSkipField]:
    return db.query(ErpSkipField).all()


def skipped_by(marks: list[ErpSkipField], *, tenant_id: str, template_id: str, job_field: str,
               standard_field: str = "") -> ErpSkipField | None:
    """The "Not for skills" mark that covers this field here, if any."""
    jf, sf = (job_field or "").strip().casefold(), (standard_field or "").strip().casefold()
    for m in marks:
        if m.tenant_id and m.tenant_id != tenant_id:
            continue
        if m.template_id and m.template_id != template_id:
            continue
        if (m.job_field and m.job_field.strip().casefold() == jf) or (m.standard_field and sf and m.standard_field.strip().casefold() == sf):
            return m
    return None


def one_shipment(db: Session, job_ids: set[str]) -> bool:
    """Did every agreeing job go to the ERP within ONE_SHIPMENT_DAYS? Then they most likely share one
    flight / vessel, and a shared value is a coincidence, not a pattern - wait for jobs of other days."""
    from app.models.job import Job

    when = [w for (w,) in db.query(Job.erp_submitted_at).filter(Job.id.in_(list(job_ids))).all() if w]
    if len(when) < 2:
        return False
    return (max(when) - min(when)).total_seconds() < ONE_SHIPMENT_DAYS * 86400


def suggest_skills(db: Session, *, tenant_id: str | None = None, dry_run: bool = False,
                   min_jobs: int | None = None, min_share: float | None = None) -> dict:
    """6.2 - every pattern not suggested before becomes a draft skill. dry_run: list only."""
    from app.models.skill import SkillNote, SkillRule
    from app.models.tenant import Tenant

    patterns = find_patterns(db, tenant_id=tenant_id, min_jobs=min_jobs, min_share=min_share)
    out = {"patterns": len(patterns), "created": [], "updated": [], "already": 0, "rejected_before": 0,
           "not_for_skills": 0, "fixed_date": 0, "one_shipment": 0, "dry_run": dry_run}
    marks = skip_marks(db)
    if not patterns:
        return out
    run = None
    if not dry_run:
        run = ErpLearningRun(kind="suggest", status="running", started_at=datetime.now(timezone.utc), counts={}, report={})
        db.add(run)
        db.flush()
    skill = None if dry_run else _learned_skill(db)
    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    for p in patterns:
        if skipped_by(marks, tenant_id=p["tenant_id"], template_id=p["template_id"], job_field=p["job_field"],
                      standard_field=p.get("standard_field", "")):
            out["not_for_skills"] += 1                # marked "Not for skills": never, whatever the value
            continue
        if looks_like_date(p["value"]):
            out["fixed_date"] += 1                    # a fixed date is a shipment fact, never a skill
            continue
        if one_shipment(db, {c.job_id for c in p["corrected"]}):
            out["one_shipment"] += 1                  # one flight / vessel: wait for jobs of other days
            continue
        same_scope = (db.query(SkillRule).filter(SkillRule.tenant_id == p["tenant_id"], SkillRule.template_id == p["template_id"],
                                                 SkillRule.job_field == p["job_field"],
                                                 SkillRule.party_name == p["importer"]).all())
        same_value = [r for r in same_scope if _key(str((r.then or {}).get("value", ""))) == p["key"]]
        if any(r.status == "retired" and r.taught_by_name == LEARNED_BY for r in same_value):
            out["rejected_before"] += 1
            continue
        if any(r.status != "retired" for r in same_value):
            out["already"] += 1                       # suggested before, or a person taught it already
            continue
        place = _field_place(db, p["template_id"], p["job_field"])
        who = p["importer"] or "every importer"
        pct = round(p["share"] * 100)
        sent_seen = Counter((c.sent_value or "(empty)") for c in p["corrected"]).most_common(3)
        title = f"{place['display']}: {p['value']}" + (f" for {p['importer'][:60]}" if p["importer"] else "")
        plain = (f"For {who} on {tenants.get(p['tenant_id'], 'this customer')}'s {p['stream'] or 'jobs'}, "
                 f"{place['display']} should be {p['value']}. In the ERP the team ended with this value on "
                 f"{p['jobs_agree']} of {p['jobs_total']} jobs ({pct}%), correcting what Cargora sent on "
                 f"{len(p['corrected'])} of them (Cargora had sent: {', '.join(v for v, _ in sent_seen)}).")
        evidence = "\n".join(f"{c.job_reference}: sent {c.sent_value or '(empty)'} -> ERP final {c.final_value}"
                             f"{' · ' + c.importer if c.importer and not p['importer'] else ''}"
                             for c in p["corrected"][:EVIDENCE_LINES])
        item = {"title": title, "tenant_id": p["tenant_id"], "template_id": p["template_id"], "job_field": p["job_field"],
                "importer": p["importer"], "value": p["value"], "jobs_agree": p["jobs_agree"],
                "jobs_total": p["jobs_total"], "corrected": len(p["corrected"])}
        drafts = [r for r in same_scope if r.status == "draft" and r.taught_by_name == LEARNED_BY]
        if dry_run:
            (out["updated"] if drafts else out["created"]).append(item)
            continue
        note = SkillNote(source="erp", transcript=evidence, english=plain, taught_by_name=LEARNED_BY)
        db.add(note)
        db.flush()
        fields = {"note_id": note.id, "title": title[:255], "plain": plain,
                  "then": {"field": p["standard_field"] or p["job_field"], "value": p["value"]},
                  "example_job_id": p["corrected"][0].job_id, "tested_at": None, "test_result": None}
        if drafts:                                    # the value moved on: the old draft follows it
            for k, v in fields.items():
                setattr(drafts[0], k, v)
            item["rule_id"] = drafts[0].id
            out["updated"].append(item)
            continue
        rule = SkillRule(skill_id=skill.id, rule_type="default_value", when=[], scope_kind="customer",
                         tenant_id=p["tenant_id"], applies_in="cargora", stream=p["stream"] or "",
                         party_name=p["importer"][:255], job_field=p["job_field"][:100],
                         job_field_display=place["display"][:255], template_id=p["template_id"],
                         page_key=place["page_key"][:64], page_name=place["page_name"][:255],
                         priority=100, status="draft", taught_by_name=LEARNED_BY, **fields)
        db.add(rule)
        db.flush()
        item["rule_id"] = rule.id
        out["created"].append(item)
    if run is not None:
        run.status, run.finished_at = "done", datetime.now(timezone.utc)
        run.counts = {"patterns": out["patterns"], "created": len(out["created"]), "updated": len(out["updated"]),
                      "already": out["already"], "rejected_before": out["rejected_before"],
                      "not_for_skills": out["not_for_skills"], "fixed_date": out["fixed_date"],
                      "one_shipment": out["one_shipment"]}
        run.report = {"created": out["created"][:100], "updated": out["updated"][:100]}
        db.commit()
        if out["created"] or out["updated"]:
            from app.core import skill_text

            skill_text.kick()                  # plain wording for the new skills, in the background
    return out
