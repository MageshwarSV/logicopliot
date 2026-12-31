"""Super Admin > Mail intake: a customer's own mailboxes that Cargora reads for pre-alerts, the rules
that decide which mails are copied into which Cargora mailbox, and the log of every mail looked at.
The job itself: app/core/mail_intake.py. Super Admin only - it holds mailbox passwords."""
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.mail_intake import MailIntakeLog, MailIntakeRule, MailIntakeSource, MailRuleSuggestion
from app.models.user import SUPER_ADMIN, User
from app.schemas.mail_intake import (IgnoreTestIn, IntakeLogOut, IntakeRuleIn, IntakeRuleOut, IntakeRuleUpdate, IntakeSourceIn,
                                     IntakeSourceOut, IntakeSourceUpdate, RuleSuggestionApprove, RuleSuggestionOut)

router = APIRouter(prefix="/mail-intake", tags=["mail intake"])
_testing: set[str] = set()      # sources with a "test on past days" running in this process


def _source_out(db: Session, s: MailIntakeSource) -> IntakeSourceOut:
    from app.models.tenant import Tenant

    out = IntakeSourceOut.model_validate(s)
    t = db.get(Tenant, s.tenant_id)
    out.tenant_name = t.name if t else None
    out.rules = db.query(func.count(MailIntakeRule.id)).filter(MailIntakeRule.source_id == s.id).scalar() or 0
    box_ids = {r.destination_mailbox_id for r in db.query(MailIntakeRule.destination_mailbox_id)
               .filter(MailIntakeRule.source_id == s.id, MailIntakeRule.active.is_(True))}
    out.forward_to = sorted(b.email for b in db.query(ConnectedMailbox).filter(ConnectedMailbox.id.in_(box_ids))) if box_ids else []
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    rows = (db.query(MailIntakeLog.decision, func.count(MailIntakeLog.id))
            .filter(MailIntakeLog.source_id == s.id, MailIntakeLog.created_at >= since).group_by(MailIntakeLog.decision).all())
    d = dict(rows)
    out.forwarded_today, out.watch_today = d.get("forwarded", 0), d.get("watch", 0)
    out.possible_misses_today = (db.query(func.count(MailIntakeLog.id))
                                 .filter(MailIntakeLog.source_id == s.id, MailIntakeLog.created_at >= since,
                                         MailIntakeLog.flag == "new_number").scalar() or 0)
    out.ai_today = dict(db.query(MailIntakeLog.ai_answer, func.count(MailIntakeLog.id))
                        .filter(MailIntakeLog.source_id == s.id, MailIntakeLog.created_at >= since,
                                MailIntakeLog.ai_answer != "").group_by(MailIntakeLog.ai_answer).all())
    out.suggestions_open = (db.query(func.count(MailRuleSuggestion.id))
                            .filter(MailRuleSuggestion.source_id == s.id, MailRuleSuggestion.status == "open").scalar() or 0)
    if s.id in _testing:
        out.last_test = {**(s.last_test or {}), "running": True}
    from app.core.mail_intake import approval_state, rule_state, waiting_rows

    out.approval = approval_state(db, s)
    out.rules_waiting = sum(1 for r in db.query(MailIntakeRule).filter(MailIntakeRule.source_id == s.id,
                                                                       MailIntakeRule.active.is_(True))
                            if rule_state(r) in ("new", "changed"))
    out.waiting_mails = waiting_rows(db, s.id).count()
    return out


def _rule_out(db: Session, r: MailIntakeRule, last: dict | None = None) -> IntakeRuleOut:
    from app.core import mail_ai
    from app.core.mail_intake import _aware, rule_state, waiting_rows

    out = IntakeRuleOut.model_validate(r)
    box = db.get(ConnectedMailbox, r.destination_mailbox_id)
    out.destination_email = box.email if box else None
    out.approval = rule_state(r)
    out.waiting_mails = waiting_rows(db, r.source_id, r.id).count()
    if r.approved_version and out.approval == "changed":
        old = db.get(ConnectedMailbox, r.approved_version.get("destination_mailbox_id"))
        out.approved_destination_email = old.email if old else None
    out.last_match_at = (last if last is not None else mail_ai.last_match(db, [r.id])).get(r.id)
    month_ago = datetime.now(timezone.utc) - timedelta(days=mail_ai.QUIET_DAYS)
    out.quiet = bool(out.approval == "approved" and (_aware(r.created_at) or month_ago) <= month_ago
                     and (out.last_match_at is None or _aware(out.last_match_at) < month_ago))
    return out



def start_moment(*, switching_on: bool, current, given, now=None):
    """What "Start pulling from" becomes, or None to leave it as it is.

    Switching a mailbox On with no starting moment means "every mail in it, however old" - a
    shipment filed weeks ago comes back as a new job and the ERP refuses it one by one ("A job
    already exists for the Importer ..."; 4S, 24 Dec 2026, mail of the 18th). Somebody
    switching a mailbox on means from now, so that is what it gets. A moment already set, or
    one given in the same breath, is never moved.
    """
    if not switching_on or current is not None or given:
        return None
    return now or datetime.now(timezone.utc)


