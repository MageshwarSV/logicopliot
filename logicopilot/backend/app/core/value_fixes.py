"""Self-healing level 3 (2026-12-06): fix the data before sending, learned from people.

  1 capture()   - a job the ERP refused is retried: each refused box (from the rejection card,
                  job.erp_help items) is noted with the value it had - a ValueFixWatch.
  2 learn()     - once that job has gone into the ERP (it has its ERP job number), a box whose
                  value was changed by a person becomes a SUGGESTED fix on its template:
                  "Country of Origin: GERMANY -> DE". Seen again = its count goes up.
  3 approval    - the SaaS Admin approves or retires suggestions (ERP Column Rules > Value fixes).
                  Nothing is applied before that.
  4 apply       - an approved fix replaces the exact value (case and spaces ignored) in that box's
                  ERP Excel column when the workbook is built (erp_rules.effective_config ->
                  excel_entry "value_fix"); the job's history records every fix used (applied_note).

Customs values are never changed silently: only approved fixes, only the exact value, always noted.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

WATCH_DAYS = 14


def norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fv_value(fv) -> str:
    return str((fv.corrected_value if fv.corrected_value not in (None, "") else fv.extracted_value) or "")


def capture(db, job) -> int:
    """Note each refused box of the job's last rejection before a retry clears it."""
    from app.models.job import JobFieldValue
    from app.models.value_fix import ValueFixWatch

    help_ = job.erp_help if isinstance(job.erp_help, dict) else None
    if not help_ or not job.group_id:
        return 0
    n = 0
    for it in help_.get("items") or []:
        if not isinstance(it, dict) or not it.get("fixable") or not it.get("field"):
            continue
        for fid in it.get("field_value_ids") or []:
            if db.query(ValueFixWatch.id).filter_by(job_id=job.id, field_value_id=fid).first():
                continue
            fv = db.get(JobFieldValue, fid)
            if fv is None:
                continue
            db.add(ValueFixWatch(tenant_id=job.tenant_id, group_id=job.group_id, job_id=job.id,
                                 field_value_id=fid, field_label=str(it["field"])[:100],
                                 rejected_value=_fv_value(fv)[:255]))
            n += 1
    return n


def _in_erp(job) -> bool:
    captured = (job.erp_captured or {}).get("ERP_Job_No")
    return "/" in str((captured.get("value") if isinstance(captured, dict) else captured) or "")


def learn(db, now: datetime | None = None) -> int:
    """Turn watches of jobs that went into the ERP into suggested fixes."""
    from app.models.job import Job, JobFieldValue
    from app.models.value_fix import ValueFix, ValueFixWatch

    now = now or _now()
    made = 0
    for w in db.query(ValueFixWatch).all():
        job = db.get(Job, w.job_id)
        created = w.created_at.replace(tzinfo=timezone.utc) if w.created_at and w.created_at.tzinfo is None else w.created_at
        if job is None or (created and now - created > timedelta(days=WATCH_DAYS)):
            db.delete(w)
            continue
        if not _in_erp(job):
            continue
        fv = db.get(JobFieldValue, w.field_value_id)
        new = _fv_value(fv) if fv is not None else ""
        if fv is not None and new.strip() and norm(new) != norm(w.rejected_value) and w.rejected_value.strip():
            fix = (db.query(ValueFix).filter_by(group_id=w.group_id, field_label=w.field_label,
                                                from_norm=norm(w.rejected_value)[:255]).first())
            if fix is None:
                db.add(ValueFix(tenant_id=w.tenant_id, group_id=w.group_id, field_label=w.field_label,
                                from_value=w.rejected_value[:255], from_norm=norm(w.rejected_value)[:255],
                                to_value=new[:255], example_job_id=job.id,
                                note=f"Learned from {job.reference}: the ERP refused it, a person corrected it, then it went in."))
                made += 1
            elif fix.status != "retired":
                if norm(fix.to_value) == norm(new):
                    fix.seen_count = (fix.seen_count or 1) + 1
                else:
                    fix.note = (fix.note + f"\nAlso corrected to {new!r} on {job.reference}.")[-2000:]
        db.delete(w)
    db.commit()
    return made


def approved(db, group_id: str) -> dict[str, dict[str, str]]:
    """{box label: {normalised refused value: value to send}} - approved fixes of a template."""
    from app.models.value_fix import ValueFix

    out: dict[str, dict[str, str]] = {}
    for f in db.query(ValueFix).filter_by(group_id=group_id, status="approved").all():
        out.setdefault(f.field_label, {})[f.from_norm] = f.to_value
    return out


def apply_value(value, fixes: dict | None):
    """The value to send: the approved fix when the value is exactly a refused one, else as it is."""
    if not isinstance(fixes, dict) or not fixes:
        return value
    return fixes.get(norm(value), value)


def applied_note(db, job, values: dict, rows: dict) -> str | None:
    """'auto-fix: Box: A -> B; ...' for the approved fixes this job's values will use, or None."""
    fixes = approved(db, job.group_id) if job.group_id else {}
    used: list[str] = []
    for label, m in fixes.items():
        seen = [values.get(label)] + list(rows.get(label) or []) if isinstance(rows.get(label), list) else [values.get(label)]
        for v in seen:
            if v is not None and norm(v) in m and f"{label}: {v} -> {m[norm(v)]}" not in used:
                used.append(f"{label}: {v} -> {m[norm(v)]}")
    return ("Approved value fixes used for the ERP (self-healing): " + "; ".join(used)) if used else None
