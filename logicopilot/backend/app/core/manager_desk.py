"""Clearance, Pending and Track - the managers' screens of the Cargora AI phone app (30 Dec 2026).

A manager does not do the document work: they see how many jobs are open, where they stand and what has
waited too long, so they can ask their team. Everything is read from the ERP job register
(erp_job_register, read from Live IMPEX a few times a day) - every job of the ERP, not only Cargora's.

Where a job stands = the ERP's own "Pending For" word, put into a few stages (STAGES, WORDS). A job is
finished when the ERP has nothing left to wait for (import: an empty word; export: only "Reach at
Destination" left - it has sailed / flown), or when it is no longer in the ERP's Pending Jobs list: its day
and branch were read again and it did not come. Per customer: tenants.manager_app = {"on": true,
"limits": {"be": 7, ...}, "words": {"export": {"reach at destination": "docket"}}}; NULL = off.

Who sees what: users.manager_view, set on Users & Access. Every function takes it as `view` (view_of): None =
the whole company, else only those shipment types and branches - counts, lists and Track alike.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.erp_learning_queue import branch_name
from app.models.erp_job_register import ErpJobRegister as R
from app.models.ooc_copies import OocCopy
from app.models.tenant import Tenant

IST = ZoneInfo("Asia/Kolkata")
DONE = "done"
ALL = "All"                                      # every shipment type the person sees, together
STREAMS = ("Sea Export", "Sea Import", "Air Export", "Air Import")
# side -> (stage, what is waited for, the step once it is over, days before it is late)
STAGES: dict[str, tuple[tuple[str, str, str, int], ...]] = {
    "import": (("be", "BE not filed", "BE filed", 7), ("duty", "Duty not paid", "Duty paid", 3),
               ("ooc", "OOC awaited", "OOC", 5), ("bond", "Not bonded", "Bonded", 7),
               ("delivery", "Not delivered", "Delivered", 7), ("docket", "Docket not closed", "Docket closed", 10)),
    "export": (("sb", "SB not filed", "SB filed", 5), ("goods", "Goods receipt pending", "Goods received", 5),
               ("stuffing", "Stuffing pending", "Stuffed", 7), ("carrier", "Not handed to carrier", "Handed to carrier", 5),
               ("docket", "Docket not closed", "Docket closed", 10)),
}
WORDS: dict[str, dict[str, str]] = {
    "import": {"be filed": "be", "be receipt": "be", "assessed": "duty", "duty paid": "duty", "out of charge": "ooc",
               "bonded": "bond", "do collect": "delivery", "delivery": "delivery", "docket closed": "docket"},
    "export": {"sb filed": "sb", "sb receipt": "sb", "goods receipt": "goods", "assessed": "goods", "stuffing": "stuffing",
               "hand over to carrier": "carrier", "reach at destination": DONE, "docket closed": "docket"},
}
OTHER = ("other", "Other", "Other", 10)          # a word the ERP starts to use one day
GONE_AFTER = timedelta(hours=20)                 # its day was read again this much later, without it
LIST_MAX = 300
BRANCH_NAMES = {"HYD": "Hyderabad", "TUT": "Tuticorin", "COK": "Cochin"}      # besides erp_learning_queue's own


def settings(db: Session, tenant_id: str | None) -> dict:
    t = db.get(Tenant, tenant_id) if tenant_id else None
    return (t.manager_app if t is not None and isinstance(t.manager_app, dict) else None) or {}


def clean_view(raw: dict | None) -> dict | None:
    """{"streams": [...], "branches": [codes]} - no shipment type = nothing set."""
    raw = raw if isinstance(raw, dict) else {}
    st = [s for s in STREAMS if s in (raw.get("streams") or [])]
    br = sorted({str(b).strip().upper() for b in raw.get("branches") or [] if str(b or "").strip()})
    return {"streams": st, "branches": br} if st else None


def view_of(user) -> dict | None:
    """What this person may see here. A Tenant Admin with nothing set: everything. A Manager: nothing."""
    from app.models.user import TENANT_ADMIN

    view = clean_view(user.manager_view)
    return view if view or user.role == TENANT_ADMIN else {"streams": [], "branches": []}


def _seen(q, view: dict | None):
    if view is None:
        return q
    q = q.filter(R.stream.in_(view["streams"]))
    return q.filter(R.branch.in_(view["branches"])) if view["branches"] else q


def side(stream: str) -> str:
    return "export" if "export" in (stream or "").lower() else "import"


def stage_of(stream: str, word: str, number: str, words: dict | None = None) -> str:
    """The stage a job waits at, or "done"."""
    sd = side(stream)
    first = STAGES[sd][0][0]
    w = (word or "").strip().lower()
    if not w:
        return DONE if number else first
    key = {**WORDS[sd], **((words or {}).get(sd) or {})}.get(w, "other")
    if key == first and number:                  # the ERP's word is behind: it has its BE / SB number
        return STAGES[sd][1][0]
    return key


def _utc(d: datetime | None) -> datetime:
    if d is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _today() -> date:
    return datetime.now(IST).date()


def _limits(cfg: dict) -> dict[str, int]:
    out = {k: d for sd in STAGES.values() for k, _, _, d in sd} | {"other": OTHER[3]}
    return out | {k: int(v) for k, v in (cfg.get("limits") or {}).items() if k in out}


def _jobs(db: Session, tenant_id: str, stream: str, branch: str, cfg: dict, view: dict | None = None) -> list[dict]:
    """The register's jobs of one shipment type (and branch) with their stage, days and late."""
    q = db.query(R.erp_job_no, R.job_date, R.branch, R.party_name, R.be_sb_no, R.be_sb_date, R.pending_for,
                 R.report, R.last_seen_at, R.cargora_job_id).filter(R.tenant_id == tenant_id, R.stream == stream)
    q = _seen(q, view)
    if branch:
        q = q.filter(R.branch == branch)
    rows = q.all()
    newest: dict[tuple, datetime] = {}
    for r in rows:
        k = (r.job_date, r.branch)
        newest[k] = max(newest.get(k) or _utc(None), _utc(r.last_seen_at))
    today, limits, first = _today(), _limits(cfg), STAGES[side(stream)][0][0]
    out_of_charge = {n for (n,) in db.query(OocCopy.erp_job_no).filter(
        OocCopy.tenant_id == tenant_id, OocCopy.copy_kind == "ooc", OocCopy.erp_job_no != "")} if first == "be" else set()
    out = []
    for r in rows:
        gone = r.report == "completed" or newest[(r.job_date, r.branch)] - _utc(r.last_seen_at) > GONE_AFTER
        st = DONE if gone else stage_of(stream, r.pending_for, r.be_sb_no, cfg.get("words"))
        if st in ("duty", "ooc") and r.erp_job_no in out_of_charge:       # the customs copy came: the ERP is behind
            st = "delivery"
        since = r.job_date if st == first else (r.be_sb_date or r.job_date)
        days = max((today - since).days, 0) if since else 0
        out.append({"erp_job_no": r.erp_job_no, "job_date": r.job_date, "branch": r.branch, "stream": stream,
                    "client": r.party_name, "number": r.be_sb_no, "stage": st, "days": days, "late": st != DONE and days > limits.get(st, 10),
                    "job_id": r.cargora_job_id, "eta": None})
    if stream == "Sea Import":
        _ship_dates(db, tenant_id, [j for j in out if j["stage"] == first], today)
    return out


