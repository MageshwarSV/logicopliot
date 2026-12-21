"""Ignore list per customer mailbox and "skip words beat the AI check" (21 Dec 2026): Expeditors "Arrival-Alert"
and DHL "Tomorrow Landing" mails, skipped by the rules, were forwarded by the AI check and became jobs that were
AI-read and then deleted unbilled. An ignored mail is not downloaded, not shown to the AI and never sent on;
a mail a rule refused for a skip word is not shown to the AI. The AI itself is faked."""
import pytest

from app.core import mail_intake as mi
from app.models.mail_intake import MailIntakeLog, MailIntakeRule
from app.models.user import SUPER_ADMIN
from app.schemas.mail_intake import clean_ignore_list
from tests.conftest import login, make_user
from tests.test_mail_ai import _on, answers  # noqa: F401 - the fixture
from tests.test_mail_intake import FakeIMAP, _check, setup  # noqa: F401 - the fixture
from tests.test_mail_intake_documents import DocIMAP

EXP = "maa-shipment-update@expeditors.com"
ARRIVAL = "Arrival-Alert | 22G0589235 / 41P0086700 / IND / MAA / Allison Transmission"
PDF = ("41P0086700.pdf",)


class CountingIMAP(DocIMAP):
    """Records the mails downloaded whole (not only their headers)."""

    def __init__(self, mails):
        super().__init__(mails)
        self.downloaded: list[int] = []

    def uid(self, cmd, *args):
        if cmd.upper() == "FETCH" and "HEADER" not in str(args[1]).upper():
            self.downloaded += [int(x) for x in args[0].split(",")]
        return super().uid(cmd, *args)


def _run(db, src, mails):
    imap, dest = CountingIMAP(mails), FakeIMAP({})
    res = _check(db, src, connect=lambda s: imap, connect_dest=lambda b: dest)
    return res, imap, dest, {r.uid: r for r in db.query(MailIntakeLog).all()}


def test_ignored_mail_is_not_downloaded_asked_or_sent(db_session, setup, answers):
    _, _, src = setup
    _on(db_session, src)
    src.ignore_list = ["ARRIVAL-ALERT", "@spam.example.com"]
    db_session.commit()
    res, imap, dest, log = _run(db_session, src, {
        1: (EXP, ARRIVAL, "", PDF),
        2: ("news@spam.example.com", "PRE ALERT NOKIA 123", "", PDF),     # even a rule match: the sender is ignored
        3: ("x@dsv.com", "PRE ALERT // HAWB HEL0172433 // NOKIA", "", PDF),
    })
    assert answers == [] and imap.downloaded == [3] and len(dest.appended) == 1
    assert (log[1].decision, log[1].reason) == ("skipped", 'ignore list: subject has "ARRIVAL-ALERT"')
    assert log[2].reason == "ignore list: sender @spam.example.com"
    assert log[3].decision == "forwarded" and res["ignored"] == 2


def test_whole_words_only(db_session):
    assert mi.ignored(["ARRIVAL ALERT"], "a@b.com", "arrival   alert | 22G") == 'subject has "ARRIVAL ALERT"'
    assert mi.ignored(["LANDING"], "a@b.com", "TOMORROW LANDINGS") is None
    assert mi.ignored(["ARRIVAL-ALERT"], "a@b.com", "Arrival // PRE-ALERT // CISCO OTOR") is None


def test_a_skip_word_stops_the_ai_check(db_session, setup, answers):
    t, box, src = setup
    _on(db_session, src)
    db_session.add(MailIntakeRule(tenant_id=t.id, source_id=src.id, destination_mailbox_id=box.id, name="Air pre-alerts",
                                  must_contain=[], any_of=["PRE ALERT"], never_if=["RE:", "ARRIVAL", "LANDING"],
                                  senders_allowed=[], senders_blocked=[]))
    db_session.commit()
    res, _, dest, log = _run(db_session, src, {
        1: (EXP, ARRIVAL, "", PDF),
        2: ("ops@dhl.com", "Tomorrow Landing", "", PDF),
        3: ("ops@dhl.com", "RE: shipment docs 7015926372", "", PDF),      # RE: is not a "never a pre-alert" word
        4: ("ops@dhl.com", "PHMNL_ANALOG DEVICES_FOXCONN ASSEMBLY", "", PDF),   # no skip word (MBL is not in ASSEMBLY)
    })
    assert [a["subject"] for a in answers] == ["RE: shipment docs 7015926372", "PHMNL_ANALOG DEVICES_FOXCONN ASSEMBLY"]
    assert log[1].decision == "skipped" and log[1].ai_answer == "" and 'a skip word of Air pre-alerts: "ARRIVAL"' in log[1].reason
    assert log[2].ai_answer == "" and dest.appended == []


def test_a_skip_word_of_a_rule_for_other_senders_does_not_count(db_session, setup, answers):
    t, box, src = setup
    _on(db_session, src)
    db_session.add(MailIntakeRule(tenant_id=t.id, source_id=src.id, destination_mailbox_id=box.id, name="CEVA only",
                                  must_contain=[], any_of=["//PRE-ALERT//"], never_if=["ARRIVAL"],
                                  senders_allowed=["@cevalogistics.com"], senders_blocked=[]))
    db_session.commit()
    _run(db_session, src, {1: ("ops@dhl.com", "Arrival Landing 7015926372", "", PDF)})
    assert len(answers) == 1


def test_clean_ignore_list():
    assert clean_ignore_list([" arrival-alert ", "ARRIVAL-ALERT", "", "Ops@DHL.com"]) == ["ARRIVAL-ALERT", "ops@dhl.com"]
    for bad in (["RE"], ["AWB"], ["@a"]):
        with pytest.raises(ValueError):
            clean_ignore_list(bad)


def test_save_and_test_the_list(client, db_session, setup):
    _, _, src = setup
    for i, (subject, decision) in enumerate([(ARRIVAL, "forwarded"), ("Arrival-Alert | 22G0589907", "skipped"),
                                             ("PRE ALERT NOKIA", "forwarded")]):
        db_session.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<m{i}>", sender=EXP,
                                     subject=subject, decision=decision, created_at=mi._now()))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    login(client, "sa@x.com")
    out = client.post(f"/api/v1/mail-intake/sources/{src.id}/ignore-test", json={"ignore_list": ["arrival-alert"]}).json()
    assert (out["looked"], out["would_ignore"]) == (3, 2) and [r["subject"] for r in out["was_sent_on"]] == [ARRIVAL]
    saved = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"ignore_list": ["arrival-alert"]}).json()
    assert saved["ignore_list"] == ["ARRIVAL-ALERT"]
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"ignore_list": ["RE"]}).status_code == 422
