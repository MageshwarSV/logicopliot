"""Alert mails to a customer's own managers (2 Jan 2027): what is stuck and waits for THEIR people.

Only what the customer can put right, never our own faults (a failed entry, a login that is down - those
stay with our support team, support_alerts.py):
  - an OOC / LEO copy that did not go out: no mail conversation found, more than one fits, no email address
    for the customer, no PDF, or its BE / SB number is on no ERP job after COPY_WAIT;
  - a job that is in the ERP, but one of its documents could not be attached.

Who gets it: the users whose "Looks after" (Users & Access, users.manager_view) has the job's shipment type and
branch. Nobody is named here: change it on that screen and the mails follow. A Manager or Tenant Admin with
nothing set there gets none. A copy without an ERP job takes the branch its port had on earlier copies.

Per customer, in support_config["manager_mail"]: {tenant id: {"mode": off | test | on, "cc": [...]}}; off until
somebody switches it on. test = the same mails, to our own alert emails only, subject "[TEST]".
Each manager gets one mail with everything new, at most one every MAIL_EVERY; a thing is told once. It is noted
as told only after the mail went out, so a mail that failed is tried again at the next check.
The mail goes from the customer's own OOC / LEO mailbox (an internal mail), else from Cargora's sending account."""
from __future__ import annotations

import hashlib
import logging
import smtplib
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MODES = ("off", "test", "on")
KIND = "manager_alert"                       # SupportActivity.kind: one row per thing told to one manager
WINDOW = timedelta(days=3)                   # older things are left alone
COPY_WAIT = timedelta(hours=4)               # time for the ERP job list to show the BE / SB number
MAIL_EVERY = timedelta(hours=1)
TOLD_FOR = timedelta(days=30)
SECTION_MAX = 40                             # lines of one kind in a mail; the rest come with the next mail
NOT_ATTACHED = "Not attached, add by hand:"
# section key -> (heading, what to do)
SECTIONS = {
    "chain": ("Copy not sent: the customer's mail was not found",
              "Reply with the subject of the mail where the checklist was sent, or send the copy yourself."),
    "pick": ("Copy not sent: more than one customer mail fits",
             "Tell us which mail is the right one, or send the copy yourself."),
    "email": ("Copy not sent: no email address for the customer",
              "Send us the customer's email address for these copies."),
    "no_job": ("Copy not sent: the number is not on any ERP job",
               "Check that the BE / SB number is entered in the ERP job."),
    "two_jobs": ("Copy not sent: the number is on more than one ERP job",
                 "Correct the BE / SB number in the wrong ERP job."),
    "quotation": ("Copy not sent: the ERP job has no quotation", "Choose the quotation in the ERP job."),
    "pdf": ("Copy not sent: the ICEGATE mail has no PDF", "Download the copy from ICEGATE and send it yourself."),
    "docs": ("Documents not attached in the ERP", "Open the ERP job and add these documents by hand."),
}
_COPY = {"no_chain": "chain", "pick_chain": "pick", "no_email": "email", "no_job": "no_job", "no_pdf": "pdf",
         "two_jobs": "two_jobs", "no_quotation": "quotation"}
# Cargora matches these again by itself: told only when still so after this long
_WAIT = {"no_job": COPY_WAIT, "no_quotation": COPY_WAIT, "no_chain": timedelta(minutes=30)}


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def clean(raw: dict | None) -> dict[str, dict]:
    """The setting, checked: {tenant id: {"mode", "cc"}} - customers that are off are left out unless they have a Cc."""
    out = {}
    for tid, c in (raw if isinstance(raw, dict) else {}).items():
        c = c if isinstance(c, dict) else {}
        mode = c.get("mode") if c.get("mode") in MODES else "off"
        cc = list(dict.fromkeys(e.strip().lower() for e in c.get("cc") or [] if e and "@" in e))[:20]
        if tid and (mode != "off" or cc):
            out[str(tid)] = {"mode": mode, "cc": cc}
    return out


# ------------------------------------------------------------------ what is stuck

def _stream(erp_job_no: str) -> tuple[str, str]:
    """MAA/SE/04437/26-27 -> ("MAA", "Sea Export")."""
    p = (erp_job_no or "").strip().upper().split("/")
    if len(p) < 3 or len(p[1]) != 2 or p[1][0] not in "SA" or p[1][1] not in "IE":
        return "", ""
    return p[0], f"{'Sea' if p[1][0] == 'S' else 'Air'} {'Import' if p[1][1] == 'I' else 'Export'}"


def _port_branches(db: Session, tenant_id: str) -> dict[tuple[str, str], str]:
    """(copy kind, port) -> the branch most of its copies belonged to."""
    from sqlalchemy import func

    from app.models.ooc_copies import OocCopy as C

    seen: dict[tuple[str, str], Counter] = {}
    rows = (db.query(C.copy_kind, C.port_code, C.erp_job_no, func.count()).filter(
        C.tenant_id == tenant_id, C.port_code != "", C.erp_job_no != "").group_by(C.copy_kind, C.port_code, C.erp_job_no))
    for kind, port, no, n in rows:
        seen.setdefault((kind, port), Counter())[no.split("/", 1)[0].upper()] += n
    return {k: c.most_common(1)[0][0] for k, c in seen.items()}


