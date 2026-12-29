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
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

NAME_LABEL = "ERP Consignee Name"                       # the screen calls it ERP Importer / Exporter Name
BRANCH_LABEL = "ERP Importer Address / Branch Code"    # ERP Importer / Exporter Branch
DOC_NAME_LABELS = ("Consignee", "consignee_full_name", "Document Importer Name", "consignee_name",
                   "Exporter", "Exporter Name", "exporter_name", "Shipper", "Shipper Name", "shipper_name")


@dataclass(frozen=True)
class Spec:
    """What is learned: documents naming X (doc_labels) -> an ERP master name + branch."""
    kind: str
    name_label: str
    branch_label: str
    doc_labels: tuple
    final_keys: tuple = ()          # (section, name key, branch key) in a final snapshot's fields
    person_only: bool = False       # from jobs: only a value a person chose (an auto pick may be a guess)
    extra: dict = field(default_factory=dict, compare=False, hash=False)


# ERP importer / exporter + branch (the ERP's final data carries both in its "job" fields).
IMPORTER = Spec("importer", NAME_LABEL, BRANCH_LABEL, DOC_NAME_LABELS, ("job", NAME_LABEL, BRANCH_LABEL))
# ERP quotation + branch (2026-12-06). Not in any Excel: the ERP job screen holds it - the learning
# robot saves it as fields["header"]["quotation_name" / "quotation_branch"] (P1, Mageshwar). Until
# then: what a person picked on jobs that went into the ERP ("Erp Entry Name" = ERP Quotation Name).
QUOTATION = Spec("quotation", "Erp Entry Name", "branch_name", ("Quotation Name", "Document Quotation Name"),
                 ("header", "quotation_name", "quotation_branch"), person_only=True)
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


def build(db, tenant_id: str, *, fresh: bool = False, spec: Spec = IMPORTER) -> dict:
    """{"by_doc": {doc_key: Counter((name, branch))}, "by_name": {name_key: Counter(branch)}}."""
    ck = f"{spec.kind}:{tenant_id}"
    hit = _cache.get(ck)
    if hit and not fresh and time.time() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    from app.models.erp_learning import ErpJobSnapshot
    from app.models.job import Job, JobFieldValue

    since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    jobs = {j.id: j for j in db.query(Job).filter(Job.tenant_id == tenant_id, Job.created_at >= since).all()}
    vals: dict[str, dict[str, str]] = defaultdict(dict)
    by_person: set[str] = set()
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(list(jobs) or [""]),
                                             JobFieldValue.label_name.in_((spec.name_label, spec.branch_label) + spec.doc_labels),
                                             JobFieldValue.row_index.is_(None)).all():
        v = _value(fv)
        if v:
            vals[fv.job_id].setdefault(fv.label_name, v)
        if fv.label_name == spec.name_label and (fv.corrected_value or "").strip():
            by_person.add(fv.job_id)
    finals: dict[str, dict] = {}
    section = spec.final_keys[0] if spec.final_keys else ""
    # "final" = the learning robot's download; "seen" = what the ERP extension saw on Save (2026-12-07)
    for s in db.query(ErpJobSnapshot).filter(ErpJobSnapshot.tenant_id == tenant_id, ErpJobSnapshot.kind.in_(("final", "seen")),
                                             ErpJobSnapshot.job_id.in_(list(jobs) or [""])).all():
        part = (s.fields or {}).get(section) if isinstance(s.fields, dict) and section else None
        if isinstance(part, dict) and str(part.get(spec.final_keys[1]) or "").strip():
            finals[s.job_id] = part
    by_doc: dict[str, Counter] = defaultdict(Counter)
    by_name: dict[str, Counter] = defaultdict(Counter)
    for jid, j in jobs.items():
        v = vals[jid]
        doc = next((v[lab] for lab in spec.doc_labels if v.get(lab)), "")
        if jid in finals:
            name = str(finals[jid].get(spec.final_keys[1]) or "").strip()
            branch = str(finals[jid].get(spec.final_keys[2]) or "").strip()
        else:
            captured = (j.erp_captured or {}).get("ERP_Job_No")
            if "/" not in str((captured.get("value") if isinstance(captured, dict) else captured) or ""):
                continue                                  # never went into the ERP: says nothing
            if spec.person_only and jid not in by_person:
                continue                                  # an automatic pick may be a guess
            name, branch = v.get(spec.name_label, ""), v.get(spec.branch_label, "")
        if not name or branch in ("", "0"):
            continue
        by_name[_norm(name)][branch] += 1
        if doc:
            by_doc[_norm_doc(doc)][(name, branch)] += 1
    out = {"by_doc": by_doc, "by_name": by_name}
    _cache[ck] = (time.time(), out)
    return out


