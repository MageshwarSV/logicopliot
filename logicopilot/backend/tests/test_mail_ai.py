"""AI check and suggested rules (app/core/mail_ai.py): the AI is asked only about mails no rule took (from outside,
with documents, about a shipment Cargora has not seen); On forwards a yes, Watch only logs it. 3+ yes mails from one
sender with the same subject words become a suggested rule a person approves or rejects. The AI itself is faked."""
from datetime import datetime, timedelta, timezone

import pytest

from app.core import mail_ai
from app.models.mail_intake import MailIntakeLog, MailIntakeRule, MailRuleSuggestion
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_user
from tests.test_mail_intake import FakeIMAP, _check, setup  # noqa: F401 - the fixture
from tests.test_mail_intake_documents import DocIMAP

DHL = "ops@dhl.com"
LANDING = "Today Landing - DHL AWB NO {} - CARGO"
PDF = ("awb.pdf",)


@pytest.fixture()
def answers(monkeypatch):
    """The fake AI: answers by subject word, records what it was asked."""
    asked: list[dict] = []

    def fake(**kw):
        asked.append(kw)
        s = kw["subject"].upper()
        return ("yes", "a courier landing notice with the AWB") if "LANDING" in s else \
               ("unsure", "cannot tell") if "UNSURE" in s else ("no", "not a pre-alert")
    monkeypatch.setattr(mail_ai, "ask", fake)
    return asked


def _on(db, src, ai="on", mode="on"):
    src.mode, src.last_uid, src.uid_validity, src.ai_check = mode, 0, "77", ai
    db.commit()


def _run(db, src, mails):
    dest = FakeIMAP({})
    res = _check(db, src, connect=lambda s: DocIMAP(mails), connect_dest=lambda b: dest)
    return res, dest, {r.uid: r for r in db.query(MailIntakeLog).all()}


def test_on_forwards_a_yes_and_logs_every_answer(db_session, setup, answers):
    _, box, src = setup
    _on(db_session, src)
    res, dest, log = _run(db_session, src, {1: (DHL, LANDING.format("7015926372"), "", PDF),
                                            2: (DHL, "Monthly newsletter", "", PDF),
                                            3: (DHL, "UNSURE shipment 5550001111", "", PDF)})
    assert (res["ai_asked"], res["ai_yes"], res["forwarded"]) == (3, 1, 1) and len(dest.appended) == 1
    assert log[1].decision == "forwarded" and log[1].rule_name == "AI check" and log[1].destination_email == box.email
    assert log[1].ai_answer == "yes" and "AI check: yes" in log[1].reason
    assert (log[2].decision, log[2].ai_answer) == ("skipped", "no")
    assert (log[3].decision, log[3].ai_answer) == ("skipped", "unsure")
    assert answers[0]["files"] == ["awb.pdf"] and answers[0]["customer"] == "4S Logistics"


def test_watch_only_logs_the_answer(db_session, setup, answers):
    _, _, src = setup
    _on(db_session, src, ai="watch")
    res, dest, log = _run(db_session, src, {1: (DHL, LANDING.format("7015926372"), "", PDF)})
    assert dest.appended == [] and log[1].decision == "skipped" and log[1].ai_answer == "yes"
    assert "would forward" in log[1].reason


def test_the_ai_is_asked_only_about_what_the_rules_left(db_session, setup, answers):
    _, _, src = setup
    _on(db_session, src)
    _, _, log = _run(db_session, src, {
        1: (DHL, LANDING.format("7015926372"), "", ()),                      # no documents
        2: (DHL, LANDING.format("7015926373"), "", ("logo.png",)),           # a picture is not a document
        3: ("kamatchi@4s.com", LANDING.format("7015926374"), "", PDF),       # the customer's own staff
        4: ("x@dsv.com", "PRE ALERT // HAWB HEL0172433 // NOKIA", "", PDF),   # a rule takes it
    })
    assert answers == [] and log[4].decision == "forwarded" and all(log[u].ai_answer == "" for u in (1, 2, 3, 4))