def _copies(db: Session, tenant_id: str, now: datetime) -> list[dict]:
    from app.models.ooc_copies import OocCopy, OocMailbox

    out: dict[str, dict] = {}
    ports = None
    for mb in db.query(OocMailbox).filter(OocMailbox.tenant_id == tenant_id, OocMailbox.mode == "on"):
        live = _aware(mb.live_from)
        if live is None:
            continue
        rows = (db.query(OocCopy).filter(OocCopy.mailbox_id == mb.id, OocCopy.status.in_(tuple(_COPY)),
                                         OocCopy.received_at >= max(live, now - WINDOW)).order_by(OocCopy.received_at))
        for c in rows:
            if now - _aware(c.received_at) < _WAIT.get(c.status, timedelta(0)):
                continue
            kind, number = ("LEO", "SB") if c.copy_kind == "leo" else ("OOC", "BE")
            branch, stream = _stream(c.erp_job_no)
            if not stream and c.mode in ("Air", "Sea"):
                stream = f"{c.mode} {'Export' if c.copy_kind == 'leo' else 'Import'}"
            if not branch:
                ports = _port_branches(db, tenant_id) if ports is None else ports
                branch = ports.get((c.copy_kind, c.port_code), "")
            sec = _COPY[c.status]
            said = f"{number} {c.be_no or '-'}" + (f" dt {c.be_date}" if c.be_date else "")
            if sec == "email":                           # once per customer, not per copy
                who = (c.quotation or c.party_name or "Customer not known") + (
                    f" ({c.quotation_branch})" if c.quotation_branch else "")
                key = f"email:{c.copy_kind}:{who}:{stream}:{branch}"
                if key in out:
                    if said not in out[key]["numbers"]:
                        out[key]["numbers"].append(said)
                    continue
                out[key] = {"key": key, "section": sec, "stream": stream, "branch": branch, "numbers": [said],
                            "head": f"{kind} copies for {who}: "}
                continue
            out[f"copy:{c.id}"] = {"key": f"copy:{c.id}", "section": sec, "stream": stream, "branch": branch,
                                   "text": ", ".join(x for x in (f"{kind} copy, {said}", c.erp_job_no, c.party_name) if x)}
    for it in out.values():
        if "numbers" in it:
            n = it["numbers"]
            it["text"] = it["head"] + ", ".join(n[:4]) + (f" and {len(n) - 4} more" if len(n) > 4 else "")
    return list(out.values())


def _documents(db: Session, tenant_id: str, now: datetime) -> list[dict]:
    from app.models.job import Job

    out = []
    rows = db.query(Job.id, Job.reference, Job.erp_captured).filter(
        Job.tenant_id == tenant_id, Job.erp_submitted_at >= now - WINDOW, Job.erp_status == "ok",
        Job.archived_at.is_(None)).order_by(Job.erp_submitted_at)
    for jid, ref, got in rows:
        said = str(((got or {}).get("documents_in_erp") or {}).get("value") or "")
        no = str(((got or {}).get("ERP_Job_No") or {}).get("value") or "").strip() or ref or ""
        branch, stream = _stream(no)
        if NOT_ATTACHED not in said or not stream:       # without an ERP job number there is no job to open
            continue
        names = said.split(NOT_ATTACHED, 1)[1].split(". ", 1)[0].strip().rstrip(".")
        out.append({"key": f"docs:{jid}", "section": "docs", "stream": stream, "branch": branch, "text": f"{no}: {names}"})
    return out


def find(db: Session, tenant_id: str, now: datetime | None = None) -> list[dict]:
    """[{"key", "section", "stream", "branch", "text"}] of what waits for the customer now."""
    now = now or datetime.now(timezone.utc)
    return _copies(db, tenant_id, now) + _documents(db, tenant_id, now)


# ------------------------------------------------------------------ who gets what

def managers(db: Session, tenant_id: str) -> list[tuple]:
    """[(user, view)] of the active managers and tenant admins with a "Looks after"."""
    from app.core.manager_desk import clean_view
    from app.models.user import MANAGER, TENANT_ADMIN, User

    rows = db.query(User).filter(User.tenant_id == tenant_id, User.is_active.is_(True),
                                 User.role.in_((MANAGER, TENANT_ADMIN))).order_by(User.email)
    return [(u, v) for u in rows if (v := clean_view(u.manager_view)) and "@" in (u.email or "")]


def theirs(view: dict, item: dict) -> bool:
    """A branch that is not known goes to everybody who looks after the shipment type: better twice than never."""
    return item["stream"] in view["streams"] and (not view["branches"] or not item["branch"]
                                                  or item["branch"] in view["branches"])


