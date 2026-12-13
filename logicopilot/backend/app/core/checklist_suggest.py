"""Skills from Checklists, step 4 (suggested skills) - the compared jobs of one comparison -> skill suggestions.

Works on step 3's results (app/core/checklist_read.py: the checklist at entry vs the latest checklist).
Nothing becomes a skill by itself: a person presses "Make draft skill", which adds a DRAFT to the company's
Skills; testing it, the Tenant Admin's review and the Cargora team's final approval are the normal Skills flow.

  suggested  a JOB-LEVEL field where most compared jobs that show it end with ONE value on the latest checklist and
             the team changed it after entry (checklist at entry -> latest) on at least one of them: at least MIN_JOBS jobs and MIN_SHARE of
             the jobs that show the field. -> "this field should be <value>", for the comparison's client (or
             the one client every agreeing job is for; else every client of that shipment type).
  held       would be suggested, but every agreeing job went to the ERP within a couple of days - most likely one
             flight / vessel, so the shared value may be a coincidence. A person may still make the draft.
  never      a fixed date, or a field the company marked "Not for skills" - listed so nobody wonders why.
  job value on invoice lines  a value Cargora keeps once per job but the checklist prints on each invoice (the
             insurance rate) is treated like a job-level field when every invoice of a job shows the same value
             (a percent sign is dropped when Cargora keeps the value without one).
  by_hand    the team changed it, but to different values per job (or an item line): no one value to teach -
             shown with examples so a person can teach the rule behind it (Skills > Teach).
  not_in_template  the team changed a value the template does not fill (a duty notification, an SVB reference...):
             no skill can set it until the field is added to the template - listed with examples.

The same suggestion is never drafted twice: a skill already on that field / value / client shows its status.
"""
from __future__ import annotations

import hashlib
from collections import Counter

from sqlalchemy.orm import Session

MIN_JOBS = 2
MIN_SHARE = 0.8
EXAMPLES = 4
SOURCE = "checklist"            # SkillNote.source of a skill made from a checklist comparison


def _key(v: str) -> str:
    from app.core.erp_learning_suggest import _key as k

    return k(v)


def suggestion_id(template_id: str, field: str, party: str, value: str) -> str:
    return hashlib.sha1(f"{template_id}|{field}|{party.upper()}|{_key(value)}".encode()).hexdigest()[:16]


def _done_rows(db: Session, batch_id: str) -> list:
    from app.models.checklist_compare import ChecklistBatchJob

    from app.core.checklist_read import current

    return [r for r in db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == batch_id).all()
            if current(r) and isinstance(r.after_data, dict)]


def _existing(db: Session, tenant_id: str, template_id: str, field: str, party: str, value: str):
    """A skill already on this field / client with this value (newest first), if any."""
    from app.models.skill import SkillRule

    rules = (db.query(SkillRule).filter(SkillRule.tenant_id == tenant_id, SkillRule.template_id == template_id,
                                        SkillRule.job_field == field).order_by(SkillRule.created_at.desc()).all())
    want = _key(value)
    for r in rules:
        if (r.party_name or "").strip().upper() == party.strip().upper() and _key(str((r.then or {}).get("value", ""))) == want:
            return r
    return None


def stage_of(db: Session, rule) -> str:
    """Where a drafted skill stands in the Skills approval (step 5): draft | company (waits for the Tenant
    Admin) | cargora (waits for the Cargora team) | sent_back (the last request was turned down) | approved |
    paused | retired."""
    from app.models.skill import SkillRequest

    if rule.status != "draft":
        return rule.status
    last = (db.query(SkillRequest).filter(SkillRequest.rule_id == rule.id, SkillRequest.kind == "approve")
            .order_by(SkillRequest.created_at.desc()).first())
    if last is None:
        return "draft"
    if last.status == "pending":
        return "company" if last.stage == "company" else "cargora"
    return "sent_back" if last.status == "rejected" else "draft"


MIXED = object()        # the invoices of one job show different values


def _job_values_on_lines(db: Session, group_ids: set) -> set[str]:
    """Fields Cargora keeps ONCE per job (a job-level custom field) that a checklist may print on each invoice line."""
    from app.models.custom_field import CustomField

    if not group_ids:
        return set()
    return {n for (n,) in db.query(CustomField.label_name).filter(
        CustomField.group_id.in_(group_ids), CustomField.multi_value_from_document.is_(False)).all()}


def _value_of(data: dict | None, field: str):
    """A field's one value on a checklist read: the job value, else the value every line shows (MIXED when the
    lines disagree, None when no line shows it)."""
    data = data or {}
    v = (data.get("job") or {}).get(field)
    if v is not None:
        return v
    seen = {str(r.get(field)).strip() for rows in (data.get("lines") or {}).values() if isinstance(rows, list)
            for r in rows if isinstance(r, dict) and r.get(field) is not None}
    return None if not seen else seen.pop() if len(seen) == 1 else MIXED


