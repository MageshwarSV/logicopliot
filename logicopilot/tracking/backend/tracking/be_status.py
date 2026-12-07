"""Bill of Entry status from the ERP (T12).

The ERP (Live IMPEX) keeps every ICEGATE message of a job: on the job's ICEGATE tab, and for all jobs on its
ICEGATE Communicator screen. The host reads those lists (rows of cell texts) and hands them here:

  parse_rows(rows, job_no="")  rows -> messages {job_no, at, transaction, kind, text, error_code}. Works on
                               both lists without relying on column order: the date, the job no., the
                               transaction name and the remarks are recognised by their look. Repeats the ERP
                               marks "(SKIPPED-...)" are left out.
  record(s, tenant_id, msgs)   each message once (be_events) on the customer's shipment with that ERP job no.;
                               the BE no. / date from the acknowledgement fill an empty one; be_status = the
                               furthest stage reached. Returns the new events.
  record_status(...)           the ERP job list's own Status column per job (its latest milestone).
  settings / set_settings      the customer's switch: {"on", "branch"} + when it last ran.
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy.orm import Session

from tracking.models import BeEvent, Shipment, TenantSettings
from tracking.readers.base import IST

# ICEGATE transaction name -> kind. Longest names first ("B/E Ack(Amendment)" before "B/E Ack").
KINDS = (
    ("submit b/e (amendment)", "amend_filed"),
    ("b/e ack(amendment)", "amend_ack"),
    ("b/e ack (amendment)", "amend_ack"),
    ("b/e neg ack", "rejected"),
    ("b/e examination order", "exam"),
    ("b/e ack", "ack"),
    ("b/e qry", "query"),
    ("submit b/e", "filed"),
    ("processed b/e", "assessed"),
    ("out of charge", "ooc"),
    ("gate pass", "gate_pass"),
)
# How far the BE is (the furthest one reached is the shipment's be_status)
STAGES = ("filed", "ack", "assessed", "exam", "ooc", "gate_pass")
LABEL = {"filed": "BE filed", "ack": "BE no. received", "assessed": "Assessed", "exam": "Examination ordered",
         "ooc": "Out of charge", "gate_pass": "Gate pass", "rejected": "BE rejected", "query": "Customs query",
         "amend_filed": "Amendment filed", "amend_ack": "Amendment accepted"}
DEFAULTS = {"on": False, "branch": "Chennai"}

_DATE = re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{4}\s+\d{1,2}:\d{2}(:\d{2})?(\s*[AP]M)?(\.\.\.)?$", re.I)
_JOB = re.compile(r"^[A-Z]{2,5}/[A-Z]{1,4}/\w+/\d{2}-\d{2}$")
_CODE = re.compile(r"^\d{2,4}$")
_REMARK = re.compile(r"=|received|submitted|reason|query|order|skipped|processed", re.I)   # ICEGATE's own words
_BE = re.compile(r"BE\s*No\.?\s*=\s*-?(\d{5,8})", re.I)
_BEDT = re.compile(r"BE\s*Date\s*=\s*(\d{1,2}-[A-Za-z]{3}-\d{4})", re.I)


def job_key(no: str) -> str:
    return re.sub(r"\s+", "", no or "").upper()


def kind_of(transaction: str) -> str:
    t = re.sub(r"\s+", " ", (transaction or "").strip().lower())
    return next((k for name, k in KINDS if t.startswith(name)), "")


def _at(text: str) -> datetime | None:
    v = re.sub(r"\.\.\.$", "", text.strip())
    for fmt in ("%d-%b-%Y %I:%M:%S %p", "%d-%b-%Y %I:%M %p", "%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            return datetime.strptime(v, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def parse_rows(rows: list[list[str]], job_no: str = "") -> list[dict]:
    out = []
    for row in rows or []:
        cells = [str(c or "").strip() for c in row]
        at = next((_at(c) for c in cells if _DATE.match(c)), None)
        # the transaction column holds just the name; a remark may start with the same words ("Out of Charge
        # received ...") and comes first on the Communicator screen - so the SHORTEST matching cell
        trans = min((c for c in cells if kind_of(c)), key=len, default="")
        if at is None or not trans:
            continue
        job = next((job_key(c) for c in cells if _JOB.match(job_key(c))), job_key(job_no))
        if not job:
            continue
        skip = {trans, "View", "Download", "Query Reply"}
        rest = [c for c in cells if c and c not in skip and not _DATE.match(c) and not _JOB.match(job_key(c))]
        words = [c for c in rest if not _CODE.match(c) and _REMARK.search(c)]
        text = max(words or [c for c in rest if not _CODE.match(c)], key=len, default="")
        if text.upper().startswith("(SKIPPED"):
            continue
        code = next((c for c in rest if _CODE.match(c)), "")
        out.append({"job_no": job, "at": at, "transaction": trans, "kind": kind_of(trans), "text": text[:1000],
                    "error_code": code})
    return out


def _rank(kind: str) -> int:
    return STAGES.index(kind) if kind in STAGES else -1


def record(s: Session, tenant_id: str, msgs: list[dict], commit: bool = True) -> list[BeEvent]:
    by_job: dict[str, list[Shipment]] = {}
    for sh in s.query(Shipment).filter(Shipment.tenant_id == tenant_id, Shipment.erp_job_no != ""):
        by_job.setdefault(job_key(sh.erp_job_no), []).append(sh)
    have = {k for (k,) in s.query(BeEvent.dedupe_key).filter(BeEvent.tenant_id == tenant_id)}
    new = []
    for m in msgs:
        for sh in by_job.get(m["job_no"], []):
            key = f"{sh.id}|{m['kind']}|{m['at'].isoformat() if m['at'] else ''}|{m['text'][:80]}"[:250]
            if key in have:
                continue
            have.add(key)
            ev = BeEvent(tenant_id=tenant_id, shipment_id=sh.id, erp_job_no=sh.erp_job_no, kind=m["kind"],
                         event_at=m["at"], transaction=m["transaction"][:60], text=m["text"],
                         error_code=m["error_code"][:20], dedupe_key=key)
            s.add(ev)
            new.append(ev)
            if m["kind"] in ("ack", "amend_ack") and not sh.be_no:
                be, dt = _BE.search(m["text"]), _BEDT.search(m["text"])
                if be:
                    sh.be_no = be.group(1)
                    if dt:
                        sh.be_date = datetime.strptime(dt.group(1), "%d-%b-%Y").date().isoformat()
            if _rank(m["kind"]) > _rank(sh.be_status):
                sh.be_status, sh.be_status_at = m["kind"], m["at"]
    if commit:
        s.commit()
    return new


def record_status(s: Session, tenant_id: str, statuses: dict[str, str], commit: bool = True) -> int:
    """{ERP job no.: the ERP job list's Status} -> shipments.erp_status. Returns how many changed."""
    want = {job_key(k): (v or "").strip()[:40] for k, v in statuses.items() if v}
    n = 0
    for sh in s.query(Shipment).filter(Shipment.tenant_id == tenant_id, Shipment.erp_job_no != ""):
        v = want.get(job_key(sh.erp_job_no))
        if v and v != sh.erp_status:
            sh.erp_status = v
            n += 1
    if commit:
        s.commit()
    return n


def job_statuses(rows: list[list[str]]) -> dict[str, str]:
    """The ERP Import Job list's rows -> {job no.: Status}. The Status is the cell right after the custom house
    ("Chennai Sea", "Chennai Air Cargo" ...) - the list's own column order: Date, Job No, Importer, BE Type,
    Port Of Shipment, Custom House, Status, Provisional Assessment, Duty Under Protest."""
    out = {}
    for row in rows or []:
        cells = [str(c or "").strip() for c in row]
        idx = next((i for i, c in enumerate(cells) if _JOB.match(job_key(c))), None)
        if idx is None or len(cells) < idx + 6:
            continue
        out[job_key(cells[idx])] = cells[idx + 5]
    return out


def settings(s: Session, tenant_id: str) -> dict:
    row = s.get(TenantSettings, tenant_id)
    return {**DEFAULTS, **((row.be_reader if row else None) or {})}


def set_settings(s: Session, tenant_id: str, **changes) -> dict:
    row = s.get(TenantSettings, tenant_id)
    if row is None:
        row = TenantSettings(tenant_id=tenant_id)
        s.add(row)
    row.be_reader = {**DEFAULTS, **(row.be_reader or {}), **changes}
    s.commit()
    return settings(s, tenant_id)


def tenants_on(s: Session) -> list[tuple[str, dict]]:
    """Customers with tracking AND the ERP BE reader switched on."""
    return [(r.tenant_id, {**DEFAULTS, **(r.be_reader or {})}) for r in s.query(TenantSettings).filter(
        TenantSettings.enabled.is_(True)).all() if (r.be_reader or {}).get("on")]