def _told_key(mode: str, user_id: str, item_key: str) -> str:
    return f"mgr:{mode}:{hashlib.sha1(f'{user_id}|{item_key}'.encode()).hexdigest()}"


# ------------------------------------------------------------------ the mail

def compose(name: str, items: list[dict]) -> tuple[str, str]:
    """(subject, text)."""
    n = len(items)
    lines = [f"Dear {name or 'Team'},", "",
             f"{'This needs' if n == 1 else f'These {n} items need'} action from your team.", ""]
    for sec, (head, todo) in SECTIONS.items():
        mine = [i for i in items if i["section"] == sec]
        if mine:
            lines += [f"{head} ({len(mine)})", *(f"  - {i['text']}" for i in mine), f"What to do: {todo}", ""]
    lines += ["Each item is told only once. This mail is sent automatically.", "", "Cargora AI"]
    return f"Action needed: {n} shipment item{'' if n == 1 else 's'} waiting", "\n".join(lines)


def _sender(db: Session, tenant_id: str):
    """The customer's own OOC / LEO mailbox that is On, or None."""
    from app.models.ooc_copies import OocMailbox

    return (db.query(OocMailbox).filter(OocMailbox.tenant_id == tenant_id, OocMailbox.mode == "on", OocMailbox.last_error == "")
            .order_by(OocMailbox.copy_kind, OocMailbox.email).first())


def deliver(db: Session, tenant_id: str, to: list[str], cc: list[str], subject: str, body: str, *,
            reply_to: list[str] | None = None, smtp_factory=None) -> None:
    """Raises when it could not be sent. Answers go to `reply_to` (our support people): nobody reads the copy mailbox."""
    from app.core import ooc_copies, support_alerts
    from app.core.mail_crypto import decrypt_secret

    box = _sender(db, tenant_id)
    if box is None:
        support_alerts.send_email([*to, *cc], subject, body)       # Cargora's sending account; raises when there is none
        return
    msg = EmailMessage()
    msg["From"] = formataddr(("Cargora AI", box.email))
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if reply_to:
        msg["Reply-To"] = ", ".join(reply_to)
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid("alert", domain=box.email.rsplit("@", 1)[-1])
    msg[ooc_copies.COPY_HEADER] = "manager-alert"         # Mail intake never takes it for a pre-alert
    msg.set_content(body)
    factory = smtp_factory or (lambda host: smtplib.SMTP_SSL(host, 465, timeout=60))
    with factory(ooc_copies.smtp_host_for(box.host)) as s:
        s.login(box.email, decrypt_secret(box.app_password_encrypted))
        s.send_message(msg)


def run(db: Session, now: datetime | None = None, send=None) -> int:
    """Mail every manager what is new for them. Returns the number of mails sent."""
    from app.core.support_alerts import get_config
    from app.models.support_activity import SupportActivity as A
    from app.models.tenant import Tenant

    now = now or datetime.now(timezone.utc)
    send = send or deliver
    conf = get_config(db)
    sent = 0
    for tid, c in conf["manager_mail"].items():
        tenant = db.get(Tenant, tid)
        if c["mode"] == "off" or tenant is None or not tenant.is_active:
            continue
        people = managers(db, tid)
        items = find(db, tid, now) if people else []
        for user, view in people:
            mine = {_told_key(c["mode"], user.id, i["key"]): i for i in items if theirs(view, i)}
            if not mine:
                continue
            last = db.query(A.created_at).filter(A.kind == KIND, A.user_id == user.id, A.alert_key.like(f"mgr:{c['mode']}:%"),
                                                 A.created_at > now - MAIL_EVERY).first()
            if last is not None:
                continue
            told = {k for (k,) in db.query(A.alert_key).filter(A.kind == KIND, A.user_id == user.id,
                                                               A.created_at > now - TOLD_FOR)}
            new, per = [], Counter()
            for k, i in mine.items():
                if k not in told and per[i["section"]] < SECTION_MAX:
                    per[i["section"]] += 1
                    new.append((k, i))
            if not new:
                continue
            subject, body = compose(user.full_name, [i for _, i in new])
            to, cc = [user.email], [e for e in c["cc"] if e != user.email.lower()]
            if c["mode"] == "test":
                body = f"TEST - live, this mail would go to: {user.email}\nCc: {', '.join(cc) or '-'}\n\n{body}"
                to, cc, subject = conf["alert_emails"], [], f"[TEST] {subject}"
                if not to:
                    continue
            try:
                send(db, tid, to, cc, subject, body, reply_to=conf["alert_emails"])
            except Exception as exc:  # noqa: BLE001 - not noted as told: tried again at the next check
                logger.warning("manager alert mail to %s not sent: %s", user.email, str(exc)[:200])
                continue
            db.add_all([A(kind=KIND, tenant_id=tid, user_id=user.id, alert_key=k, created_at=now,
                          text=f"{'Test mail for' if c['mode'] == 'test' else 'Mailed'} {user.email}: {i['text']}"[:2000])
                        for k, i in new])
            db.commit()
            sent += 1
    return sent
