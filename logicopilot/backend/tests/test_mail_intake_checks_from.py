"""Switching the shipment check / AI check on asks from when it works - now, or a date and time - and a mailbox can ask
for an invoice before a reply about a shipment with no job is sent on (jose@, 31 Dec 2026)."""
from datetime import datetime, timedelta, timezone

import pytest

from app.api.v1.mail_intake import check_switched_on
from app.core import mail_ai
from app.core import mail_intake as mi
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_user
from tests.test_mail_intake import FakeIMAP, _check, setup  # noqa: F401 - the fixture
from tests.test_mail_intake_documents import DocIMAP

AGENT = "chandru.s@jusda.com"
REPLY = "RE: PRE-ALERT // BL - SNLGSKONP0002{} //// NOKIA"


class TimedDocs(DocIMAP):
    """DocIMAP with an arrival time per mail."""

    def __init__(self, mails, arrived):
        super().__init__(mails)
        self.arrived = arrived

    def uid(self, cmd, *args):
        if cmd.upper() == "FETCH" and args[1] == "(UID INTERNALDATE)":
            import imaplib
            return "OK", [f'{u} (UID {u} INTERNALDATE "{imaplib.Time2Internaldate(self.arrived[u].timestamp())[1:-1]}")'.encode()
                          for u in [int(x) for x in args[0].split(",")] if u in self.arrived]
        return super().uid(cmd, *args)


def _two(now, files=("BL.pdf", "INVOICE.pdf")):
    """Two replies about two new shipments: one from two hours ago, one from ten minutes ago."""
    return TimedDocs({1: (AGENT, REPLY.format(1), "", files), 2: (AGENT, REPLY.format(2), "", files)},
                     {1: now - timedelta(hours=2), 2: now - timedelta(minutes=10)})


def _run(db, src, imap):
    dest = FakeIMAP({})
    _check(db, src, connect=lambda s: imap, connect_dest=lambda b: dest)
    db.expire_all()
    return {r.uid: r.decision for r in db.query(MailIntakeLog)}, dest


def _on(db, src, **kw):
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    for k, v in kw.items():
        setattr(src, k, v)
    db.commit()


@pytest.mark.parametrize("check", ["shipment_check", "ai_check"])
def test_a_check_works_only_on_mail_from_its_moment(db_session, setup, monkeypatch, check):
    monkeypatch.setattr(mail_ai, "ask", lambda **k: ("no", "x"))
    now, src = datetime.now(timezone.utc), setup[2]
    _on(db_session, src, **{check: "on", f"{check}_from": now - timedelta(hours=1)})
    got, dest = _run(db_session, src, _two(now))
    assert got == {1: "skipped", 2: "forwarded"} and len(dest.appended) == 1


def test_no_moment_is_every_mail_as_before(db_session, setup):
    now, src = datetime.now(timezone.utc), setup[2]
    _on(db_session, src, shipment_check="on")
    assert _run(db_session, src, _two(now))[0] == {1: "forwarded", 2: "forwarded"}


def test_the_ai_is_not_asked_about_mail_before_its_moment(db_session, setup, monkeypatch):
    asked = []
    monkeypatch.setattr(mail_ai, "ask", lambda **k: asked.append(k["subject"]) or ("yes", "new"))
    now, src = datetime.now(timezone.utc), setup[2]
    imap = TimedDocs({1: (AGENT, "Documents for shipment 1", "", ("ci.pdf",)), 2: (AGENT, "Documents for shipment 2", "", ("ci.pdf",))},
                     {1: now - timedelta(hours=2), 2: now - timedelta(minutes=10)})
    _on(db_session, src, ai_check="on", ai_check_from=now - timedelta(hours=1), shipment_check="on")
    got, _ = _run(db_session, src, imap)
    assert asked == ["Documents for shipment 2"] and got == {1: "skipped", 2: "forwarded"}


def test_more_ai_questions_than_one_check_allows_go_on_at_the_next(db_session, setup, monkeypatch):
    monkeypatch.setattr(mail_ai, "MAX_PER_CHECK", 2)
    monkeypatch.setattr(mail_ai, "ask", lambda **k: ("yes", "new"))
    now, src = datetime.now(timezone.utc), setup[2]
    imap = TimedDocs({u: (AGENT, f"Papers {u}", "", ("ci.pdf",)) for u in range(1, 6)}, {u: now for u in range(1, 6)})
    _on(db_session, src, ai_check="on")
    assert _run(db_session, src, imap)[0] == {1: "forwarded", 2: "forwarded"}
    assert len(_run(db_session, src, imap)[0]) == 4
    assert _run(db_session, src, imap)[0] == {u: "forwarded" for u in range(1, 6)}      # none lost


