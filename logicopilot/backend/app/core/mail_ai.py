"""AI check and suggested rules for Mail intake (D + E of the plan "rules first, AI for the rest, AI suggests new
rules", docs/knowledge/decisions/mail-intake-ai-learns-rules.md).

AI check - one switch per customer mailbox: off (default) / watch / on.
  The rules decide first, for free. The AI is asked only about a mail NO rule took that
    * comes from outside the customer (not its own staff, not a Cargora mailbox),
    * is not a reply in a thread already sent on,
    * names no shipment number Cargora already has (a job, or a mail forwarded), and
    * carries real documents (pdf / Excel / Word / zip - a pre-alert without documents makes no job anyway).
  Never about a mail on the mailbox's ignore list (not even downloaded), nor about one a rule for that sender
  refused for a skip word (ARRIVAL, LANDING ...) - a person already said no (mail_intake.refused_by_skip_word).
  It reads the sender, the subject, To / Cc, the attachment NAMES and the start of the body - never the documents
  - and answers: new pre-alert yes / no / unsure, with a reason in a few words. The answer is kept on the log row.
  On (and the mailbox On): a yes is forwarded to the mailbox's one Cargora mailbox. Watch: only logged.
  Unsure: listed for a person (Forward now, or leave it). At most MAX_PER_CHECK mails per check and DAILY_LIMIT
  a day per mailbox are asked.

Suggested rules - from the yes answers and the mails people forwarded by hand.
  3 or more such mails of the last 30 days from one sender domain, with the same first subject words and
  different shipment numbers, that no rule takes today, become a suggested rule: sender domain + those words,
  tested on the last 14 days of the log (what it would forward, and which of those the AI said no to). A person
  approves it (the rule is added, approved, and says where it came from) or rejects it (never suggested again).
  Cargora never adds or widens a rule by itself. Learning never crosses customers: everything is per mailbox.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MODES = ("off", "watch", "on")
ANSWERS = ("yes", "no", "unsure")
MAX_PER_CHECK = 25
DAILY_LIMIT = 300
BODY_CHARS = 1500
SUGGEST_MIN = 3             # yes mails with different shipment numbers before a rule is suggested
SUGGEST_DAYS = 30
TEST_DAYS = 14
QUIET_DAYS = 30             # a rule with no mail for this long is flagged for clean-up
AI_RULE_NAME = "AI check"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------------- AI check

def documents(parts: dict | None) -> list[str]:
    from app.core.mail_intake import DOCUMENT_KINDS

    return [n for n, kind in (parts or {}).get("files", []) if kind in DOCUMENT_KINDS]


def asked_today(db: Session, source_id: str) -> int:
    from sqlalchemy import func

    from app.models.mail_intake import MailIntakeLog

    return db.query(func.count(MailIntakeLog.id)).filter(
        MailIntakeLog.source_id == source_id, MailIntakeLog.ai_answer != "",
        MailIntakeLog.created_at >= _now() - timedelta(hours=24)).scalar() or 0


def destination(db: Session, source) -> object | None:
    """The one Cargora mailbox this customer mailbox's approved rules forward to - where a yes goes. None when
    they forward to several (a person then picks one with Forward now) or none."""
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_intake import MailIntakeRule

    ids = {(r.approved_version or {}).get("destination_mailbox_id") for r in db.query(MailIntakeRule).filter(
        MailIntakeRule.source_id == source.id, MailIntakeRule.active.is_(True)) if r.approved_version}
    ids.discard(None)
    return db.get(ConnectedMailbox, ids.pop()) if len(ids) == 1 else None


_SYSTEM = (
    "You sort the mail of a customs broker / freight forwarder's shared mailbox. Decide if ONE mail is a NEW "
    "pre-alert: an agent, airline, courier, forwarder or shipper telling the broker about a shipment that is coming "
    "and sending its shipping documents - the commercial invoice (with the air waybill / house AWB / bill of "
    "lading, packing list) - so the broker can open a job for it. A job cannot be made without the invoice.\n"
    "Answer \"no\" for an arrival alert / arrival notice, a landing or \"arriving tomorrow\" list, a cargo or "
    "tracking status, or a mail that sends only the air waybill / bill of lading - unless the attachment names "
    "clearly show a commercial invoice too.\n"
    "Answer \"no\" for everything else: replies and questions about a job already open, checklists or drafts for "
    "approval, OOC / BOE / out-of-charge copies, duty or payment mails, the broker's own invoices, delivery or "
    "tracking updates, rate quotes, marketing, newsletters, automatic replies.\n"
    "Answer \"unsure\" when the mail could be either.\n"
    "Reply with JSON only: {\"answer\": \"yes\" | \"no\" | \"unsure\", \"reason\": <at most 15 plain words>}.")


def ask(*, tenant_id: str, customer: str, shipment_type: str, sender: str, sender_name: str, subject: str,
        to: list[str], files: list[str], body: str) -> tuple[str, str]:
    """(answer, reason) - answer "" when the AI could not be asked (no key, an error): the mail then stays
    skipped as before."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    settings = get_settings()
    if not settings.openai_api_key:
        return "", "AI not set up"
    mail = (f"Mailbox: {shipment_type or 'pre-alerts'} of {customer}\nFrom: {sender_name} <{sender}>\n"
            f"To / Cc: {', '.join(to[:8])}\nSubject: {subject}\nAttachments: {', '.join(files[:15]) or 'none'}\n"
            f"Body (start):\n{(body or '')[:BODY_CHARS]}")
    try:
        resp = create_chat_completion_with_retry(
            timeout=30, tenant_id=tenant_id, model=settings.openai_model,
            **reasoning_safe_chat_params(settings.openai_model, temperature=0, max_tokens=120),
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": _SYSTEM}, {"role": "user", "content": mail}])
        data = json.loads(resp.choices[0].message.content or "{}")
    except Exception as exc:  # noqa: BLE001 - the mail simply stays skipped
        logger.warning("mail AI check failed: %s", exc)
        return "", "AI could not be asked"
    answer = str(data.get("answer") or "").strip().lower()
    return (answer if answer in ANSWERS else "unsure"), " ".join(str(data.get("reason") or "").split())[:300]


# ------------------------------------------------------------------------------------- suggested rules

def _domain(sender: str) -> str:
    return (sender or "").rsplit("@", 1)[-1].strip(" >").lower() if "@" in (sender or "") else ""


def _key(rule: dict) -> str:
    return "|".join([*rule["senders_allowed"], *rule["must_contain"]])[:300]


def _signals(db: Session, source) -> list:
    """The mails of the last SUGGEST_DAYS that were pre-alerts no rule took: the AI said yes, or a person
    forwarded it by hand."""
    from app.models.mail_intake import MailIntakeLog

    since = _now() - timedelta(days=SUGGEST_DAYS)
    rows = db.query(MailIntakeLog).filter(MailIntakeLog.source_id == source.id, MailIntakeLog.created_at >= since,
                                          MailIntakeLog.rule_id.is_(None)).order_by(MailIntakeLog.created_at).all()
    return [r for r in rows if r.ai_answer == "yes" or (r.decision == "forwarded" and r.rule_name != AI_RULE_NAME)]


def _never_words(db: Session, source, box_id: str | None) -> list[str]:
    """The never-words of the mailbox's first approved rule for that destination (RE:, BOE COPY ...) - a person
    can still change them before approving."""
    from app.core.mail_intake import _active_rules

    rules = [r for r in _active_rules(db, source) if r.approved_version]
    pick = next((r for r in rules if r.destination_mailbox_id == box_id), rules[0] if rules else None)
    return list(pick.never_if or []) if pick else []


def test_rule(db: Session, source, senders_allowed: list[str], must_contain: list[str], never_if: list[str]) -> dict:
    """What the rule would have taken over the last TEST_DAYS of this mailbox's log (sender and subject only):
    how many mails, how many of them were not forwarded, and the ones the AI said no to."""
    from types import SimpleNamespace

    from app.core.mail_intake import check_rule, rule_view
    from app.models.mail_intake import MailIntakeLog

    view = rule_view(SimpleNamespace(id="test", name="test", destination_mailbox_id="", must_contain=must_contain,
                                     any_of=[], never_if=never_if, senders_allowed=senders_allowed,
                                     senders_blocked=[], each_mail_new_from=None))
    since = _now() - timedelta(days=TEST_DAYS)
    out = {"days": TEST_DAYS, "at": _now().isoformat(), "matches": 0, "already_forwarded": 0, "new": 0,
           "ai_no": [], "examples": []}
    for r in db.query(MailIntakeLog).filter(MailIntakeLog.source_id == source.id, MailIntakeLog.created_at >= since
                                            ).order_by(MailIntakeLog.created_at.desc()):
        if not check_rule(view, r.sender, r.subject)[0]:
            continue
        out["matches"] += 1
        if r.decision == "forwarded":
            out["already_forwarded"] += 1
        else:
            out["new"] += 1
        item = {"log_id": r.id, "sender": r.sender, "subject": r.subject[:200], "decision": r.decision,
                "at": r.created_at.isoformat() if r.created_at else None}
        if r.ai_answer == "no" and len(out["ai_no"]) < 10:
            out["ai_no"].append({**item, "ai_note": r.ai_note})
        if len(out["examples"]) < 10:
            out["examples"].append(item)
    return out


def refresh_suggestions(db: Session, source) -> int:
    """Make the suggested rules the mailbox's recent pre-alerts call for. Returns how many are new."""
    from app.core import shipment_check as sc
    from app.core.mail_gap_check import suggested_rule
    from app.core.mail_intake import _own_addresses, _rules_for, first_match
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_intake import MailRuleSuggestion

    groups: dict[str, dict] = {}
    for r in _signals(db, source):
        rule = suggested_rule(r.sender, r.subject)
        if not rule["senders_allowed"] or not rule["must_contain"]:
            continue
        g = groups.setdefault(_key(rule), {"rule": rule, "rows": [], "shipments": set()})
        g["rows"].append(r)
        g["shipments"].add(frozenset(sc.numbers(r.subject)) or r.subject.upper())
    if not groups:
        return 0
    known = {k for (k,) in db.query(MailRuleSuggestion.key).filter(MailRuleSuggestion.source_id == source.id)}
    live, own = _rules_for(db, source), _own_addresses(db)
    boxes = {b.email.lower(): b.id for b in db.query(ConnectedMailbox).filter(ConnectedMailbox.tenant_id == source.tenant_id)}
    ai_box = destination(db, source)
    made = 0
    for key, g in groups.items():
        if key in known or len(g["shipments"]) < SUGGEST_MIN:
            continue
        rows = g["rows"]
        # a rule already takes these mails (added since) - nothing to suggest
        if sum(1 for r in rows if first_match(live, r.sender, r.subject, own)[0] is not None) * 2 > len(rows):
            continue
        dests = [boxes.get((r.destination_email or "").lower()) for r in rows if r.destination_email]
        box_id = max(set(d for d in dests if d), key=dests.count, default=None) or (ai_box.id if ai_box else None)
        rule = g["rule"]
        never = [w for w in _never_words(db, source, box_id) if w.upper() not in rule["must_contain"]]
        name = f"{_domain(rows[0].sender).split('.')[0].upper()} - {' '.join(rule['must_contain'])} (suggested)"
        db.add(MailRuleSuggestion(
            tenant_id=source.tenant_id, source_id=source.id, key=key, name=name[:255],
            senders_allowed=rule["senders_allowed"], must_contain=rule["must_contain"], never_if=never,
            destination_mailbox_id=box_id, created_at=_now(),
            examples=[{"log_id": r.id, "sender": r.sender, "subject": r.subject[:200],
                       "at": r.created_at.isoformat() if r.created_at else None,
                       "by": "AI" if r.ai_answer == "yes" and r.decision != "forwarded" else
                             ("AI, forwarded" if r.ai_answer == "yes" else "forwarded by a person")}
                      for r in rows[-8:]],
            test=test_rule(db, source, rule["senders_allowed"], rule["must_contain"], never)))
        made += 1
    if made:
        db.commit()
    return made


def approve(db: Session, sug, by: str, *, destination_mailbox_id: str | None = None, never_if: list[str] | None = None,
            must_contain: list[str] | None = None):
    """Add the suggested rule to the mailbox, approved - it forwards from the next check. Returns the rule."""
    from app.core.mail_intake import approve_rule
    from app.models.mail_intake import MailIntakeRule

    box_id = destination_mailbox_id or sug.destination_mailbox_id
    if not box_id:
        raise ValueError("Choose the Cargora mailbox it forwards to.")
    words = [w for w in (must_contain if must_contain is not None else sug.must_contain) if w]
    if not words:
        raise ValueError("A rule needs at least one word to look for.")
    day = _now().astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%d %b %Y")
    rule = MailIntakeRule(tenant_id=sug.tenant_id, source_id=sug.source_id, destination_mailbox_id=box_id,
                          name=sug.name.replace(" (suggested)", ""), must_contain=words, any_of=[],
                          never_if=never_if if never_if is not None else list(sug.never_if or []),
                          senders_allowed=list(sug.senders_allowed or []), senders_blocked=[], priority=100,
                          active=True, origin=f"AI suggestion, approved by {by} on {day}"[:300])
    db.add(rule)
    db.flush()
    approve_rule(db, rule, by)
    sug.status, sug.rule_id, sug.decided_by, sug.decided_at = "approved", rule.id, by[:255], _now()
    db.commit()
    return rule


def reject(db: Session, sug, by: str) -> None:
    sug.status, sug.decided_by, sug.decided_at = "rejected", by[:255], _now()
    db.commit()


def last_match(db: Session, rule_ids: list[str]) -> dict[str, datetime]:
    """{rule id: when it last took a mail} - a rule quiet for QUIET_DAYS is flagged for clean-up."""
    from sqlalchemy import func

    from app.models.mail_intake import MailIntakeLog

    if not rule_ids:
        return {}
    return dict(db.query(MailIntakeLog.rule_id, func.max(MailIntakeLog.created_at))
                .filter(MailIntakeLog.rule_id.in_(rule_ids)).group_by(MailIntakeLog.rule_id).all())
