"""Who hears about a skill request (My Skills, 2026-12-05).

In the app (always): the "Skills" menu counts what waits for the person and the decisions they have
not seen yet (my_skills.my_skills_allowed); Skill Studio counts what waits for the SaaS Admin.

By email (only when the server's SMTP_* settings are set - app/core/support_alerts.send_email):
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


def _send(to: list[str], subject: str, body: str) -> None:
    from app.core import support_alerts

    if not to or not support_alerts.email_configured():
        return

    def go() -> None:
        try:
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
        _send(_emails(db, role="super_admin"), f"[Cargora Skills] {customer}: {what}",
              f"{req.requested_by_name} ({customer}) asks: {what}.{note}\n\n"
              "Decide it in Skill Studio > Customer requests.")
    else:
        from app.models.user import TENANT_ADMIN

        _send(_emails(db, role=TENANT_ADMIN, tenant_id=req.tenant_id), f"[Cargora Skills] {req.requested_by_name} sent you a skill",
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
    _send(sorted(to), f"[Cargora Skills] {verdict}: {what}",
          f"{who} answered {verdict} to: {what}.{answer}\n\nSee Skills > Requests in Cargora.")
