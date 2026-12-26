"""The login code a customer portal mails (app/core/portal_intake.py): read from the mailbox saved on the portal.

Only mails that arrived after the code was asked for are looked at, newest first, and only the code is used. The
mailbox is opened read-only: the mail stays unread, nothing is moved or deleted. No code is ever logged.
"""
from __future__ import annotations

import email
import imaplib
import re
import time
from datetime import datetime, timedelta, timezone

NEWEST = 15                   # mails looked at per read
MAX_BYTES = 300_000           # a code mail is small: anything bigger is not one
EARLIER_S = 20                # the mail may be stamped a little before the login step is saved

_WORD = r"(?:验证码|驗證碼|校验码|校驗碼|动态码|verif(?:y|ication)\s*code|security\s*code|login\s*code|e-?mail\s*code|passcode|one[- ]time\s*(?:password|code|pin)|\bOTP\b|\b(?:your|the)\s+code\b|(?<!HS )(?<!AD )\bcode\s*(?:is\b|[:：]))"
_CODE = r"(?<![A-Za-z0-9.-])(\d{4,8})(?![A-Za-z0-9-]|年|\.\d)"
_AFTER = re.compile(_WORD + r"[\s\S]{0,80}?" + _CODE, re.I)
_BEFORE = re.compile(_CODE + r"[\s\S]{0,40}?" + _WORD, re.I)


def find_code(subject: str, text: str) -> str | None:
    """The 4 to 8 digits next to a word like "verification code" - None when the mail has no such thing."""
    for pattern in (_AFTER, _BEFORE):
        for part in (text, subject):
            m = pattern.search(part or "")
            if m:
                return m.group(1)
    return None


def _arrived(meta: bytes) -> datetime | None:
    t = imaplib.Internaldate2tuple(meta)
    return datetime.fromtimestamp(time.mktime(t), timezone.utc) if t else None


def read_code(host: str, address: str, app_password: str, asked_at: datetime, *, connect=None) -> str | None:
    """The newest code that came after `asked_at`, or None when it is not there yet."""
    from app.core.email_puller import _body_html_as_text, _body_text
    from app.core.mail_intake import _dec

    conn = (connect or (lambda: imaplib.IMAP4_SSL(host, timeout=20)))()
    try:
        conn.login(address, app_password)
        if conn.select("INBOX", readonly=True)[0] != "OK":
            raise RuntimeError("the inbox could not be opened")
        oldest = asked_at - timedelta(seconds=EARLIER_S)
        _, data = conn.uid("SEARCH", None, "SINCE", imaplib.Time2Internaldate((oldest - timedelta(days=1)).timestamp())[1:12].strip())
        uids = (data[0] or b"").split()[-NEWEST:] if data else []
        for uid in reversed(uids):
            _, meta = conn.uid("FETCH", uid, "(INTERNALDATE RFC822.SIZE)")
            line = b" ".join(x if isinstance(x, bytes) else b" ".join(x) for x in (meta or []) if x)
            at, size = _arrived(line), re.search(rb"RFC822\.SIZE (\d+)", line)
            if at is None or at < oldest or (size and int(size.group(1)) > MAX_BYTES):
                continue
            _, got = conn.uid("FETCH", uid, "(BODY.PEEK[])")
            raw = next((x[1] for x in got or [] if isinstance(x, tuple)), b"")
            msg = email.message_from_bytes(raw)
            code = find_code(_dec(msg.get("Subject")), f"{_body_text(msg)}\n{_body_html_as_text(msg)}")
            if code:
                return code
        return None
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