def _ship_dates(db: Session, tenant_id: str, jobs: list[dict], today: date) -> None:
    """A sea import job often comes weeks before its ship: with the ETA known, no BE is late only once the
    ship is in."""
    from app.models.job import Job

    ids = [j["job_id"] for j in jobs if j["job_id"]]
    eta: dict[str, str] = {}
    for i in range(0, len(ids), 500):
        eta |= {k: v for k, v in db.query(Job.id, Job.eta_date).filter(Job.tenant_id == tenant_id, Job.id.in_(ids[i:i + 500])) if v}
    for j in jobs:
        try:                                     # "YYYY-MM-DD"
            d = date.fromisoformat(eta.get(j["job_id"] or "") or "")
        except ValueError:
            continue
        j["eta"], j["late"] = d, today > d


def choices(db: Session, tenant_id: str, view: dict | None = None) -> dict:
    """The shipment types and branches the ERP has jobs of, the busiest branch first."""
    seen = _seen(db.query(R.stream, R.branch).filter(R.tenant_id == tenant_id), view).all()
    st, br = Counter(s for s, _ in seen), Counter(b for _, b in seen if b)
    branches = [b for b, _ in br.most_common()]
    return {"streams": [s for s in STREAMS if st.get(s)], "branches": branches,
            "branch_names": {b: branch_name(b, db) or BRANCH_NAMES.get(b, b) for b in branches}}


def _pick(db: Session, tenant_id: str, stream: str, branch: str, view: dict | None) -> tuple[dict, str, str]:
    c = choices(db, tenant_id, view)
    one = c["branches"][0] if len(c["branches"]) == 1 else ""
    if len(c["streams"]) > 1 and stream not in c["streams"]:
        stream = ALL
    elif stream not in c["streams"]:
        stream = (c["streams"] or [""])[0]
    return c, stream, branch if branch in c["branches"] else one


