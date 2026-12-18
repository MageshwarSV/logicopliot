"""My work (Cargora AI app, 19 Dec 2026): which jobs an operator follows on the phone.

Each operator picks, freely and on the phone, the Shipment Types, branches and clients they work on
(several of each; none = any). It is the same rule as Job Owners (User.job_owner_rule,
app/core/job_owner.py), so the picks also decide who owns a new job that arrives with no owner.

Decided 19 Dec 2026:
  * No manager approval - the operator chooses.
  * Everyone whose picks fit a job sees it (no "Take it" button); the job's owner always sees it.
  * Before they pick anything = what they can do today: the Shipment Types of their login
    (User.assigned_modes), all branches, all clients.
  * A manager / customer admin sees every job of the company.
  * The Shipment Types offered are only those the login is allowed (assigned_modes, when set).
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
        self.lead = user.role in LEAD_ROLES
        self.rule, self.chosen = effective(user)
        self.facts: dict[str, dict] = {}
        self.modes: dict[str, str] = {}

    def facts_of(self, job) -> dict:
        from app.core.job_owner import job_facts

        if job.id not in self.facts:
            self.facts[job.id] = job_facts(self.db, job)
        return self.facts[job.id]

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