def _as_cargora_keeps(db: Session, job_id: str, field: str, value: str) -> str:
    """"0.0007%" -> "0.0007" when Cargora keeps the field without a percent sign (the checklist prints one)."""
    from app.models.job import JobFieldValue

    if not value.endswith("%"):
        return value
    fv = (db.query(JobFieldValue).filter(JobFieldValue.job_id == job_id, JobFieldValue.label_name == field)
          .order_by(JobFieldValue.row_index.is_(None).desc()).first())
    own = str((fv.corrected_value if fv is not None and fv.corrected_value is not None else fv.extracted_value if fv is not None else "") or "")
    return value if own.strip().endswith("%") else value[:-1].strip()


def suggestions(db: Session, batch) -> dict:
    """The comparison's suggestions: {"suggested", "held", "never", "by_hand", "not_in_template", "jobs"} (see the
    module doc)."""
    from app.core.erp_learning_suggest import looks_like_date, one_shipment, skip_marks, skipped_by
    from app.core.skill_party import client_key, job_party
    from app.models.job import Job

    rows = _done_rows(db, batch.id)
    out: dict = {"suggested": [], "held": [], "never": [], "by_hand": [], "not_in_template": [], "jobs": len(rows)}
    if not rows:
        return out
    jobs = {j.id: j for j in db.query(Job).filter(Job.id.in_([r.job_id for r in rows])).all()}
    party_of = {r.job_id: job_party(db, jobs[r.job_id], batch.stream) if r.job_id in jobs else "" for r in rows}
    marks = skip_marks(db)

    # every job-level field the team changed somewhere, and every line field (taught by hand)
    changed: dict[str, dict] = {}
    lines: dict[tuple[str, str], dict] = {}
    on_lines = _job_values_on_lines(db, {jobs[r.job_id].group_id for r in rows if r.job_id in jobs})
    for r in rows:
        for it in r.diff.get("items") or []:
            if it["nature"] not in ("changed", "added"):
                continue                                   # an ERP format or a value the checklist leaves out
            if it["sheet"] and it["field"] in on_lines:
                if _value_of(r.after_data, it["field"]) not in (None, MIXED):
                    changed.setdefault(it["field"], {"label": it["label"], "rows": {}})["rows"].setdefault(r.id, it)
                continue
            if it["sheet"]:
                g = lines.setdefault((it["sheet"], it["field"]), {"field": it["field"], "label": it["label"], "sheet": it["sheet"],
                                                                "jobs": set(), "examples": []})
                g["jobs"].add(r.erp_job_no)
                if len(g["examples"]) < EXAMPLES:
                    g["examples"].append({"job": r.erp_job_no, "line": it["line"], "sent": it["sent"], "checklist": it["checklist"]})
                continue
            changed.setdefault(it["field"], {"label": it["label"], "rows": {}})["rows"][r.id] = it

    for field, info in changed.items():
        shown = [(r, str(v)) for r in rows if (v := _value_of(r.after_data, field)) not in (None, MIXED)]
        if not shown:
            continue
        counts = Counter(_key(v) for _r, v in shown)
        top, n = counts.most_common(1)[0]
        agree = [(r, v) for r, v in shown if _key(v) == top]
        value = _as_cargora_keeps(db, agree[0][0].job_id, field, Counter(v for _r, v in agree).most_common(1)[0][0])
        fixed = [r for r, _v in agree if r.id in info["rows"]]      # agreeing jobs where the team changed it
        share = n / len(shown)
        examples = [{"job": r.erp_job_no, "sent": info["rows"][r.id]["sent"], "checklist": info["rows"][r.id]["checklist"]}
                    for r in rows if r.id in info["rows"]][:EXAMPLES]
        if n < MIN_JOBS or share < MIN_SHARE or not fixed:
            out["by_hand"].append({"field": field, "label": info["label"], "sheet": "", "jobs": len(info["rows"]),
                                   "examples": examples, "why": f"{len(set(counts))} different values on {len(shown)} checklists"})
            continue
        templates = Counter(jobs[r.job_id].group_id for r, _v in agree if r.job_id in jobs)
        template_id = templates.most_common(1)[0][0]
        parties = {client_key(party_of.get(r.job_id, "")) for r, _v in agree}
        party = batch.client or (party_of.get(agree[0][0].job_id, "") if len(parties) == 1 else "")
        item = {"id": suggestion_id(template_id, field, party, value), "field": field, "label": info["label"],
                "value": value, "party": party, "template_id": template_id, "stream": batch.stream, "branch": batch.branch,
                "jobs_agree": n, "jobs_shown": len(shown), "jobs_changed": len(fixed), "examples": examples,
                "sent_before": [v for v, _ in Counter(info["rows"][r.id]["sent"] or "(empty)" for r in fixed).most_common(3)],
                "job_ids": [r.job_id for r, _v in agree]}
        mark = skipped_by(marks, tenant_id=batch.tenant_id, template_id=template_id, job_field=field)
        if mark is not None or looks_like_date(value):
            out["never"].append({**item, "why": "Marked \"Not for skills\"" if mark is not None else "A date is a fact of one shipment"})
            continue
        rule = _existing(db, batch.tenant_id, template_id, field, party, value)
        item["skill"] = {"id": rule.id, "status": rule.status, "stage": stage_of(db, rule), "title": rule.title} if rule is not None else None
        if one_shipment(db, {r.job_id for r, _v in agree}):
            out["held"].append({**item, "why": "Every agreeing job went to the ERP within 2 days - most likely one shipment. Add jobs from other days, or make the draft anyway."})
        else:
            out["suggested"].append(item)
    for g in lines.values():
        out["by_hand"].append({**g, "jobs": len(g["jobs"]), "why": "Item lines - the rule behind it needs a person"})
    others: dict[tuple[str, str], dict] = {}
    for r in rows:
        for o in r.diff.get("other") or []:
            if o.get("amount") or o.get("nature") not in ("changed", "added"):
                continue                                   # a calculated amount, an ERP format or a removed value
            g = others.setdefault((o["section"].casefold(), o["label"].casefold()),
                                  {"label": o["label"], "section": o["section"], "jobs": set(), "examples": []})
            g["jobs"].add(r.erp_job_no)
            if len(g["examples"]) < EXAMPLES:
                g["examples"].append({"job": r.erp_job_no, "line": o.get("line") or "", "sent": o["entry"], "checklist": o["latest"]})
    out["not_in_template"] = sorted(({**g, "jobs": len(g["jobs"])} for g in others.values()), key=lambda g: (-g["jobs"], g["label"]))
    out["suggested"].sort(key=lambda s: (-s["jobs_agree"], s["label"]))
    out["held"].sort(key=lambda s: (-s["jobs_agree"], s["label"]))
    out["by_hand"].sort(key=lambda s: (-s["jobs"], s["label"]))
    return out