def _clear(counter: Counter) -> tuple[object, int, int] | None:
    total = sum(counter.values())
    if not total:
        return None
    top, n = counter.most_common(1)[0]
    return (top, n, total) if n >= MIN_SEEN and n / total >= MIN_SHARE else None


def learned_party(db, tenant_id: str, doc_name: str | None, spec: Spec = IMPORTER) -> tuple[str, str, int] | None:
    """(ERP name, branch, times seen) for what the documents call the party, when clear."""
    if not (doc_name or "").strip():
        return None
    got = _clear(build(db, tenant_id, spec=spec)["by_doc"].get(_norm_doc(doc_name), Counter()))
    if not got:
        return None
    (name, branch), n, _total = got
    return name, branch, n


def learned_branch(db, tenant_id: str, erp_name: str | None, spec: Spec = IMPORTER) -> tuple[str, int] | None:
    """(branch, times seen) that clearly went in for this ERP name."""
    got = _clear(build(db, tenant_id, spec=spec)["by_name"].get(_norm(erp_name), Counter()))
    return (got[0], got[1]) if got else None


LOGIN_MIN_SEEN = 3
LOGIN_MIN_SHARE = 0.9


def learned_login(db, job, branch_field: str, choices) -> tuple[str, str]:
    """(branch, how) of the ERP login this job's party always goes in with, ("", "") when that is not clear.

    For a job whose branch field (Destination) the papers did not fill: 13 jobs of 28 Dec 2026 waited in
    Ready for Review for it, 9 of them Foxconn, which had gone in under Chennai every time. Stricter than
    the importer's own branch above, because a wrong login files the job at another office: at least
    LOGIN_MIN_SEEN jobs and LOGIN_MIN_SHARE of them. The name on the documents first, then the ERP name."""
    from app.models.job import JobFieldValue

    spec = Spec(f"login:{branch_field}", NAME_LABEL, branch_field, DOC_NAME_LABELS)
    have: dict[str, str] = {}
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                                             JobFieldValue.label_name.in_((NAME_LABEL,) + DOC_NAME_LABELS)).all():
        if _value(fv):
            have.setdefault(fv.label_name, _value(fv))
    doc = next((have[lab] for lab in DOC_NAME_LABELS if have.get(lab)), "")
    learned = build(db, job.tenant_id, spec=spec)
    by_doc: Counter = Counter()
    if doc:
        for (_name, branch), n in learned["by_doc"].get(_norm_doc(doc), Counter()).items():
            by_doc[branch] += n
    by_name = learned["by_name"].get(_norm(have.get(NAME_LABEL)), Counter()) if have.get(NAME_LABEL) else Counter()
    for party, counter in ((doc, by_doc), (have.get(NAME_LABEL, ""), by_name)):
        total = sum(counter.values())
        if not total:
            continue
        top, n = counter.most_common(1)[0]
        pick = in_options(top, choices)
        if pick and n >= LOGIN_MIN_SEEN and n / total >= LOGIN_MIN_SHARE:
            return pick, f'{n} of {total} earlier jobs of "{party}" went in with it - check it in the ERP'
        return "", ""              # this party goes in under more than one branch: a person says which
    return "", ""


def in_options(value: str | None, options) -> str | None:
    """The option exactly matching the learned value (case / spaces ignored), else None."""
    want = _norm(value)
    for o in options or []:
        ov = str(o.get("value") if isinstance(o, dict) else o or "").strip()
        if want and _norm(ov) == want:
            return ov
    return None
