"""My work (Cargora AI app, 19 Dec 2026): which jobs an operator follows on the phone.

Each operator picks, freely and on the phone, the Shipment Types, branches and clients they work on
(several of each; none = any). It is the same rule as Job Owners (User.job_owner_rule,
app/core/job_owner.py), so the picks also decide who owns a new job that arrives with no owner.

Decided 19 Dec 2026:
  * No manager approval - the operator chooses.
  * Everyone whose picks fit a job sees it (no "Take it" button); the job's owner always sees it.
  * Before they pick anything = what they can do today: the Shipment Types of their login
    (User.assigned_modes), all branches, all clients.
  * A manager / customer admin sees every job of the company - or, once Users & Access says what they look
    after (User.manager_view, 30 Dec 2026), only those Shipment Types and branches.
  * The Shipment Types offered are only those the login is allowed (assigned_modes, when set).
  * Pushes follow the picks (step 3): "new job in ERP" / "a job needs you" go to the owner and to
    every operator whose picks fit (app/core/operator_todo.py).
  * Managers see who follows what, and the gaps: a Shipment Type at a branch nobody follows
    (team()).
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.job_owner import _ckey, _same_branch, clean_rule, is_empty

LEAD_ROLES = ("manager", "tenant_admin")


def allowed_streams(user) -> list[str]:
    """The login's own Shipment Types (empty = no limit)."""
    return [str(m).strip() for m in (user.assigned_modes or []) if str(m or "").strip()]


def effective(user) -> tuple[dict, bool]:
    """(the picks in force, whether the person chose them). Nothing chosen = today's access."""
    if user.role in LEAD_ROLES:
        from app.core.manager_desk import BRANCH_NAMES, clean_view

        v = clean_view(user.manager_view) or {"streams": [], "branches": []}
        return {"clients": [], "streams": v["streams"], "branches": v["branches"] + [BRANCH_NAMES[b] for b in v["branches"] if b in BRANCH_NAMES]}, bool(v["streams"])
    rule = clean_rule(user.job_owner_rule)
    if not is_empty(rule):
        return rule, True
    return {"clients": [], "branches": [], "streams": allowed_streams(user)}, False


def fits(rule: dict, facts: dict) -> bool:
    """Does a job with these facts {client, branch, stream} fit the picks? An empty part = any."""
    if rule["streams"] and (facts.get("stream") or "").strip().casefold() not in {s.casefold() for s in rule["streams"]}:
        return False
    if rule["branches"] and not any(_same_branch(b, facts.get("branch") or "") for b in rule["branches"]):
        return False
    if rule["clients"]:
        want = _ckey(facts.get("client"))
        if not want or want not in {_ckey(c) for c in rule["clients"]}:
            return False
    return True


class Seer:
    """sees(job) for one person, remembering each job's facts (they cost a few queries)."""

    def __init__(self, db: Session, user):
        self.db, self.user = db, user
        self.rule, self.chosen = effective(user)
        self.lead = user.role in LEAD_ROLES and not self.chosen       # sees the whole company
        self.facts: dict[str, dict] = {}
        self.modes: dict[str, str] = {}

    def facts_of(self, job) -> dict:
        from app.core.job_owner import job_facts

        if job.id not in self.facts:
            self.facts[job.id] = job_facts(self.db, job)
        return self.facts[job.id]

    def prefetch(self, jobs) -> None:
        """Work out the facts of many jobs at once (a few queries instead of a few per job)."""
        from app.core.job_owner import facts_many

        todo = [j for j in jobs if j.id not in self.facts]
        if todo:
            self.facts.update(facts_many(self.db, todo))

    @property
    def needs_facts(self) -> bool:
        """sees() will read a job's client / branch (not only its owner and Shipment Type)."""
        r = self.rule
        return not self.lead and bool(r["branches"] or r["clients"])

    def stream_of(self, job) -> str:
        """The job's Shipment Type - cheap (one read per template group), checked before the rest."""
        from app.models.template_group import TemplateGroup

        gid = job.group_id or ""
        if gid not in self.modes:
            g = self.db.get(TemplateGroup, gid) if gid else None
            self.modes[gid] = (g.mode or "").strip() if g else ""
        return self.modes[gid]

    def owner(self, job) -> str | None:
        return job.assigned_operator_id or job.created_by_id

    def sees(self, job) -> bool:
        if self.lead or self.owner(job) == self.user.id:
            return True
        r = self.rule
        if not (r["streams"] or r["branches"] or r["clients"]):
            return True
        if r["streams"] and self.stream_of(job).casefold() not in {x.casefold() for x in r["streams"]}:
            return False
        if not (r["branches"] or r["clients"]):
            return True
        return fits(r, self.facts_of(job))


def watchers(db: Session, tenant_id: str) -> list[Seer]:
    """A Seer per active operator of the company with a phone, sharing one facts cache."""
    from app.models.operator_app import OperatorDevice
    from app.models.user import OPERATOR, User

    # "has a phone" as IN (...), not JOIN + DISTINCT: Postgres cannot DISTINCT a whole users row (it has json
    # columns), so that query failed and no operator got a To do push (prod, 19-21 Dec 2026).
    users = (db.query(User)
             .filter(User.id.in_(db.query(OperatorDevice.user_id)),
                     User.tenant_id == tenant_id, User.role == OPERATOR, User.is_active.is_(True)).all())
    facts: dict[str, dict] = {}
    modes: dict[str, str] = {}
    out = []
    for u in users:
        x = Seer(db, u)
        x.facts, x.modes = facts, modes
        out.append(x)
    return out


def recipients(job, seers: list[Seer]) -> set[str]:
    """Who hears about this job: its owner, and every operator (with a phone) whose picks fit it."""
    ids = {x.user.id for x in seers if x.sees(job)}
    owner = job.assigned_operator_id or job.created_by_id
    if owner:
        ids.add(owner)
    return ids


def team(db: Session, tenant_id: str) -> dict:
    """For a manager: each operator's picks, and the gaps - a Shipment Type at a branch that no
    operator follows (partly = only for some clients)."""
    from app.api.v1.job_owners import _branches
    from app.core.job_owner import operators
    from app.core.skill_party import streams

    rows = []
    for u in operators(db, tenant_id):
        rule, chosen = effective(u)
        rows.append({"id": u.id, "name": u.full_name or u.email, "chosen": chosen, **rule})
    all_streams = [x["stream"] for x in streams(db, tenant_id)]
    branches = _branches(db, tenant_id) or [""]

    def covers(r: dict, st: str, br: str) -> bool:
        if r["streams"] and st.casefold() not in {x.casefold() for x in r["streams"]}:
            return False
        return not (br and r["branches"]) or any(_same_branch(x, br) for x in r["branches"])

    gaps = []
    for st in all_streams:
        for br in branches:
            fit = [r for r in rows if covers(r, st, br)]
            if not any(not r["clients"] for r in fit):
                gaps.append({"stream": st, "branch": br, "partly": bool(fit)})
    return {"operators": rows, "gaps": gaps}