def clearance(db: Session, tenant_id: str, stream: str = "", branch: str = "", view: dict | None = None) -> dict:
    """The Clearance and Pending screens: open jobs, new this month / today, where the open ones stand."""
    cfg = settings(db, tenant_id)
    c, stream, branch = _pick(db, tenant_id, stream, branch, view)
    kinds = c["streams"] if stream == ALL else [stream]
    jobs = [j for s in kinds for j in _jobs(db, tenant_id, s, branch, cfg, view)]
    today, limits, sd = _today(), _limits(cfg), side(stream)
    month1 = today.replace(day=1)
    open_ = [j for j in jobs if j["stage"] != DONE]
    late = [j for j in open_ if j["late"]]
    month = [j for j in jobs if j["job_date"] and month1 <= j["job_date"] <= today]
    order = [s[0] for s in STAGES[sd]]
    stages = []
    for key, label, _, _ in () if stream == ALL else (*STAGES[sd], OTHER):
        mine = [j for j in open_ if j["stage"] == key]
        if not mine and key not in (order[0], order[1]):
            continue
        slow = [j["days"] for j in mine if j["late"]]
        stages.append({"key": key, "label": label, "open": len(mine), "late": len(slow), "limit": limits[key],
                       "oldest": max(slow, default=0)})
    passed = lambda key: sum(1 for j in month if j["stage"] == DONE or (                # noqa: E731
        j["stage"] in order and order.index(j["stage"]) > order.index(key)))
    group = lambda k, names: [{"key": n, "open": sum(1 for j in open_ if j[k] == n),   # noqa: E731
                               "late": sum(1 for j in late if j[k] == n)} for n in names]
    done = [{"label": "SB filed" if sd == "export" else "BE filed", "count": sum(1 for j in month if j["number"])}]
    if stream == ALL:
        done = [{"label": "BE / SB filed", "count": done[0]["count"]}]
    elif sd == "import":
        done.append({"label": "OOC", "count": passed("ooc")})
    done.append({"label": "Finished" if stream == ALL or sd == "import" else "Shipped", "count": sum(1 for j in month if j["stage"] == DONE)})
    read_at = db.query(R.last_seen_at).filter(R.tenant_id == tenant_id).order_by(R.last_seen_at.desc()).limit(1).scalar()
    return {**c, "not_set": view is not None and not view["streams"], "stream": stream, "branch": branch, "open": len(open_), "late": len(late),
            "earlier": sum(1 for j in open_ if j["job_date"] and j["job_date"] < month1),
            "month": len(month), "today": sum(1 for j in month if j["job_date"] == today), "stages": stages,
            "by_stream": group("stream", c["streams"]) if stream == ALL else [],
            "by_branch": group("branch", c["branches"]) if stream == ALL and not branch else [],
            "month_done": done, "clients": [{"name": n, "late": k} for n, k in Counter(j["client"] for j in late if j["client"]).most_common(5)],
            "read_at": _utc(read_at).isoformat() if read_at else None}


def _line(j: dict) -> dict:
    return {**{k: j[k] for k in ("erp_job_no", "client", "branch", "number", "days", "late")},
            "job_date": j["job_date"].isoformat() if j["job_date"] else None, "eta": j["eta"].isoformat() if j["eta"] else None}


def pending(db: Session, tenant_id: str, stage: str, stream: str = "", branch: str = "", late: bool = True,
            view: dict | None = None) -> dict:
    """One stage opened: its jobs, the longest waiting first."""
    _, stream, branch = _pick(db, tenant_id, stream, branch, view)
    label = next((s[1] for s in (*STAGES[side(stream)], OTHER) if s[0] == stage), "")
    jobs = [j for j in _jobs(db, tenant_id, stream, branch, settings(db, tenant_id), view)
            if j["stage"] == stage and (j["late"] or not late)]
    jobs.sort(key=lambda j: (-j["days"], j["erp_job_no"]))
    return {"stage": stage, "label": label, "stream": stream, "branch": branch, "total": len(jobs), "items": [_line(j) for j in jobs[:LIST_MAX]]}


def track(db: Session, tenant_id: str, q: str, view: dict | None = None) -> dict:
    """Shipments by job number, BE / SB, HBL, MBL, invoice or client: each with its steps."""
    words = (q or "").strip()
    if len(words) < 3:
        return {"items": []}
    safe = words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{safe}%"
    cols = (R.erp_job_no, R.be_sb_no, R.hbl_no, R.mbl_no, R.invoice_no, R.party_name)
    rows = (_seen(db.query(R).filter(R.tenant_id == tenant_id, or_(*(c.ilike(like, escape="\\") for c in cols))), view)
            .order_by(R.job_date.desc(), R.erp_job_no.desc()).limit(20).all())
    cfg = settings(db, tenant_id)
    copies = _copy_dates(db, tenant_id, [r.erp_job_no for r in rows])
    owners = _owners(db, tenant_id, [r.cargora_job_id for r in rows if r.cargora_job_id])
    return {"items": [{**_steps(r, cfg, copies.get(r.erp_job_no) or {}, _left_list(db, r)),
                       "owner": owners.get(r.cargora_job_id or "", "")} for r in rows]}


