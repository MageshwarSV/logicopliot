"""One-off: put a copy of a pre-alert mail that already made a job into ANOTHER connected mailbox, so
the email puller makes a job from it there too - e.g. to prove a new tenant's mailboxes work with
real mail (4S Logistics -> ABC Customs & Logistics demo mailboxes, Dec 2026).

Nothing is SENT. The original is read with BODY.PEEK (the source mailbox is not changed: no flags,
no moves, no deletes) and APPENDed into the target mailbox's INBOX as UNREAD, dated now - the puller
reads today's unread mail. The copy gets a NEW Message-ID (the original's is kept in
X-Original-Message-ID): the puller remembers every Message-ID it has examined, on every tenant, so
an exact copy would be skipped as "already examined".

Which mail: the newest mail the puller turned into a job of the SOURCE mailbox's template
(email_seen verdict "matched"), or one named with --message-id. Only that one mail is opened.

  (on the app server, backend folder)
  PYTHONPATH=. venv/bin/python ../deploy/oneoff/copy_mail_to_mailbox.py \
      --pair cargora.seaimport@4slogistics.com=demo.seaimport@axioralabs.ai \
      --pair cargora.airimport@4slogistics.com=demo.airimport@axioralabs.ai
  ... DRY RUN: shows the mail each pair would copy. Add --apply to copy.
"""
import argparse
import email
import imaplib
import re
import sys
import time
import uuid
from email.header import decode_header, make_header

import app.main  # noqa: F401 - loads every model
from app.core.email_puller import _connect, _imap_host_for
from app.core.mail_crypto import decrypt_secret
from app.db.session import SessionLocal
from app.models.connected_mailbox import ConnectedMailbox
from app.models.email_seen import EmailSeen
from app.models.job import Job

CANDIDATES = 15  # newest matched mails tried per source until one is still in its INBOX


def _h(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def mailbox(db, address: str) -> ConnectedMailbox:
    mb = db.query(ConnectedMailbox).filter(ConnectedMailbox.email == address.strip().lower()).one_or_none()
    if mb is None:
        mb = db.query(ConnectedMailbox).filter(ConnectedMailbox.email.ilike(address.strip())).one_or_none()
    if mb is None:
        sys.exit(f"not a connected mailbox: {address}")
    return mb


def connect(mb: ConnectedMailbox) -> imaplib.IMAP4_SSL:
    return _connect(mb.email, decrypt_secret(mb.app_password_encrypted), mb.host or _imap_host_for(mb.provider))


def find(conn, message_id: str) -> bytes | None:
    conn.select("INBOX", readonly=True)
    typ, data = conn.search(None, "HEADER", "Message-ID", '"%s"' % message_id.replace('"', ""))
    nums = (data[0] or b"").split() if typ == "OK" else []
    if not nums:
        return None
    typ, msg = conn.fetch(nums[-1], "(BODY.PEEK[])")
    for part in msg or []:
        if isinstance(part, tuple):
            return part[1]
    return None


def with_new_id(raw: bytes, target: str) -> tuple[bytes, str]:
    msg = email.message_from_bytes(raw)
    old = msg.get("Message-ID", "")
    domain = target.split("@")[-1]
    new = f"<copy-{uuid.uuid4().hex}@{domain}>"
    del msg["Message-ID"]
    msg["Message-ID"] = new
    if old:
        del msg["X-Original-Message-ID"]
        msg["X-Original-Message-ID"] = old
    return msg.as_bytes(), new


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", action="append", required=True, help="source@mailbox=target@mailbox")
    ap.add_argument("--message-id", action="append", default=[],
                    help="optional, one per --pair in the same order: copy exactly this mail")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    db = SessionLocal()
    try:
        print("APPLY" if a.apply else "DRY RUN")
        for i, pair in enumerate(a.pair):
            src_addr, _, dst_addr = pair.partition("=")
            src, dst = mailbox(db, src_addr), mailbox(db, dst_addr)
            print(f"\n== {src.email}  ->  {dst.email}  (target template {dst.group_id}, paused={dst.paused})")
            if dst.paused or not dst.tenant_id or not dst.group_id:
                print("   ! target mailbox is paused or has no tenant/template - its mail would not make a job; skipped")
                continue
            if i < len(a.message_id) and a.message_id[i]:
                wanted = [a.message_id[i]]
            else:
                rows = (db.query(EmailSeen)
                        .filter(EmailSeen.verdict == "matched", EmailSeen.group_id == src.group_id,
                                EmailSeen.job_id.isnot(None))
                        .order_by(EmailSeen.created_at.desc()).limit(CANDIDATES).all())
                wanted = [r.message_id for r in rows]
            sconn = connect(src)
            raw, used = None, None
            try:
                for mid in wanted:
                    raw = find(sconn, mid)
                    if raw:
                        used = mid
                        break
            finally:
                try:
                    sconn.logout()
                except Exception:  # noqa: BLE001
                    pass
            if not raw:
                print(f"   ! none of the {len(wanted)} newest matched mails is still in {src.email}'s INBOX - skipped")
                continue
            msg = email.message_from_bytes(raw)
            files = [p.get_filename() for p in msg.walk() if p.get_filename()]
            seen = db.query(EmailSeen).filter(EmailSeen.message_id == used).one_or_none()
            job = db.get(Job, seen.job_id) if seen and seen.job_id else None
            print(f"   mail   : {_h(msg.get('Subject'))[:110]}")
            print(f"   from   : {_h(msg.get('From'))[:80]}   date: {msg.get('Date')}")
            print(f"   files  : {len(files)} - {', '.join(_h(f) for f in files)[:160]}")
            print(f"   4S job : {job.reference if job else '-'}")
            if not a.apply:
                continue
            body, new_id = with_new_id(raw, dst.email)
            dconn = connect(dst)
            try:
                typ, resp = dconn.append("INBOX", None, imaplib.Time2Internaldate(time.time()), body)
                print(f"   COPIED : {typ} - new Message-ID {new_id}" if typ == "OK" else f"   FAILED : {typ} {resp}")
            finally:
                try:
                    dconn.logout()
                except Exception:  # noqa: BLE001
                    pass
    finally:
        db.close()


if __name__ == "__main__":
    main()
