"""Questions to a customer about one job, asked in their own ticked WhatsApp group."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.core import bi_queue, support_inbox as inbox, support_questions as sq
from app.models.job import Job
from app.models.job_event import JobEvent
from app.models.support_item import SupportItem
from app.models.support_whatsapp import SupportWaGroup, SupportWaQuestion, SupportWaReport
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_support_inbox import API, _owner, _run, _send, fake  # noqa: F401

BASE = datetime(2026, 12, 29, 5, 0, tzinfo=timezone.utc)            # Tuesday, 10:30 am here


def _groups(db, tenant, *names, **kw):
    out = {}
    for i, n in enumerate(names):
        out[n] = SupportWaGroup(jid=f"{i + 1}@g.us", name=n, watching=True, watch_since=BASE - timedelta(days=9),
                                tenant_id=tenant.id, **kw)
        db.add(out[n])
    db.commit()
    return out


def _job(db, tenant, mode, ref="JOB-86856F"):
    tpl = TemplateGroup(tenant_id=tenant.id, name=mode, status="ready", mode=mode)
    db.add(tpl)
    db.flush()
    job = Job(tenant_id=tenant.id, group_id=tpl.id, reference=ref, status="extracted")
    db.add(job)
    db.commit()
    return job


@pytest.fixture()
def live(fake, monkeypatch, db_session):  # noqa: F811
    clock = {"t": BASE}
    monkeypatch.setattr(inbox, "now", lambda: clock["t"])
    monkeypatch.setattr(bi_queue, "live", lambda _t: {"worker": "w1"})
    inbox.channel(db_session).status = "connected"
    db_session.commit()
    sent = []
    monkeypatch.setattr(bi_queue, "enqueue_send", lambda t, j: sent.append(j))
    return clock, sent


REAL = ("4S -Air -CARGORA", "4S Cargora  Support", "4s Sea Export - Cargora", "4S Testing Phase (Air export)",
        "4S Testing Phase (Sea Export)", "Ticker test")


def test_the_group_follows_the_kind_of_job_and_is_never_a_test_group(db_session):
    t = make_tenant(db_session)
    _groups(db_session, t, *REAL)
    pick = lambda mode: sq.pick_group(db_session, _job(db_session, t, mode, mode)).name  # noqa: E731
    assert pick("Air Import") == "4S -Air -CARGORA" and pick("Air Export") == "4S -Air -CARGORA"
    assert pick("Sea Export") == "4s Sea Export - Cargora"
    assert pick("Sea Import") == "4S Cargora  Support"


def test_another_customers_or_an_unticked_group_is_never_used(db_session):
    t, other = make_tenant(db_session), make_tenant(db_session, "Other")
    _groups(db_session, other, "Other Air", "Other Support")
    job = _job(db_session, t, "Air Import")
    assert sq.pick_group(db_session, job) is None
    g = SupportWaGroup(jid="77@g.us", name="Air", watching=False, watch_since=BASE, tenant_id=t.id)
    db_session.add(g)
    db_session.commit()
    assert sq.pick_group(db_session, job) is None


def test_asked_once_in_office_hours_and_not_too_often(db_session, live, monkeypatch):
    clock, sent = live
    t = make_tenant(db_session)
    _groups(db_session, t, *REAL)
    job = _job(db_session, t, "Air Import")
    q = sq.ask(db_session, job, "Branch", "Which branch should file this job?", "Claude")
    assert sent == [{"send_id": q.id, "kind": "question", "jid": "1@g.us", "at": BASE.timestamp(),
                     "text": "*JOB-86856F*\nWhich branch should file this job?"}]
    with pytest.raises(ValueError, match="already asked"):
        sq.ask(db_session, job, "branch", "Which branch should file this job?", "Claude")
    for bad in (BASE + timedelta(hours=10), BASE - timedelta(hours=4), datetime(2026, 12, 27, 6, tzinfo=timezone.utc)):
        clock["t"] = bad
        with pytest.raises(ValueError, match="office hours"):
            sq.ask(db_session, job, "date", "What is the invoice date?", "Claude")
    clock["t"] = BASE
    monkeypatch.setattr(sq, "PER_DAY", 1)
    db_session.query(SupportWaQuestion).update({"created_at": BASE})
    with pytest.raises(ValueError, match="already asked in this group today"):
        sq.ask(db_session, job, "date", "What is the invoice date?", "Claude")
    monkeypatch.setattr(sq, "PER_DAY", 9)
    inbox.channel(db_session).status = "reconnecting"
    with pytest.raises(ValueError, match="not connected"):
        sq.ask(db_session, job, "date", "What is the invoice date?", "Claude")
    # One that could not go may be asked again.
    inbox.channel(db_session).status = "connected"
    inbox.handle_event(db_session, {"type": "failed", "send_id": q.id, "error": "This group is not ticked."})
    assert q.status == "failed" and sq.ask(db_session, job, "branch", "Which branch should file this job?", "Claude")


def _asked(db, tenant):
    g = _groups(db, tenant, "120 Air")["120 Air"]
    g.jid = "120363@g.us"
    job = _job(db, tenant, "Air Import")
    q = sq.ask(db, job, "branch", "Which branch should file this job?", "Claude")
    q.created_at = BASE
    inbox.handle_event(db, {"type": "sent", "send_id": q.id, "wa_id": "OURS"})
    assert q.status == "sent" and q.wa_id == "OURS"
    return job, q


def test_a_reply_is_the_answer_and_makes_no_ticket(client, db_session, live, monkeypatch):
    t = make_tenant(db_session)
    job, q = _asked(db_session, t)
    _send(client, "A1", "Cochin", quoted="OURS")
    asked = _run(db_session, monkeypatch)
    db_session.expire_all()
    assert asked == [] and db_session.query(SupportItem).count() == 0
    assert q.status == "answered" and [(a["by"], a["text"]) for a in q.answers] == [("Neela", "Cochin")]
    assert db_session.query(SupportWaReport).one().result == "answer"
    notes = [e.note for e in db_session.query(JobEvent).filter(JobEvent.job_id == job.id)]
    assert any("Asked in the WhatsApp group" in n for n in notes) and any("Neela answered" in n for n in notes)


def test_an_answer_without_a_reply_is_seen_by_the_ai_and_a_problem_still_makes_a_ticket(client, db_session, live, monkeypatch):
    t = make_tenant(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="owner@x.com", full_name="Owner")
    _job_, q = _asked(db_session, t)
    _send(client, "A1", "Cochin for Amphenol")
    _send(client, "A2", "Weight is wrong in 4327")
    asked = _run(db_session, monkeypatch, [
        {"action": "answer", "question": "Q1", "messages": [1]},
        {"action": "new", "title": "Weight wrong", "messages": [2]}])
    assert "Questions we asked in this group" in asked[0][0] and "Which branch" in asked[0][0]
    db_session.expire_all()
    assert q.status == "answered" and q.answers[0]["text"] == "Cochin for Amphenol"
    assert [i.title for i in db_session.query(SupportItem)] == ["Weight wrong"]


def test_an_answer_to_no_known_question_is_kept_as_a_ticket(client, db_session, live, monkeypatch):
    t = make_tenant(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="owner@x.com", full_name="Owner")
    _asked(db_session, t)
    _send(client, "A1", "Invoice wrong")
    _run(db_session, monkeypatch, [{"action": "answer", "question": "Q9", "title": "Invoice wrong", "messages": [1]}])
    assert db_session.query(SupportItem).count() == 1


def test_only_the_owner_can_ask(client, db_session, live):
    t = make_tenant(db_session)
    _groups(db_session, t, *REAL)
    job = _job(db_session, t, "Sea Export")
    body = {"job_id": job.id, "topic": "credit limit", "text": "The ERP shows credit limit exceeded. Please check."}
    make_user(db_session, role=SUPER_ADMIN, email="boss@x.com")
    login(client, "boss@x.com")
    assert client.post(f"{API}/questions", json=body).status_code == 404
    _owner(client, db_session)
    assert client.post(f"{API}/questions", json=body).status_code == 200
    assert client.post(f"{API}/questions", json=body).status_code == 409
    row = client.get(f"{API}/questions").json()["questions"][0]
    assert row["job"] == job.reference and row["group"] == "4s Sea Export - Cargora" and row["status"] == "sending"
    assert json.dumps(row)