def test_off_asks_nothing_and_a_failed_ask_leaves_the_mail_skipped(db_session, setup, monkeypatch):
    _, _, src = setup
    _on(db_session, src, ai="off")
    called = []
    monkeypatch.setattr(mail_ai, "ask", lambda **kw: called.append(1) or ("", "AI could not be asked"))
    _, _, log = _run(db_session, src, {1: (DHL, LANDING.format("7015926372"), "", PDF)})
    assert called == [] and log[1].decision == "skipped"
    src.ai_check, src.last_uid = "on", 1
    db_session.commit()
    _, dest, log = _run(db_session, src, {1: (DHL, LANDING.format("7015926372"), "", PDF),
                                          2: (DHL, LANDING.format("7015926373"), "", PDF)})
    assert called == [1] and log[2].decision == "skipped" and log[2].ai_answer == "" and dest.appended == []


def test_a_yes_is_not_forwarded_when_the_rules_go_to_several_mailboxes(db_session, setup, answers):
    t, box, src = setup
    from app.models.connected_mailbox import ConnectedMailbox
    from app.core.mail_crypto import encrypt_secret

    other = ConnectedMailbox(provider="zoho", email="cargora.seaimport@4s.com", host="imap.zoho.in",
                             app_password_encrypted=encrypt_secret("x"), tenant_id=t.id)
    db_session.add(other)
    db_session.commit()
    db_session.add(MailIntakeRule(tenant_id=t.id, source_id=src.id, destination_mailbox_id=other.id, name="Sea",
                                  must_contain=["OCEAN"], any_of=[], never_if=[], senders_allowed=[], senders_blocked=[]))
    _on(db_session, src)
    _, dest, log = _run(db_session, src, {1: (DHL, LANDING.format("7015926372"), "", PDF)})
    assert dest.appended == [] and log[1].decision == "skipped" and "Forward now" in log[1].reason


def test_at_most_max_per_check_are_asked(db_session, setup, answers, monkeypatch):
    _, _, src = setup
    _on(db_session, src, ai="watch")
    monkeypatch.setattr(mail_ai, "MAX_PER_CHECK", 2)
    res, _, _ = _run(db_session, src, {u: (DHL, LANDING.format(f"70159263{u:02d}"), "", PDF) for u in range(1, 5)})
    assert res["ai_asked"] == 2 and len(answers) == 2


# ------------------------------------------------------------------------------------- suggested rules

def _yes_mails(db, src, n, start=0):
    now = datetime.now(timezone.utc)
    for i in range(start, start + n):
        db.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<y{i}@dhl>", uid=100 + i,
                             sender=DHL, subject=LANDING.format(f"70159263{i:02d}"), decision="skipped",
                             ai_answer="yes", ai_note="landing notice", created_at=now - timedelta(hours=i)))
    db.commit()


def test_three_yes_mails_with_different_numbers_become_a_suggestion(db_session, setup):
    _, box, src = setup
    _check(db_session, src, connect=lambda s: FakeIMAP({}))            # approves the Nokia rule (the destination)
    _yes_mails(db_session, src, 2)
    assert mail_ai.refresh_suggestions(db_session, src) == 0
    # a third one, that a person forwarded by hand
    db_session.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id="<y9@dhl>", uid=109, sender=DHL,
                                 subject=LANDING.format("7015926399"), decision="forwarded",
                                 destination_email=box.email, created_at=datetime.now(timezone.utc)))
    db_session.commit()
    assert mail_ai.refresh_suggestions(db_session, src) == 1
    g = db_session.query(MailRuleSuggestion).one()
    assert g.senders_allowed == ["@dhl.com"] and g.must_contain == ["TODAY", "LANDING"]
    assert g.destination_mailbox_id == box.id and "RE:" in g.never_if
    assert g.test["matches"] == 3 and g.test["new"] == 2 and g.test["already_forwarded"] == 1
    assert {e["by"] for e in g.examples} == {"AI", "forwarded by a person"}
    assert mail_ai.refresh_suggestions(db_session, src) == 0          # once


