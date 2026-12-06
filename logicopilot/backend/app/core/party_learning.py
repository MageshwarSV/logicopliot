"""ERP importer / exporter and branch learned from history (2026-12-06).

The ERP importer (or exporter) and its branch code decide the job's quotation in the ERP. On the job
screen and in Auto ERP they were picked from the documents only (importer_suggest.py, auto_erp.py):
the master's closest name, the branch nearest to the document's address - and on Auto ERP, when
nothing matched, the FIRST option. Over a month that left ~360 jobs for a person to pick by hand.

This learns, per customer, "documents that say X -> ERP importer N with branch B", from:
  1. the ERP's own final data of a job (erp_job_snapshots kind "final", downloaded by the ERP
     learning) - the true answer, including what people corrected inside the ERP;
  2. Cargora jobs that went into the ERP (they have their ERP job number) - what was sent.
A final snapshot wins over what was sent for the same job.

Used only when it is clear: the top answer seen at least MIN_SEEN times and in at least MIN_SHARE of
the jobs for that document name - and only when the name / branch is still in the template's own
master list (checked by the caller). Exporters are learned the same way once export jobs are
downloaded (the same boxes carry them).
"""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

NAME_LABEL = "ERP Consignee Name"                       # the screen calls it ERP Importer / Exporter Name
BRANCH_LABEL = "ERP Importer Address / Branch Code"    # ERP Importer / Exporter Branch
DOC_NAME_LABELS = ("Consignee", "consignee_full_name", "Document Importer Name", "consignee_name",
                   "Exporter", "Exporter Name", "exporter_name", "Shipper", "Shipper Name", "shipper_name")
LOOKBACK_DAYS = 180
MIN_SEEN = 2
MIN_SHARE = 0.8
_CACHE_SECONDS = 600
_cache: dict[str, tuple[float, dict]] = {}


def _norm_doc(name) -> str:
    from app.core.auto_erp_match import norm_company

    return norm_company(name or "")


def _norm(v) -> str:
    return " ".join(str(v or "").split()).lower()


def _value(fv) -> str:
    return str((fv.corrected_value if fv.corrected_value not in (None, "") else fv.extracted_value) or "").strip()


def build(db, tenant_id: str, *, fresh: bool = False) -> dict:
    """{"by_doc": {doc_key: Counter((name, branch))}, "by_name": {name_key: Counter(branch)}}."""
    hit = _cache.get(tenant_id)
    if hit and not fresh and time.time() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    from app.models.erp_learning import ErpJobSnapshot
    from app.models.job import Job, JobFieldValue

    since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    jobs = {j.id: j for j in db.query(Job).filter(Job.tenant_id == tenant_id, Job.created_at >= since).all()}
    vals: dict[str, dict[str, str]] = defaultdict(dict)
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(list(jobs) or [""]),
                                             JobFieldValue.label_name.in_((NAME_LABEL, BRANCH_LABEL) + DOC_NAME_LABELS),
                                             JobFieldValue.row_index.is_(None)).all():
        v = _value(fv)
        if v:
            vals[fv.job_id].setdefault(fv.label_name, v)
    finals: dict[str, dict] = {}
    for s in db.query(ErpJobSnapshot).filter(ErpJobSnapshot.tenant_id == tenant_id, ErpJobSnapshot.kind == "final",
                                             ErpJobSnapshot.job_id.in_(list(jobs) or [""])).all():
        job_part = (s.fields or {}).get("job") if isinstance(s.fields, dict) else None
        if isinstance(job_part, dict):
            finals[s.job_id] = job_part
    by_doc: dict[str, Counter] = defaultdict(Counter)
    by_name: dict[str, Counter] = defaultdict(Counter)
    for jid, j in jobs.items():
        v = vals[jid]
        doc = next((v[lab] for lab in DOC_NAME_LABELS if v.get(lab)), "")
        if jid in finals:
            name = str(finals[jid].get(NAME_LABEL) or "").strip()
            branch = str(finals[jid].get(BRANCH_LABEL) or "").strip()
        else:
            captured = (j.erp_captured or {}).get("ERP_Job_No")
            if "/" not in str((captured.get("value") if isinstance(captured, dict) else captured) or ""):
                continue                                  # never went into the ERP: says nothing
            name, branch = v.get(NAME_LABEL, ""), v.get(BRANCH_LABEL, "")
        if not name or branch in ("", "0"):
            continue
        by_name[_norm(name)][branch] += 1
        if doc:
            by_doc[_norm_doc(doc)][(name, branch)] += 1
    out = {"by_doc": by_doc, "by_name": by_name}
    _cache[tenant_id] = (time.time(), out)
    return out


def _clear(counter: Counter) -> tuple[object, int, int] | None:
    total = sum(counter.values())
    if not total:
        return None
    top, n = counter.most_common(1)[0]
    return (top, n, total) if n >= MIN_SEEN and n / total >= MIN_SHARE else None


def learned_party(db, tenant_id: str, doc_name: str | None) -> tuple[str, str, int] | None:
    """(ERP name, branch, times seen) for what the documents call the party, when clear."""
    if not (doc_name or "").strip():
        return None
    got = _clear(build(db, tenant_id)["by_doc"].get(_norm_doc(doc_name), Counter()))
    if not got:
        return None
    (name, branch), n, _total = got
    return name, branch, n


def learned_branch(db, tenant_id: str, erp_name: str | None) -> tuple[str, int] | None:
    """(branch, times seen) that clearly went in for this ERP name."""
    got = _clear(build(db, tenant_id)["by_name"].get(_norm(erp_name), Counter()))
    return (got[0], got[1]) if got else None


def in_options(value: str | None, options) -> str | None:
    """The option exactly matching the learned value (case / spaces ignored), else None."""
    want = _norm(value)
    for o in options or []:
        ov = str(o.get("value") if isinstance(o, dict) else o or "").strip()
        if want and _norm(ov) == want:
            return ov
    return None
