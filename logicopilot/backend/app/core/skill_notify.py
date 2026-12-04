"""Who hears about a skill request (My Skills, 2026-12-05).

In the app (always): the "Skills" menu counts what waits for the person and the decisions they have
not seen yet (my_skills.my_skills_allowed); Skill Studio counts what waits for the SaaS Admin.

By email - from the mailbox set in Skill Studio > Switches > Mail (mail_config), else the server's
SMTP_* settings; no mailbox = no email:
  a request reaches the Cargora team  -> every active Super Admin
  an operator's skill waits for the company -> the company's active Tenant Admins
  a request is decided (yes / no / sent back) -> whoever asked, and the company's Tenant Admins
Mail goes out on a background thread: a slow or broken mail server never slows a click, and a
failure is only logged."""
from __future__ import annotations

import logging
import threading

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _emails(db: Session, *, role: str, tenant_id: str | None = None, user_ids: list[str] | None = None) -> list[str]:
    from app.models.user import User

    q = db.query(User.email).filter(User.is_active.is_(True))
    if user_ids:
        q = q.filter(User.id.in_(user_ids))
    else:
        q = q.filter(User.role == role)
        if tenant_id:
            q = q.filter(User.tenant_id == tenant_id)
    return sorted({e for (e,) in q.all() if e})


def mail_config(db: Session) -> dict | None:
    """The Skills mailbox: Skill Studio's own (switched on, with a password) - {"host", "port", "user",
    "from", "password"} - or None (then the server's SMTP_* settings are used, if any)."""
    from app.core.mail_crypto import decrypt_secret
    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    c = ss.notify_smtp or {}
    if not c.get("on") or not c.get("host") or not ss.notify_smtp_password_encrypted:
        return None
    try:
        password = decrypt_secret(ss.notify_smtp_password_encrypted)
    except Exception:  # noqa: BLE001 - a rotated key: the password must be saved again
        logger.warning("Skills mailbox password cannot be read - save it again in Skill Studio")
        return None
    return {"host": c["host"], "port": int(c.get("port") or 465), "user": c.get("user") or "",
            "from": c.get("from") or c.get("user") or "", "password": password}


def send_with(cfg: dict, to: list[str], subject: str, body: str) -> None:
    """Send through one mailbox. Raises on failure (the Test button shows why)."""
    import smtplib
    import ssl
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["from"], ", ".join(to), subject
    msg.set_content(body)
    if cfg["port"] == 465:
        with smtplib.SMTP_SSL(cfg["host"], 465, context=ssl.create_default_context(), timeout=20) as smtp:
            if cfg["user"]:
                smtp.login(cfg["user"], cfg["password"])
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if cfg["user"]:
                smtp.login(cfg["user"], cfg["password"])
            smtp.send_message(msg)


def _send(db: Session, to: list[str], subject: str, body: str) -> None:
    from app.core import support_alerts

    if not to:
        return
    cfg = mail_config(db)
    if cfg is None and not support_alerts.email_configured():
        return

    def go() -> None:
        try:
            if cfg is not None:
                send_with(cfg, to, subject, body)
            else:
                support_alerts.send_email(to, subject, body)
        except Exception:  # noqa: BLE001 - mail is a courtesy; the request is saved either way
            logger.exception("skill request mail to %d people failed", len(to))
    threading.Thread(target=go, name="skill-notify", daemon=True).start()


def _what(req, title: str) -> str:
    from app.api.v1.my_skills import KIND_TEXT

    d = req.detail or {}
    if req.kind == "apply":
        return f"{'Switch ON' if d.get('enabled') else 'Switched OFF'} {'Cargora-learned' if d.get('kind') == 'learned' else 'taught'} skills"
    return f"{KIND_TEXT.get(req.kind, req.kind)}{f': {title}' if title else ''}"


def request_made(db: Session, req, *, customer: str, title: str = "") -> None:
    """A new request, or one the Tenant Admin sent on to Cargora."""
    what = _what(req, title)
    note = f"\nNote: {req.note}" if req.note else ""
    if req.stage == "cargora":
        _send(db, _emails(db, role="super_admin"), f"[Cargora Skills] {customer}: {what}",
              f"{req.requested_by_name} ({customer}) asks: {what}.{note}\n\n"
              "Decide it in Skill Studio > Customer requests.")
    else:
        from app.models.user import TENANT_ADMIN

        _send(db, _emails(db, role=TENANT_ADMIN, tenant_id=req.tenant_id), f"[Cargora Skills] {req.requested_by_name} sent you a skill",
              f"{req.requested_by_name} sent a skill for your check: {title}.{note}\n\n"
              "Open Skills in Cargora to test it and send it on to the Cargora team, or send it back.")


def request_decided(db: Session, req, *, title: str = "") -> None:
    from app.models.user import TENANT_ADMIN

    what = _what(req, title)
    verdict = {"approved": "Yes", "rejected": "No"}.get(req.status, req.status)
    who = req.decided_by_name or "The Cargora team"
    to = set(_emails(db, role=TENANT_ADMIN, tenant_id=req.tenant_id))
    if req.requested_by_id:
        to |= set(_emails(db, role="", user_ids=[req.requested_by_id]))
    answer = f"\nAnswer: {req.answer}" if req.answer else ""
    _send(db, sorted(to), f"[Cargora Skills] {verdict}: {what}",
          f"{who} answered {verdict} to: {what}.{answer}\n\nSee Skills > Requests in Cargora.")