def test_the_same_shipment_three_times_is_not_a_pattern(db_session, setup):
    _, _, src = setup
    now = datetime.now(timezone.utc)
    for i in range(3):
        db_session.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<s{i}@dhl>", uid=200 + i,
                                     sender=DHL, subject=LANDING.format("7015926300"), decision="skipped",
                                     ai_answer="yes", created_at=now))
    db_session.commit()
    assert mail_ai.refresh_suggestions(db_session, src) == 0


def test_approve_adds_an_approved_rule_that_says_where_it_came_from(client, db_session, setup):
    _, box, src = setup
    _check(db_session, src, connect=lambda s: FakeIMAP({}))
    for i in range(3):
        db_session.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<y{i}@dhl>", uid=100 + i,
                                     sender=DHL, subject=LANDING.format(f"70159263{i:02d}"), decision="skipped",
                                     ai_answer="yes", created_at=datetime.now(timezone.utc)))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    login(client, "sa@x.com")
    (g,) = client.get(f"/api/v1/mail-intake/sources/{src.id}/suggestions").json()
    r = client.post(f"/api/v1/mail-intake/suggestions/{g['id']}/approve", json={"never_if": ["RE:"]})
    assert r.status_code == 200, r.text
    rule = r.json()
    assert rule["approval"] == "approved" and rule["origin"].startswith("AI suggestion, approved by")
    assert rule["senders_allowed"] == ["@dhl.com"] and rule["never_if"] == ["RE:"]
    assert client.post(f"/api/v1/mail-intake/suggestions/{g['id']}/approve").status_code == 409
    assert client.get(f"/api/v1/mail-intake/sources/{src.id}/suggestions").json() == []
    # the next such mail goes through the rule - no AI
    src.mode, src.ai_check = "on", "on"
    src.last_uid, src.uid_validity = 0, "77"
    db_session.commit()
    dest = FakeIMAP({})
    mail_ai_calls = []
    import app.core.mail_ai as m
    orig, m.ask = m.ask, lambda **kw: mail_ai_calls.append(1) or ("no", "")
    try:
        from app.core import mail_intake as mi

        mi.check_source(db_session, src, connect=lambda s: DocIMAP({1: (DHL, LANDING.format("7015926377"), "", PDF)}),
                        connect_dest=lambda b: dest)
    finally:
        m.ask = orig
    assert len(dest.appended) == 1 and mail_ai_calls == []


def test_a_rejected_suggestion_is_never_made_again(client, db_session, setup):
    _, _, src = setup
    for i in range(3):
        db_session.add(MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<y{i}@dhl>", uid=100 + i,
                                     sender=DHL, subject=LANDING.format(f"70159263{i:02d}"), decision="skipped",
                                     ai_answer="yes", created_at=datetime.now(timezone.utc)))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    login(client, "sa@x.com")
    (g,) = client.get(f"/api/v1/mail-intake/sources/{src.id}/suggestions").json()
    assert client.post(f"/api/v1/mail-intake/suggestions/{g['id']}/reject").json()["status"] == "rejected"
    assert client.get(f"/api/v1/mail-intake/sources/{src.id}/suggestions").json() == []
    assert db_session.query(MailRuleSuggestion).count() == 1


def test_suggestions_are_super_admin_only(client, db_session, setup):
    _, _, src = setup
    make_user(db_session, role=TENANT_ADMIN, tenant=setup[0], email="ta@x.com")
    login(client, "ta@x.com")
    assert client.get(f"/api/v1/mail-intake/sources/{src.id}/suggestions").status_code == 403


def test_switch_and_log_filter(client, db_session, setup):
    _, _, src = setup
    _yes_mails(db_session, src, 1)
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    login(client, "sa@x.com")
    out = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"ai_check": "watch"}).json()
    assert out["ai_check"] == "watch" and out["ai_today"] == {"yes": 1}
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"ai_check": "always"}).status_code == 422
    rows = client.get(f"/api/v1/mail-intake/log?source_id={src.id}&ai=yes").json()
    assert len(rows) == 1 and rows[0]["ai_answer"] == "yes"