def make_draft(db: Session, batch, suggestion_id_: str, user) -> dict:
    """Turn one suggestion (or a held one) into a DRAFT skill of the company, with its evidence kept as the
    skill's note. Returns {"rule_id", "existing": bool}. Raises ValueError when it is not (or no longer) offered."""
    from app.core.erp_learning_suggest import _field_place, _learned_skill
    from app.models.skill import SkillNote, SkillRule

    s = suggestions(db, batch)
    item = next((x for x in s["suggested"] + s["held"] if x["id"] == suggestion_id_), None)
    if item is None:
        raise ValueError("That suggestion is no longer offered - compare again.")
    if item.get("skill"):
        return {"rule_id": item["skill"]["id"], "existing": True}
    place = _field_place(db, item["template_id"], item["field"])
    who = item["party"] or f"every client of {item['stream'] or 'this shipment type'}"
    name = (getattr(user, "full_name", None) or getattr(user, "email", None) or "")[:255]
    plain = (f"For {who}, {place['display']} should be {item['value']}. On the latest Live IMPEX checklists of "
             f"{item['jobs_agree']} of {item['jobs_shown']} compared jobs it was {item['value']}; the team changed it after "
             f"the job was created on {item['jobs_changed']} of them (the checklist at entry had: {', '.join(item['sent_before'])}).")
    evidence = "\n".join(f"{e['job']}: checklist at entry {e['sent'] or '(empty)'} -> latest checklist {e['checklist']}" for e in item["examples"])
    note = SkillNote(source=SOURCE, transcript=f"Checklist comparison \"{batch.name}\"\n{evidence}", english=plain,
                     taught_by_id=getattr(user, "id", None), taught_by_name=name)
    db.add(note)
    db.flush()
    title = f"{place['display']}: {item['value']}" + (f" for {item['party'][:60]}" if item["party"] else "")
    rule = SkillRule(skill_id=_learned_skill(db).id, note_id=note.id, rule_type="default_value", title=title[:255], plain=plain,
                     when=[], then={"field": item["field"], "value": item["value"]}, scope_kind="customer",
                     tenant_id=batch.tenant_id, applies_in="cargora", stream=item["stream"] or "",
                     party_name=item["party"][:255], job_field=item["field"][:100], job_field_display=place["display"][:255],
                     template_id=item["template_id"], page_key=place["page_key"][:64], page_name=place["page_name"][:255],
                     example_job_id=item["job_ids"][0] if item["job_ids"] else None,
                     priority=100, status="draft", taught_by_id=getattr(user, "id", None), taught_by_name=name)
    db.add(rule)
    db.commit()
    try:
        from app.core import skill_text

        skill_text.kick()                      # plain wording for the new skill, in the background
    except Exception:  # noqa: BLE001 - wording is display only
        pass
    return {"rule_id": rule.id, "existing": False}
