"""Exception mails: senders whose mails to a mailbox never become jobs (2026-12-31).

Why: a customer handles some senders' pre-alerts outside Cargora and asked that those mails create
nothing. A Super Admin lists the addresses per mailbox (Email Puller > the mailbox's drawer, stored
on ConnectedMailbox.exception_senders). A mail FROM one of them is recorded as "exception_sender"
and no job is made - before anything is split, OCR'd, sent to the AI or billed.

An entry is a whole address ("name@company.com") or a whole domain ("@company.com"). Only the
mail's own From address counts, capitals ignored: To, CC and addresses in the text do not, so a mail
a colleague forwards by hand (From = the colleague) still makes a job.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

VERDICT = "exception_sender"
_MAX_SENDERS = 200
_ENTRY = re.compile(r"^[^@\s,;<>]*@[a-z0-9-]+(\.[a-z0-9-]+)+$")


def clean_senders(senders) -> tuple[list[str], list[str]]:
    """(what is stored, what is not a mail address): lower case, trimmed, no repeats."""
    good: list[str] = []
    bad: list[str] = []
    for s in senders or []:
        text = str(s or "").strip().lower()
        if not text or text in good:
            continue
        (good if _ENTRY.match(text) and len(text) <= 320 else bad).append(text)
    return good[:_MAX_SENDERS], bad


def matching_sender(sender: str | None, senders) -> str | None:
    """The saved entry this From address matches, or None."""
    frm = (sender or "").strip().lower()
    if "@" not in frm:
        return None
    domain = "@" + frm.rsplit("@", 1)[1]
    return next((s for s in senders or [] if s == frm or s == domain), None)


def exception_hit(db: Session, mail_email: str | None, sender: str | None) -> str | None:
    """The mailbox's saved entry this sender matches, or None. Read from the mailbox each time, so a
    mail waiting in the queue also follows the list as it is now. No mailbox address (a person
    processing a held mail by hand) = never an exception."""
    if not mail_email:
        return None
    from app.models.connected_mailbox import ConnectedMailbox

    try:
        row = (db.query(ConnectedMailbox.exception_senders)
               .filter(ConnectedMailbox.email == mail_email).first())
        return matching_sender(sender, row[0]) if row else None
    except Exception:  # noqa: BLE001 - a failed check must never stop a real pre-alert
        logger.exception("could not check the exception mails")
        db.rollback()
        return None