def check_switched_on(old: str | None, new: str | None) -> bool:
    """The shipment check or AI check starts doing something it did not do before (off -> watch / on, watch -> on):
    then the moment it works from is set again. On -> Watch or Off asks nothing."""
    rank = {"off": 0, "watch": 1, "on": 2}
    return rank.get(new or "off", 0) > rank.get(old or "off", 0)


def _source_or_404(db: Session, source_id: str) -> MailIntakeSource:
    s = db.get(MailIntakeSource, source_id)
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source mailbox not found")
    return s


def _box_type(db: Session, box: ConnectedMailbox) -> str | None:
    """A Cargora mailbox's shipment type: its template's mode (None = no template picked yet)."""
    from app.models.template_group import TemplateGroup

    g = db.get(TemplateGroup, box.group_id) if box.group_id else None
    return (g.mode or None) if g else None


def _check_destination(db: Session, source: MailIntakeSource, mailbox_id: str) -> None:
    box = db.get(ConnectedMailbox, mailbox_id)
    if box is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cargora mailbox not found")
    if box.tenant_id != source.tenant_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That Cargora mailbox belongs to another customer.")
    from app.models.mail_intake import SEVERAL

    want = source.shipment_type
    if want:
        got = _box_type(db, box)
        if want == SEVERAL:
            # each rule says where: any of the customer's Cargora mailboxes, as long as it has a template
            if got is None:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail=f"{box.email} has no template yet - pick it on the Email Puller page first.")
            return
        if got is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"{box.email} has no template yet, so its shipment type is unknown - pick its "
                                       f"{want} template on the Email Puller page first.")
        if got != want:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"{source.email} carries {want} mail, but {box.email} is a {got} mailbox.")