@pytest.mark.parametrize("files,sent", [(("5956697.pdf",), False), (("E-Way Bill 1926.pdf", "local dc.pdf"), False),
                                        (("BL.pdf", "INV 4711.pdf"), True), (("ci p352970.pdf",), True)])
def test_a_reply_needs_an_invoice_when_the_mailbox_says_so(db_session, setup, files, sent):
    now, src = datetime.now(timezone.utc), setup[2]
    _on(db_session, src, shipment_check="on", reply_needs_invoice=True)
    imap = TimedDocs({1: (AGENT, REPLY.format(1), "", files)}, {1: now})
    assert _run(db_session, src, imap)[0] == {1: "forwarded" if sent else "skipped"}


def test_a_reply_without_an_invoice_still_goes_when_the_ai_says_yes(db_session, setup, monkeypatch):
    monkeypatch.setattr(mail_ai, "ask", lambda **k: ("yes", "new"))
    now, src = datetime.now(timezone.utc), setup[2]
    _on(db_session, src, ai_check="on", reply_needs_invoice=True)
    assert _run(db_session, src, TimedDocs({1: (AGENT, REPLY.format(1), "", ("5956697.pdf",))}, {1: now}))[0] == {1: "forwarded"}


def test_only_switching_further_on_asks():
    assert check_switched_on("off", "on") and check_switched_on("off", "watch") and check_switched_on("watch", "on")
    assert not check_switched_on("on", "watch") and not check_switched_on("on", "off") and not check_switched_on("on", "on")


def test_api_now_a_past_time_and_one_before_the_mailbox_starts(client, db_session, setup):
    src = setup[2]
    make_user(db_session, role=SUPER_ADMIN, email="sa9@example.com")
    assert login(client, "sa9@example.com").status_code == 200
    url, now = f"/api/v1/mail-intake/sources/{src.id}", datetime.now(timezone.utc)
    _on(db_session, src, last_uid=2, start_from=now - timedelta(days=2))
    imap = _two(now)
    for u in (1, 2):
        db_session.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<m{u}@agent>", uid=u, sender=AGENT,
                                     subject=REPLY.format(u), decision="skipped", reason="x", created_at=imap.arrived[u]))
    db_session.commit()

    r = client.patch(url, json={"shipment_check": "on"})                       # now: nothing is read again
    assert r.status_code == 200 and r.json()["shipment_check_from"]
    db_session.expire_all()
    s = db_session.get(MailIntakeSource, src.id)
    assert s.last_uid == 2 and abs((mi._aware(s.shipment_check_from) - now).total_seconds()) < 60

    r = client.patch(url, json={"ai_check": "on", "checks_from": (now - timedelta(days=5)).isoformat()})
    assert r.status_code == 400                                                 # before "Start pulling from"
    db_session.expire_all()
    assert db_session.get(MailIntakeSource, src.id).ai_check == "off"

    client.patch(url, json={"shipment_check": "off"})
    r = client.patch(url, json={"shipment_check": "on", "checks_from": (now - timedelta(hours=1)).isoformat()})
    assert r.status_code == 200
    got, dest = _run(db_session, db_session.get(MailIntakeSource, src.id), imap)
    assert got == {1: "skipped", 2: "forwarded"} and len(dest.appended) == 1    # only the one since then


def test_api_a_future_time_waits(client, db_session, setup):
    src = setup[2]
    make_user(db_session, role=SUPER_ADMIN, email="sa8@example.com")
    assert login(client, "sa8@example.com").status_code == 200
    now = datetime.now(timezone.utc)
    _on(db_session, src)
    r = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"shipment_check": "on", "checks_from": (now + timedelta(hours=3)).isoformat()})
    assert r.status_code == 200
    db_session.expire_all()
    assert set(_run(db_session, db_session.get(MailIntakeSource, src.id), _two(now))[0].values()) == {"skipped"}
