"""Production Support's "Wrong mail" button (28 Dec 2026): the job is put away and the customer mailbox the mail came
from ignores similar mails - never words that would have stopped a real job."""
from datetime import datetime, timezone

import pytest

from app.core import mail_intake as mi
from app.core import wrong_mail as wm
from app.models.email_seen import EmailSeen
from app.models.job import Job
from app.models.mail_intake import MailIntakeLog
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR, SUPPORT, TENANT_ADMIN
from app.schemas.mail_intake import clean_ignore_list
from tests.conftest import login, make_user
from tests.test_mail_intake import setup  # noqa: F401 - the fixture

KN = "asha@kuehne-nagel.com"
WRONG = "RE:  Shipping Bill regarding 9 X 40 feet Containers"


@pytest.fixture()
def desk(db_session, setup):  # noqa: F811
    t, _, src = setup
    g = TemplateGroup(tenant_id=t.id, name="Sea export", status="ready")
    db_session.add(g)
    db_session.flush()
    db_session.add(TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="Invoice", is_required=True))
    make_user(db_session, email="desk@axiora-desk.com", role=SUPPORT)

    def mail(n, subject, *, ref=None, in_erp=False, logged=True, sender=KN):
        job = None
        if ref:
            job = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted",
                      erp_first_submitted_at=datetime.now(timezone.utc) if in_erp else None)
            db_session.add(job)
            db_session.flush()
            db_session.add(EmailSeen(message_id=f"<m{n}@x>", verdict="matched", job_id=job.id, sender=sender, subject=subject))
        if logged:
            db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id=f"<m{n}@x>", uid=n, sender=sender,
                                         subject=subject, decision="forwarded", rule_name="Export", created_at=datetime.now(timezone.utc)))
        db_session.commit()
        return job
    return src, mail


def _auth(client, email):
    client.cookies.clear()
    r = login(client, email)          # the login lives in a cookie
    assert r.status_code == 200, r.text
    return {}


def setup_tenant(db, job):
    from app.models.tenant import Tenant

    return db.get(Tenant, job.tenant_id)


def _headers(client):
    return _auth(client, "desk@axiora-desk.com")


def test_words_and_sender_together():
    entry = clean_ignore_list(["leo  copy + @Agent.com"])
    assert entry == ["LEO COPY + @agent.com"]
    assert mi.ignored(entry, "a@agent.com", "Re: LEO copy 22")
    assert mi.ignored(entry, "a@other.com", "Re: LEO copy 22") is None
    assert mi.ignored(entry, "a@agent.com", "PRE ALERT 22") is None
    with pytest.raises(ValueError):
        clean_ignore_list(["LEO COPY + agent"])


def test_phrases_hold_no_numbers_and_never_one_word():
    got = wm.phrases("RE: LEO COPY EXP2627-296 FOR SB FILING ROTTERDAM 363IIN0073805")
    assert "LEO COPY" in got and "SB FILING" in got
    assert all(" " in p and not any(c.isdigit() for c in p) for p in got)


def test_the_button_puts_the_job_away_and_adds_the_rule(client, db_session, desk):
    src, mail = desk
    job = mail(1, WRONG, ref="JOB-W")
    mail(2, "Shipping Bill draft for booking 5", ref="JOB-REAL", in_erp=True)
    h = _headers(client)
    info = client.get(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h).json()
    assert info["mailbox"] == src.email and info["rule"] == "Export"
    entry = info["suggestion"]["entry"]
    assert entry == "SHIPPING BILL REGARDING + @kuehne-nagel.com" and info["suggestion"]["real_jobs"] == []
    # words that also carried a real job are refused, and nothing changes
    r = client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h, json={"entry": "SHIPPING BILL + @kuehne-nagel.com"})
    assert r.status_code == 409 and "JOB-REAL" in r.json()["detail"]
    db_session.refresh(job)
    assert job.archived_at is None
    r = client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h, json={"entry": entry})
    assert r.status_code == 200, r.text
    db_session.refresh(job)
    db_session.refresh(src)
    assert src.ignore_list == [entry] and job.archived_at is not None and "Wrong mail" in job.archived_note
    assert mi.ignored(src.ignore_list, KN, "RE: Shipping Bill regarding 4 X 20")


def test_entry_must_name_the_sender_and_match_this_mail(client, desk):
    _, mail = desk
    job = mail(1, WRONG, ref="JOB-W")
    h = _headers(client)
    for bad in ("SHIPPING BILL", "@kuehne-nagel.com", "LEO COPY + @kuehne-nagel.com"):
        assert client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h, json={"entry": bad}).status_code == 422


def test_hand_forwarded_mail_archives_the_job_only(client, db_session, desk):
    src, mail = desk
    job = mail(1, WRONG, ref="JOB-H", logged=False)
    h = _headers(client)
    assert client.get(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h).json()["mailbox"] is None
    assert client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h,
                       json={"entry": "SHIPPING BILL REGARDING + @kuehne-nagel.com"}).status_code == 409
    assert client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=h, json={}).status_code == 200
    db_session.refresh(job)
    assert job.archived_at is not None and not src.ignore_list


def test_not_for_a_job_in_the_erp_nor_for_other_roles(client, db_session, desk):
    _, mail = desk
    job = mail(1, WRONG, ref="JOB-E", in_erp=True)
    assert client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=_headers(client), json={}).status_code == 409
    make_user(db_session, email="ta@x.com", role=TENANT_ADMIN, tenant=setup_tenant(db_session, job))
    make_user(db_session, email="op@x.com", role=OPERATOR, tenant=setup_tenant(db_session, job))
    assert client.post(f"/api/v1/support/jobs/{job.id}/wrong-mail", headers=_auth(client, "op@x.com"), json={}).status_code == 403