@router.get("/destinations")
def list_destinations(tenant_id: str | None = None, db: Session = Depends(get_db),
                      _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    """The Cargora mailboxes rules can copy into, with their template and its shipment type - the Add
    dialog shows where a shipment type's mail will go, and a rule offers only the matching ones."""
    from app.models.template_group import TemplateGroup

    q = db.query(ConnectedMailbox).filter(ConnectedMailbox.tenant_id.isnot(None))
    if tenant_id:
        q = q.filter(ConnectedMailbox.tenant_id == tenant_id)
    groups = {g.id: g for g in db.query(TemplateGroup).all()}
    out = []
    for b in q.order_by(ConnectedMailbox.email).all():
        g = groups.get(b.group_id) if b.group_id else None
        out.append({"id": b.id, "email": b.email, "tenant_id": b.tenant_id, "group_id": b.group_id,
                    "group_name": g.name if g else None, "shipment_type": (g.mode or None) if g else None})
    return out


# --------------------------------------------------------------------------------- master switch

@router.get("/switch")
def get_switch(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """The master switch: on / off for every customer mailbox, who changed it and when, and how often
    the automatic check runs (MAIL_INTAKE_MINUTES on the server; 0 = no automatic check)."""
    from app.core import mail_intake

    return mail_intake.switch_out(db)


@router.put("/switch")
def put_switch(payload: dict, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.core import mail_intake

    return mail_intake.set_on(db, bool(payload.get("on")), user.full_name or user.email)


# --------------------------------------------------------------------------------- sources

@router.get("/sources", response_model=list[IntakeSourceOut])
def list_sources(tenant_id: str | None = None, db: Session = Depends(get_db),
                 _: User = Depends(require_role(SUPER_ADMIN))) -> list[IntakeSourceOut]:
    """Source mailboxes (one customer, or all), with today's forwarded / would-forward counts."""
    q = db.query(MailIntakeSource)
    if tenant_id:
        q = q.filter(MailIntakeSource.tenant_id == tenant_id)
    return [_source_out(db, s) for s in q.order_by(MailIntakeSource.created_at).all()]


@router.post("/sources", response_model=IntakeSourceOut, status_code=status.HTTP_201_CREATED)
def add_source(payload: IntakeSourceIn, db: Session = Depends(get_db),
               _: User = Depends(require_role(SUPER_ADMIN))) -> IntakeSourceOut:
    """Test the login now (the same live IMAP check the email puller uses, every Zoho region), then save.
    It starts in the mode given (Watch only by default: it decides and logs, and copies nothing until
    switched on), with its own interval and start date and time when given."""
    from app.api.v1.users import _detect_and_verify_mailbox, _normalize_app_password, _verify_mailbox
    from app.models.tenant import Tenant

    if db.get(Tenant, payload.tenant_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    email = str(payload.email).lower()
    if db.query(MailIntakeSource).filter(MailIntakeSource.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{email} is already a source mailbox.")
    if db.query(ConnectedMailbox).filter(func.lower(ConnectedMailbox.email) == email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"{email} is one of Cargora's own mailboxes - a source is the customer's mailbox.")
    pw = _normalize_app_password(payload.app_password)
    if payload.provider:
        provider, host = payload.provider, _verify_mailbox(payload.provider, email, pw)
    else:
        provider, host = _detect_and_verify_mailbox(email, pw)
    s = MailIntakeSource(tenant_id=payload.tenant_id, name=" ".join(payload.name.split())[:255], email=email,
                         provider=provider, host=host,
                         app_password_encrypted=encrypt_secret(pw), mode=payload.mode, folder="INBOX",
                         shipment_type=payload.shipment_type,
                         check_every_minutes=payload.check_every_minutes or None, start_from=payload.start_from)
    db.add(s)
    db.commit()
    db.refresh(s)
    return _source_out(db, s)


@router.patch("/sources/{source_id}", response_model=IntakeSourceOut)
def update_source(source_id: str, payload: IntakeSourceUpdate, db: Session = Depends(get_db),
                  _: User = Depends(require_role(SUPER_ADMIN))) -> IntakeSourceOut:
    """Its name, watch / on / paused, how often it is checked, from when it reads, its shipment type, or a new app
    password (tested)."""
    from app.api.v1.users import _normalize_app_password, _verify_mailbox

    s = _source_or_404(db, source_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        s.name = " ".join(data["name"].split())[:255]
    if data.get("app_password"):
        pw = _normalize_app_password(data["app_password"])
        s.host = _verify_mailbox(s.provider, s.email, pw)
        s.app_password_encrypted = encrypt_secret(pw)
        s.last_error = None
    if data.get("mode"):
        from app.core.mail_intake import approval_state

        if data["mode"] == "on" and s.mode != "on" and approval_state(db, s) == "none":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="Approve at least one rule first: check it on the Approval tab, then approve it.")
        s.mode = data["mode"]
    if data.get("shipment_type") and data["shipment_type"] != s.shipment_type:
        old = s.shipment_type
        s.shipment_type = data["shipment_type"]
        try:
            for r in db.query(MailIntakeRule).filter(MailIntakeRule.source_id == s.id, MailIntakeRule.active.is_(True)):
                _check_destination(db, s, r.destination_mailbox_id)
        except HTTPException as exc:
            s.shipment_type = old
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"A rule still forwards elsewhere ({exc.detail}) - change or switch off that rule first.")
    checks_from = data.get("checks_from")
    if checks_from is not None and checks_from.tzinfo is None:
        checks_from = checks_from.replace(tzinfo=timezone.utc)
    read_again = None
    for check in ("shipment_check", "ai_check"):
        if not data.get(check):
            continue
        if check_switched_on(getattr(s, check), data[check]):
            from app.core.mail_intake import _aware

            now = datetime.now(timezone.utc)
            if checks_from is not None and s.start_from is not None and checks_from < _aware(s.start_from):
                db.rollback()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail="This mailbox starts later than that (Start pulling from) - pick a later time.")
            setattr(s, f"{check}_from", checks_from or now)
            if checks_from is not None and checks_from < now - timedelta(minutes=1):
                read_again = checks_from
        setattr(s, check, data[check])
    if data.get("reply_needs_invoice") is not None:
        s.reply_needs_invoice = data["reply_needs_invoice"]
    if data.get("ignore_list") is not None:
        s.ignore_list = data["ignore_list"]
    if "check_every_minutes" in data:
        s.check_every_minutes = data["check_every_minutes"] or None
    moment = start_moment(switching_on=data.get("mode") == "on",
                          current=s.start_from, given=data.get("start_from"))
    if moment is not None:
        s.start_from = moment
    if data.get("start_from") or data.get("clear_start"):
        # read from this moment (again): the next check finds the first mail from then on; each mail is
        # still handled once (the log), so nothing already copied is copied twice
        s.start_from = None if data.get("clear_start") else data["start_from"]
        s.last_uid = None
    if read_again is not None:
        # a check switched on from a time in the past: the mails skipped since then are judged again at the next
        # check, now with it on. What was already forwarded is never copied twice.
        from app.core.mail_intake import recheck_from

        recheck_from(db, s, read_again)
    db.commit()
    db.refresh(s)
    return _source_out(db, s)


@router.post("/sources/{source_id}/ignore-test")
def ignore_test(source_id: str, payload: IgnoreTestIn, db: Session = Depends(get_db),
                _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Read-only: what this ignore list would have stopped in the mailbox's log of the last days - how many mails,
    and every one of them that was sent on to Cargora (a rule or the AI check took it). Check those before saving:
    a real pre-alert among them would be missed. Reads only the log - no mail is downloaded, no AI is asked."""
    from app.core.mail_intake import ignored

    s = _source_or_404(db, source_id)
    days = max(1, min(int(payload.days or 30), 60))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    out: dict = {"days": days, "looked": 0, "would_ignore": 0, "by_entry": {}, "was_sent_on": [], "examples": []}
    for row in (db.query(MailIntakeLog).filter(MailIntakeLog.source_id == s.id, MailIntakeLog.created_at >= since)
                .order_by(MailIntakeLog.created_at.desc())):
        out["looked"] += 1
        why = ignored(payload.ignore_list, row.sender, row.subject)
        if not why:
            continue
        out["would_ignore"] += 1
        out["by_entry"][why] = out["by_entry"].get(why, 0) + 1
        item = {"at": row.created_at.isoformat(), "sender": row.sender, "subject": row.subject[:200],
                "decision": row.decision, "rule": row.rule_name, "why": why}
        if row.decision in ("forwarded", "watch", "waiting"):
            out["was_sent_on"].append(item)
        elif len(out["examples"]) < 20:
            out["examples"].append(item)
    out["was_sent_on"] = out["was_sent_on"][:100]
    return out


@router.post("/sources/{source_id}/recheck")
def recheck(source_id: str, payload: dict, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Re-check from a time: today's rules again over the mail since then (skipped ones too); then one check
    runs at once when the mailbox is on and email pulling is on. Forwarded mails are never copied twice."""
    from app.core import mail_intake

    s = _source_or_404(db, source_id)
    try:
        since = datetime.fromisoformat(str(payload.get("since") or "").replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give the time to re-check from.")
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    if since > datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The re-check time is in the future.")
    cleared = mail_intake.recheck_from(db, s, since)
    out: dict = {"cleared": cleared, "checked": None}
    if s.mode != "paused" and mail_intake.is_on(db):
        try:
            with mail_intake._check_lock:
                out["checked"] = mail_intake.check_source(db, s)
        except Exception as exc:  # noqa: BLE001 - the re-check is set; the next scheduled check does it
            db.rollback()
            out["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return out


@router.get("/sources/{source_id}/approval")
def approval_summary(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """What there is to approve: the mailbox, from when and how often it is read, every active rule with its own
    approval (approved / new / changed - with the approved copy to compare), how many mails each is waiting to
    forward, and the latest Test on past days."""
    from app.core.mail_intake import approval_state

    s = _source_or_404(db, source_id)
    rules = (db.query(MailIntakeRule).filter(MailIntakeRule.source_id == s.id, MailIntakeRule.active.is_(True))
             .order_by(MailIntakeRule.priority, MailIntakeRule.created_at).all())
    t = s.last_test or {}
    return {"source": s.email, "mode": s.mode, "start_from": s.start_from.isoformat() if s.start_from else None,
            "check_every_minutes": s.check_every_minutes, "state": approval_state(db, s),
            "approved_at": s.approved_at.isoformat() if s.approved_at else None, "approved_by": s.approved_by,
            "rules": [_rule_out(db, r).model_dump(mode="json") for r in rules],
            "test": {k: t.get(k) for k in ("at", "days", "inbox", "would_forward", "manual", "manual_caught", "forward_not_manual")}
            if t.get("at") else None}


def _approve_one(db: Session, s: MailIntakeSource, r: MailIntakeRule, by: str, forward: bool) -> dict:
    """Approve one rule as it stands; then its waiting mails are forwarded now (forward=True, the mailbox On and
    email pulling on) or marked not forwarded (forward=False)."""
    from app.core import mail_intake

    mail_intake.approve_rule(db, r, by)
    res: dict = {"rule": r.name, "forwarded": 0, "discarded": 0, "error": None, "left": 0}
    if not mail_intake.waiting_rows(db, s.id, r.id).count():
        return res
    if not forward:
        res["discarded"] = mail_intake.discard_waiting(db, s.id, r.id, f"the rule was approved without them by {by}")
        return res
    if s.mode != "on" or not mail_intake.is_on(db):
        res["left"] = mail_intake.waiting_rows(db, s.id, r.id).count()
        res["error"] = "the mailbox or email pulling is off - the waiting mails are forwarded when you approve again with it on"
        return res
    try:
        with mail_intake._check_lock:
            res.update(mail_intake.forward_waiting(db, s, r, by))
    except Exception as exc:  # noqa: BLE001 - the approval stands; the mails stay waiting
        db.rollback()
        res["error"] = f"{type(exc).__name__}: {exc}"[:300]
        res["left"] = mail_intake.waiting_rows(db, s.id, r.id).count()
    return res


@router.post("/rules/{rule_id}/approve")
def approve_rule(rule_id: str, payload: dict | None = None, db: Session = Depends(get_db),
                 user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Approve this one rule as it stands now; every other rule keeps forwarding as before. forward_waiting
    (default true): also forward the mails it matched while it waited; false = they are not forwarded."""
    r = db.get(MailIntakeRule, rule_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    if not r.active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Switch the rule on before approving it.")
    s = _source_or_404(db, r.source_id)
    res = _approve_one(db, s, r, user.full_name or user.email, bool((payload or {}).get("forward_waiting", True)))
    db.refresh(r)
    return {**res, "rule_out": _rule_out(db, r).model_dump(mode="json"), "source": _source_out(db, s).model_dump(mode="json")}


@router.post("/sources/{source_id}/approve", response_model=IntakeSourceOut)
def approve_forwarding(source_id: str, payload: dict | None = None, db: Session = Depends(get_db),
                       user: User = Depends(require_role(SUPER_ADMIN))) -> IntakeSourceOut:
    """Approve every rule waiting for approval and switch the mailbox On (a new mailbox's first approval).
    forward_waiting (default false) as for one rule."""
    from app.core.mail_intake import rule_state

    s = _source_or_404(db, source_id)
    rules = db.query(MailIntakeRule).filter(MailIntakeRule.source_id == s.id, MailIntakeRule.active.is_(True)).all()
    if not rules:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Add an active rule before approving.")
    by, forward = user.full_name or user.email, bool((payload or {}).get("forward_waiting", False))
    if s.mode == "watch":
        s.mode = "on"
        moment = start_moment(switching_on=True, current=s.start_from, given=None)
        if moment is not None:
            s.start_from = moment
        db.commit()
    for r in rules:
        if rule_state(r) in ("new", "changed"):
            _approve_one(db, s, r, by, forward)
    db.refresh(s)
    return _source_out(db, s)


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> None:
    """Remove a source with its rules and log (the customer's mailbox itself is not touched)."""
    s = _source_or_404(db, source_id)
    db.query(MailIntakeLog).filter(MailIntakeLog.source_id == s.id).delete()
    db.query(MailIntakeRule).filter(MailIntakeRule.source_id == s.id).delete()
    db.delete(s)
    db.commit()


@router.post("/sources/{source_id}/check")
def check_now(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Check this source once, now (in its current mode: watch logs only, on copies)."""
    from app.core import mail_intake

    s = _source_or_404(db, source_id)
    if not mail_intake.is_on(db):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Mail intake is switched off - turn it on at the top of this page first.")
    if s.mode == "paused":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This source is paused.")
    try:
        with mail_intake._check_lock:
            return mail_intake.check_source(db, s)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        s = db.get(MailIntakeSource, source_id)
        s.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=s.last_error) from exc


@router.post("/sources/{source_id}/test", status_code=status.HTTP_202_ACCEPTED)
def test_past(source_id: str, days: int = Query(30, ge=1, le=60), db: Session = Depends(get_db),
              _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Run the rules over the last `days` of mail, read-only, and compare with what was forwarded by hand.
    Runs in the background (a month of mail takes a few minutes); the result appears on the source."""
    from app.core import mail_intake
    from app.db.session import SessionLocal

    _source_or_404(db, source_id)
    if source_id in _testing:
        return {"running": True}
    _testing.add(source_id)

    def _run():
        tdb = SessionLocal()
        try:
            src = tdb.get(MailIntakeSource, source_id)
            mail_intake.test_source(tdb, src, days)
        except Exception as exc:  # noqa: BLE001
            tdb.rollback()
            src = tdb.get(MailIntakeSource, source_id)
            if src is not None:
                src.last_test = {"error": f"{type(exc).__name__}: {exc}"[:500], "at": datetime.now(timezone.utc).isoformat()}
                tdb.commit()
        finally:
            _testing.discard(source_id)
            tdb.close()

    threading.Thread(target=_run, daemon=True, name=f"mail-intake-test-{source_id[:8]}").start()
    return {"running": True}


# --------------------------------------------------------------------------------- rules

@router.get("/rules", response_model=list[IntakeRuleOut])
def list_rules(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> list[IntakeRuleOut]:
    rows = (db.query(MailIntakeRule).filter(MailIntakeRule.source_id == source_id)
            .order_by(MailIntakeRule.priority, MailIntakeRule.created_at).all())
    from app.core.mail_ai import last_match

    last = last_match(db, [r.id for r in rows])
    return [_rule_out(db, r, last) for r in rows]


def _set_each_mail_new(r: MailIntakeRule, on: bool | None) -> None:
    """Switched on: remember the moment, so only mail dated from now on is treated as new - mail that
    arrived before (already forwarded by hand) is never sent again. Saving the rule again while it is on
    keeps the first moment. Off: cleared."""
    from app.core.mail_intake import _now

    if on is None:
        return
    if not on:
        r.each_mail_new_from = None
    elif r.each_mail_new_from is None:
        r.each_mail_new_from = _now()


@router.post("/rules", response_model=IntakeRuleOut, status_code=status.HTTP_201_CREATED)
def add_rule(payload: IntakeRuleIn, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> IntakeRuleOut:
    """A rule needs at least one word to look for - in the subject (must contain / any of) or in
    the BODY (body contains). An empty rule would copy everything; a rule that reads only the
    body is not empty. 4S's Chennai air export mailbox needs that one (23 Dec 2026): its
    subjects are booking references and cargo-movement threads that say nothing about
    documents, and what marks a real one is the body asking 4S to share the checklist."""
    s = _source_or_404(db, payload.source_id)
    _check_destination(db, s, payload.destination_mailbox_id)
    if not (payload.must_contain or payload.any_of or payload.body_contains):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Give at least one word under 'must contain', 'any of' or 'body contains' - otherwise every mail would be copied.")
    data = payload.model_dump()
    each_new = data.pop("each_mail_new", False)
    r = MailIntakeRule(tenant_id=s.tenant_id, **data)
    _set_each_mail_new(r, each_new)
    db.add(r)
    db.commit()
    db.refresh(r)
    return _rule_out(db, r)


@router.patch("/rules/{rule_id}", response_model=IntakeRuleOut)
def update_rule(rule_id: str, payload: IntakeRuleUpdate, db: Session = Depends(get_db),
                _: User = Depends(require_role(SUPER_ADMIN))) -> IntakeRuleOut:
    from app.schemas.mail_intake import _clean_list

    r = db.get(MailIntakeRule, rule_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    data = payload.model_dump(exclude_unset=True)
    if "each_mail_new" in data:
        _set_each_mail_new(r, data.pop("each_mail_new"))
    if data.get("destination_mailbox_id"):
        _check_destination(db, _source_or_404(db, r.source_id), data["destination_mailbox_id"])
    for k in ("must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked", "to_contains",
              "body_contains", "attachment_name_contains"):
        if k in data and data[k] is not None:
            data[k] = _clean_list(data[k])
    for k, v in data.items():
        if v is not None:
            setattr(r, k, v)
    if not (r.must_contain or r.any_of or r.body_contains):
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Give at least one word under 'must contain', 'any of' or 'body contains'.")
    db.commit()
    db.refresh(r)
    if not r.active:
        # switched off: it forwards nothing from now on, and the mails it was waiting to forward are not sent
        from app.core.mail_intake import discard_waiting

        discard_waiting(db, r.source_id, r.id, "the rule was switched off")
    return _rule_out(db, r)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> None:
    r = db.get(MailIntakeRule, rule_id)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    from app.core.mail_intake import discard_waiting

    discard_waiting(db, r.source_id, r.id, "the rule was removed")
    db.delete(r)
    db.commit()


# --------------------------------------------------------------------------------- log

@router.get("/log", response_model=list[IntakeLogOut])
def list_log(source_id: str, decision: str | None = None, q: str | None = None, flag: str | None = None,
             ai: str | None = None,
             since: datetime | None = None, until: datetime | None = None,
             limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db),
             _: User = Depends(require_role(SUPER_ADMIN))) -> list[IntakeLogOut]:
    """Every mail a source's checks looked at, newest first: forwarded / watch / skipped / error, and why.
    `flag`: only the shipment check's same_number / would_hold / new_number (possible missed pre-alerts).
    `since` / `until` limit it to a period (Today, Yesterday, Last 7 days, This month on the screen)."""
    query = db.query(MailIntakeLog).filter(MailIntakeLog.source_id == source_id)
    if since:
        query = query.filter(MailIntakeLog.created_at >= (since if since.tzinfo else since.replace(tzinfo=timezone.utc)))
    if until:
        query = query.filter(MailIntakeLog.created_at < (until if until.tzinfo else until.replace(tzinfo=timezone.utc)))
    if decision:
        query = query.filter(MailIntakeLog.decision == decision)
    if flag:
        query = query.filter(MailIntakeLog.flag == flag)
    if ai:
        query = query.filter(MailIntakeLog.ai_answer == ai)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter((MailIntakeLog.subject.ilike(like)) | (MailIntakeLog.sender.ilike(like)))
    return [IntakeLogOut.model_validate(x) for x in query.order_by(MailIntakeLog.created_at.desc()).limit(limit).all()]


# --------------------------------------------------------------------------------- gap check

def _run_out(g, rows: bool = True) -> dict:
    out = {"id": g.id, "tenant_id": g.tenant_id, "shipment_type": g.shipment_type, "branch": g.branch,
           "date_from": g.date_from.isoformat(), "date_to": g.date_to.isoformat(), "source_ids": g.source_ids or [],
           "run_by": g.run_by, "created_at": g.created_at.isoformat() if g.created_at else None, "totals": g.totals or {}}
    if rows:
        out["rows"] = g.rows or []
    return out


@router.get("/gap-check/options")
def gap_options(tenant_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """What a Gap check can be run on for this customer: the shipment types and branches in its ERP job register,
    its mailboxes, and how fresh the register is (the latest job date read, and how many of the last 7 days' jobs
    carry a HAWB - the robot's read does not always; an uploaded ERP export fills it in)."""
    from app.models.erp_job_register import ErpJobRegister

    reg = db.query(ErpJobRegister.stream, ErpJobRegister.branch).filter(ErpJobRegister.tenant_id == tenant_id).distinct().all()
    latest = db.query(func.max(ErpJobRegister.job_date)).filter(ErpJobRegister.tenant_id == tenant_id).scalar()
    read_at = db.query(func.max(ErpJobRegister.last_seen_at)).filter(ErpJobRegister.tenant_id == tenant_id).scalar()
    coverage = []
    if latest:
        rows = (db.query(ErpJobRegister.stream, func.count(ErpJobRegister.id),
                         func.count(func.nullif(ErpJobRegister.hbl_no, "")))
                .filter(ErpJobRegister.tenant_id == tenant_id, ErpJobRegister.job_date > latest - timedelta(days=7))
                .group_by(ErpJobRegister.stream).all())
        coverage = [{"shipment_type": s or "Unknown", "jobs": n, "with_hawb": h} for s, n, h in rows]
    sources = db.query(MailIntakeSource).filter(MailIntakeSource.tenant_id == tenant_id).order_by(MailIntakeSource.email).all()
    return {"shipment_types": sorted({s for s, _ in reg if s}), "branches": sorted({b for _, b in reg if b}),
            "latest_job_date": latest.isoformat() if latest else None,
            "register_read_at": read_at.isoformat() if read_at else None, "hawb_last_7_days": coverage,
            "mailboxes": [{"id": s.id, "email": s.email, "name": s.name, "shipment_type": s.shipment_type, "mode": s.mode}
                          for s in sources]}


@router.post("/gap-check")
def gap_check(payload: dict, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Run a Gap check: {tenant_id, shipment_type, date_from, date_to, branch?, source_ids?} - the ERP jobs of
    those days against Cargora's jobs, and why each missing one's mail was not made into a job. Saved."""
    from datetime import date

    from app.core import mail_gap_check
    from app.models.tenant import Tenant

    try:
        d_from, d_to = date.fromisoformat(payload["date_from"]), date.fromisoformat(payload["date_to"])
        tenant_id, stype = str(payload["tenant_id"]), str(payload["shipment_type"]).strip()
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Choose the customer, shipment type and both dates.")
    if db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=404, detail="No such customer")
    if d_to < d_from:
        raise HTTPException(status_code=400, detail="The end date is before the start date.")
    if (d_to - d_from).days > 31:
        raise HTTPException(status_code=400, detail="Check at most 31 days at a time.")
    ids = [str(x) for x in (payload.get("source_ids") or [])]
    g = mail_gap_check.run(db, tenant_id, stype, d_from, d_to, branch=str(payload.get("branch") or ""),
                           source_ids=ids or None, by=user.full_name or user.email)
    return _run_out(g)


@router.get("/gap-check/runs")
def gap_runs(tenant_id: str, limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db),
             _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    """This customer's earlier Gap checks, newest first (totals only)."""
    from app.models.mail_intake import MailGapRun

    q = db.query(MailGapRun).filter(MailGapRun.tenant_id == tenant_id).order_by(MailGapRun.created_at.desc()).limit(limit)
    return [_run_out(g, rows=False) for g in q.all()]


@router.get("/gap-check/runs/{run_id}")
def gap_run(run_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.models.mail_intake import MailGapRun

    g = db.get(MailGapRun, run_id)
    if g is None:
        raise HTTPException(status_code=404, detail="Gap check not found")
    return _run_out(g)


@router.post("/log/{log_id}/forward")
def forward_now(log_id: str, payload: dict, db: Session = Depends(get_db),
                user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Forward now one mail the rules did not forward (Gap check): {destination_mailbox_id} - one of the
    customer's Cargora mailboxes. Copied once; the email puller makes the job as for any forwarded mail."""
    from app.core import mail_gap_check, mail_intake

    row = db.get(MailIntakeLog, log_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Mail not found in the log")
    s = _source_or_404(db, row.source_id)
    box = db.get(ConnectedMailbox, str((payload or {}).get("destination_mailbox_id") or ""))
    if box is None or box.tenant_id != s.tenant_id:
        raise HTTPException(status_code=400, detail="Choose one of this customer's Cargora mailboxes.")
    if row.decision not in mail_intake.LATE_DECISIONS:
        raise HTTPException(status_code=409, detail=f"This mail is already {row.decision}.")
    if not mail_intake.is_on(db):
        raise HTTPException(status_code=409, detail="Email pulling is off - switch it on first.")
    if s.mode == "paused":
        raise HTTPException(status_code=409, detail="This mailbox is disabled - enable it first.")
    by = user.full_name or user.email
    with mail_intake._check_lock:
        res = mail_intake.forward_late(db, s, row, box, by)
    if res["forwarded"]:
        mail_gap_check.mark_forwarded(db, log_id, box.email)
    elif res["error"]:
        raise HTTPException(status_code=502, detail=f"Not forwarded: {res['error']}")
    return {"forwarded": res["forwarded"], "destination_email": box.email}


@router.get("/log/{log_id}/suggest-rule")
def suggest_rule(log_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """A starting point for a rule that takes this mail (sender's domain, first subject words) - to check and
    edit in the mailbox's rule form; it forwards only after its own approval."""
    from app.core.mail_gap_check import suggested_rule

    row = db.get(MailIntakeLog, log_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Mail not found in the log")
    return {"source_id": row.source_id, "subject": row.subject, "sender": row.sender,
            **suggested_rule(row.sender, row.subject)}


# ------------------------------------------------------------------------- suggested rules (AI check)

def _suggestion_out(db: Session, g: MailRuleSuggestion) -> RuleSuggestionOut:
    out = RuleSuggestionOut.model_validate(g)
    box = db.get(ConnectedMailbox, g.destination_mailbox_id) if g.destination_mailbox_id else None
    out.destination_email = box.email if box else None
    return out


def _suggestion_or_404(db: Session, suggestion_id: str) -> MailRuleSuggestion:
    g = db.get(MailRuleSuggestion, suggestion_id)
    if g is None:
        raise HTTPException(status_code=404, detail="Suggested rule not found")
    return g


@router.get("/sources/{source_id}/suggestions", response_model=list[RuleSuggestionOut])
def list_suggestions(source_id: str, status_: str = Query("open", alias="status"), db: Session = Depends(get_db),
                     _: User = Depends(require_role(SUPER_ADMIN))) -> list[RuleSuggestionOut]:
    """Suggested rules of one mailbox (open / approved / rejected / all), newest first. Looks for new ones first:
    3+ pre-alerts the AI said yes to (or people forwarded by hand) from one sender with the same subject words."""
    from app.core import mail_ai

    s = _source_or_404(db, source_id)
    mail_ai.refresh_suggestions(db, s)
    q = db.query(MailRuleSuggestion).filter(MailRuleSuggestion.source_id == s.id)
    if status_ != "all":
        q = q.filter(MailRuleSuggestion.status == status_)
    return [_suggestion_out(db, g) for g in q.order_by(MailRuleSuggestion.created_at.desc()).limit(100).all()]


@router.post("/suggestions/{suggestion_id}/test", response_model=RuleSuggestionOut)
def test_suggestion(suggestion_id: str, payload: RuleSuggestionApprove | None = None, db: Session = Depends(get_db),
                    _: User = Depends(require_role(SUPER_ADMIN))) -> RuleSuggestionOut:
    """Test it again on the last 14 days of the log - with changed words / never-words when given (not saved)."""
    from app.core import mail_ai

    g = _suggestion_or_404(db, suggestion_id)
    s = _source_or_404(db, g.source_id)
    p = payload or RuleSuggestionApprove()
    out = _suggestion_out(db, g)
    out.test = mail_ai.test_rule(db, s, list(g.senders_allowed or []),
                                 p.must_contain if p.must_contain is not None else list(g.must_contain or []),
                                 p.never_if if p.never_if is not None else list(g.never_if or []))
    return out


@router.post("/suggestions/{suggestion_id}/approve", response_model=IntakeRuleOut)
def approve_suggestion(suggestion_id: str, payload: RuleSuggestionApprove | None = None, db: Session = Depends(get_db),
                       user: User = Depends(require_role(SUPER_ADMIN))) -> IntakeRuleOut:
    """Add the suggested rule to the mailbox, approved: it forwards from the next check (the mailbox must be On)."""
    from app.core import mail_ai

    g = _suggestion_or_404(db, suggestion_id)
    if g.status != "open":
        raise HTTPException(status_code=409, detail=f"This suggestion is already {g.status}.")
    s = _source_or_404(db, g.source_id)
    p = payload or RuleSuggestionApprove()
    box_id = p.destination_mailbox_id or g.destination_mailbox_id
    if not box_id:
        raise HTTPException(status_code=400, detail="Choose the Cargora mailbox it forwards to.")
    _check_destination(db, s, box_id)
    try:
        rule = mail_ai.approve(db, g, user.full_name or user.email, destination_mailbox_id=box_id,
                               never_if=p.never_if, must_contain=p.must_contain)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _rule_out(db, rule)


@router.post("/suggestions/{suggestion_id}/reject", response_model=RuleSuggestionOut)
def reject_suggestion(suggestion_id: str, db: Session = Depends(get_db),
                      user: User = Depends(require_role(SUPER_ADMIN))) -> RuleSuggestionOut:
    """Not a rule we want: it is never suggested again (same sender and words)."""
    from app.core import mail_ai

    g = _suggestion_or_404(db, suggestion_id)
    if g.status != "open":
        raise HTTPException(status_code=409, detail=f"This suggestion is already {g.status}.")
    mail_ai.reject(db, g, user.full_name or user.email)
    return _suggestion_out(db, g)