def _left_list(db: Session, r: R) -> bool:
    """The job's day and branch were read again and it did not come (the same rule as in _jobs)."""
    newest = db.query(func.max(R.last_seen_at)).filter(R.tenant_id == r.tenant_id, R.stream == r.stream, R.branch == r.branch,
                                                       R.job_date == r.job_date).scalar()
    return _utc(newest) - _utc(r.last_seen_at) > GONE_AFTER


def _owners(db: Session, tenant_id: str, job_ids: list[str]) -> dict[str, str]:
    from app.models.job import Job
    from app.models.user import User

    if not job_ids:
        return {}
    return {i: n or "" for i, n in db.query(Job.id, User.full_name).join(User, User.id == Job.assigned_operator_id)
            .filter(Job.tenant_id == tenant_id, Job.id.in_(job_ids))}


def _copy_dates(db: Session, tenant_id: str, numbers: list[str]) -> dict[str, dict[str, str]]:
    """When the customs copy (OOC / LEO) of each job came to the company's mailbox."""
    out: dict[str, dict[str, str]] = {}
    if numbers:
        for no, kind, at in db.query(OocCopy.erp_job_no, OocCopy.copy_kind, OocCopy.received_at).filter(
                OocCopy.tenant_id == tenant_id, OocCopy.erp_job_no.in_(numbers)):
            if at:
                out.setdefault(no, {}).setdefault(kind, _utc(at).astimezone(IST).date().isoformat())
    return out


def _steps(r: R, cfg: dict, copies: dict[str, str], left: bool = False) -> dict:
    sd = side(r.stream)
    st = DONE if left or r.report == "completed" else stage_of(r.stream, r.pending_for, r.be_sb_no, cfg.get("words"))
    if st in ("duty", "ooc") and copies.get("ooc"):
        st = "delivery"
    order = [s[0] for s in STAGES[sd]]
    at = len(order) if st == DONE else order.index(st) if st in order else -1
    dates = {order[0]: r.be_sb_date.isoformat() if r.be_sb_date else None, "ooc": copies.get("ooc")}
    steps = [{"label": "Job received", "state": "done", "date": r.job_date.isoformat() if r.job_date else None}]
    for i, (key, _, step, _) in enumerate(STAGES[sd]):
        if key in ("bond", "docket") and st != key:      # only a bonded job is bonded; the docket is their own matter
            continue
        if key == "stuffing" and r.trans_mode == "Air" or key == "carrier" and r.trans_mode == "Sea" and st != key:
            continue
        state = "done" if i < at else "now" if i == at else "next"
        steps.append({"label": step, "state": state, "date": dates.get(key) if state == "done" else None})
    if sd == "export" and copies.get("leo"):
        steps.insert(2, {"label": "LEO", "state": "done", "date": copies["leo"]})
    label = "Finished" if st == DONE else next((s[1] for s in STAGES[sd] if s[0] == st), r.pending_for)
    if sd == "export" and st == DONE:
        label = "Shipped"
    return {"erp_job_no": r.erp_job_no, "client": r.party_name, "stream": r.stream, "branch": r.branch, "number": r.be_sb_no,
            "hbl_no": r.hbl_no, "mbl_no": r.mbl_no, "invoice_no": r.invoice_no, "status": label, "finished": st == DONE,
            "read_at": _utc(r.last_seen_at).isoformat() if r.last_seen_at else None, "steps": steps}


def old_open_days(db: Session, tenant_id: str, before: date, count: int, back_days: int = 120) -> set[date]:
    """The older job dates with a job still open, those read longest ago first - the register's morning
    run reads a few of them again each day, so an old open job does not keep last month's stage."""
    if count <= 0:
        return set()
    words = settings(db, tenant_id).get("words")
    seen: dict[date, datetime] = {}
    for d, stream, word, number, at in db.query(R.job_date, R.stream, R.pending_for, R.be_sb_no, R.last_seen_at).filter(
            R.tenant_id == tenant_id, R.report != "completed", R.job_date < before, R.job_date >= before - timedelta(days=back_days)):
        if d in seen or stage_of(stream, word, number, words) != DONE:
            seen[d] = max(seen.get(d) or _utc(None), _utc(at))
    return set(sorted(seen, key=lambda d: (seen[d], d))[:count])
