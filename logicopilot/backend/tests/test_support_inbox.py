"""Support WhatsApp inbox: one owner only, ticked groups only, messages -> tickets by the AI (faked
here), a plain ticket when the AI is down, and the customers' BI Snapshots untouched."""
import base64
import json
import uuid
from datetime import timedelta

import pytest

from app.core import bi_queue, support_inbox as inbox
from app.core.config import get_settings
from app.models.bi_whatsapp import BiChannel
from app.models.job import Job
from app.models.support_item import SupportItem, SupportItemFile, SupportItemNote
from app.models.support_whatsapp import SupportWaChannel, SupportWaGroup, SupportWaMessage, SupportWaReport
from app.models.template_group import TemplateGroup
from app.models.user import DEVELOPER, SUPER_ADMIN, SUPPORT
from tests.conftest import login, make_tenant, make_user
from tests.test_bi_whatsapp import FakeRedis

API = "/api/v1/support/whatsapp"
WORKER = {"X-WA-Worker-Secret": "s3cret"}
JID = "120363@g.us"


class Redis(FakeRedis):
    def delete(self, k): self.strs.pop(k, None)


@pytest.fixture()
def fake(monkeypatch, tmp_path):
    r = Redis()
    bi_queue.set_client(r)
    st = get_settings()
    monkeypatch.setattr(st, "whatsapp_worker_secret", "s3cret")
    monkeypatch.setattr(st, "support_whatsapp_owner", "Owner@x.com")
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    r.strs[inbox.k_groups()] = json.dumps([{"id": JID, "name": "4S -Air", "participants": 9},
                                           {"id": "999@g.us", "name": "My family", "participants": 4}])
    yield r
    bi_queue.set_client(None)


def _owner(client, db):
    make_user(db, role=SUPPORT, email="owner@x.com", full_name="Owner")
    assert login(client, "owner@x.com").status_code == 200


def _tick(client, tenant, mode="auto"):
    r = client.put(f"{API}/groups", json={"jid": JID, "watching": True, "tenant_id": tenant.id,
                                          "module": "Extraction", "mode": mode})
    assert r.status_code == 200, r.text


def _send(client, wa_id, text="", *, sender="55@lid", name="Neela", photo=b"", group=JID, ago=0, **kw):
    r = client.post("/api/v1/internal/wa/inbox/messages", headers=WORKER, json={
        "group": group, "wa_id": wa_id, "sender": sender, "sender_name": name, "text": text,
        "at": inbox.now().timestamp() - ago, "photo": base64.b64encode(photo).decode(), "photo_type": "image/jpeg", **kw})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _run(db, monkeypatch, *answers):
    """Deal with everything waiting, as if the quiet time had passed. Returns what the AI was sent."""
    asked, left = [], list(answers)

    def ai(system, content):
        asked.append((system, content))
        a = left.pop(0)
        if isinstance(a, Exception):
            raise a
        return {"reports": a}

    monkeypatch.setattr(inbox, "ask_ai", ai)
    monkeypatch.setattr(inbox, "QUIET_SECONDS", 0)
    db.expire_all()
    for g, msgs in inbox.due_batches(db):
        inbox.deal_with(db, g, msgs)
    return asked


def _new(**kw):
    return {"action": "new", "kind": "defect", "title": "Terms entered as CIF", "details": "ERP: CIF. Invoice: EXW.",
            "priority": "high", "module": "Extraction", "job_ref": "", "messages": [1], **kw}


def test_only_the_owner_sees_it(client, db_session, fake, monkeypatch):
    for role, mail in ((SUPPORT, "desk@x.com"), (SUPER_ADMIN, "sa@x.com"), (DEVELOPER, "dev@x.com")):
        make_user(db_session, role=role, email=mail)
        login(client, mail)
        assert client.get(f"{API}/access").json() == {"allowed": False}
        for m, p in (("get", "/status"), ("get", "/groups"), ("get", "/reports"), ("get", "/photos/x"),
                     ("post", "/connect"), ("post", "/disconnect"), ("post", "/groups/refresh"),
                     ("post", "/reports/x/ticket"), ("post", "/reports/x/ignore")):
            assert getattr(client, m)(API + p).status_code in (403, 404), (mail, p)
        assert client.put(f"{API}/groups", json={"jid": JID, "watching": True}).status_code in (403, 404)
        assert client.put(f"{API}/team", json={"id": "x", "on": True}).status_code in (403, 404)
    _owner(client, db_session)
    assert client.get(f"{API}/access").json() == {"allowed": True}
    assert client.get(f"{API}/status").json()["status"] == "off"
    monkeypatch.setattr(get_settings(), "support_whatsapp_owner", "")       # not set up: off for everybody
    assert client.get(f"{API}/access").json() == {"allowed": False}
    assert client.get(f"{API}/status").status_code == 404


def test_link_uses_its_own_tables_and_the_login_is_encrypted(client, db_session, fake):
    _owner(client, db_session)
    assert client.post(f"{API}/connect").json()["status"] == "starting"
    assert inbox.INBOX_ID in fake.sets[bi_queue.TENANTS]
    fake.lists[bi_queue.EVENTS] = [json.dumps({"type": "connected", "tenant_id": inbox.INBOX_ID, "phone": "9111", "name": "S"})]
    url = f"/api/v1/internal/wa/session/{inbox.INBOX_ID}"
    assert client.get(url).status_code == 401
    assert client.put(url, headers=WORKER, json={"state": '{"creds": "secret-keys"}'}).status_code == 200
    db_session.expire_all()
    assert "secret-keys" not in db_session.get(SupportWaChannel, inbox.INBOX_ID).session_enc
    assert client.get(url, headers=WORKER).json() == {"allowed": True, "state": '{"creds": "secret-keys"}'}
    assert db_session.query(BiChannel).count() == 0
    inbox.handle_event(db_session, {"type": "logged_out", "by": "phone"})
    assert client.get(url, headers=WORKER).json()["state"] is None
    assert client.get(f"{API}/status").json()["status"] == "logged_out"


def test_groups_not_ticked_are_never_stored_and_their_messages_dropped(client, db_session, fake):
    _owner(client, db_session)
    t = make_tenant(db_session, name="4S Logistics")
    assert {g["name"] for g in client.get(f"{API}/groups").json()["groups"]} == {"4S -Air", "My family"}
    _tick(client, t)
    assert [g.name for g in db_session.query(SupportWaGroup)] == ["4S -Air"]
    assert list(client.get("/api/v1/internal/wa/inbox/groups", headers=WORKER).json()["groups"]) == [JID]
    assert _send(client, "F1", "dinner?", group="999@g.us") == "not watched"
    assert _send(client, "F2", "old", ago=3600) == "older than the tick"
    assert _send(client, "F3", "TERMS MISMATCH") == "saved"
    assert _send(client, "F3", "TERMS MISMATCH") == "already here"
    client.put(f"{API}/groups", json={"jid": JID, "watching": False})
    assert _send(client, "F4", "after untick") == "not watched"
    assert [m.wa_id for m in db_session.query(SupportWaMessage)] == ["F3"]


def test_photo_then_text_is_one_ticket_with_the_photo(client, db_session, fake, monkeypatch):
    _owner(client, db_session)
    t = make_tenant(db_session, name="4S Logistics")
    grp = TemplateGroup(tenant_id=t.id, name="Air", status="approved", mode="Air Import")
    db_session.add(grp); db_session.commit()
    db_session.add(Job(tenant_id=t.id, group_id=grp.id, reference="MAA/AI/39200/26-27", status="completed")); db_session.commit()
    _tick(client, t)
    _send(client, "P1", photo=b"jpegbytes")
    assert inbox.due_batches(db_session) == []                       # still inside the quiet time
    _send(client, "P2", "TERMS MISMATCH")
    asked = _run(db_session, monkeypatch, [_new(messages=[1, 2], job_ref="39200")])
    assert len(asked) == 1 and any(c["type"] == "image_url" for c in asked[0][1])
    item = db_session.query(SupportItem).one()
    assert (item.source, item.status, item.assigned_to_id, item.tenant_id) == ("whatsapp", "open", None, t.id)
    assert item.job_ref == "MAA/AI/39200/26-27" and item.job_id
    assert '"TERMS MISMATCH"' in item.details and "4S -Air" in item.details and "Reported by Neela" in item.details and item.raised_by_name == "Neela" and item.raised_by_id is None
    f = db_session.query(SupportItemFile).one()
    assert open(f.path, "rb").read() == b"jpegbytes"
    assert _run(db_session, monkeypatch) == [] and db_session.query(SupportItem).count() == 1     # not twice
    rows = client.get(f"{API}/reports").json()["reports"]
    assert rows[0]["result"] == "ticket" and rows[0]["item_key"] == "RD-0001" and len(rows[0]["photos"]) == 1
    assert client.get(f"{API}/photos/{rows[0]['photos'][0]}").content == b"jpegbytes"


def test_two_problems_a_comment_and_not_a_problem(client, db_session, fake, monkeypatch):
    _owner(client, db_session)
    _tick(client, make_tenant(db_session, name="4S Logistics"))
    _send(client, "Q1", "branch wrong 39127")
    _send(client, "Q2", "part no wrong 39127")
    _run(db_session, monkeypatch, [_new(title="Branch wrong", messages=[1]), _new(title="Part number wrong", messages=[2])])
    assert [i.title for i in db_session.query(SupportItem).order_by(SupportItem.number)] == ["Branch wrong", "Part number wrong"]
    _send(client, "Q3", "again same branch issue")
    _send(client, "Q4", "Noted", sender="66@lid", name="Badri")
    _run(db_session, monkeypatch, [{"action": "comment", "ticket": "RD-0001", "messages": [1]}],
         [{"action": "ignore", "reason": "Only says noted", "messages": [1]}])
    assert db_session.query(SupportItem).count() == 2
    assert "again same branch issue" in db_session.query(SupportItemNote).filter(SupportItemNote.kind == "comment").one().text
    passed = db_session.query(SupportWaReport).filter(SupportWaReport.result == "ignored").one()
    r = client.post(f"{API}/reports/{passed.id}/ticket")             # the owner disagrees
    assert r.status_code == 200 and r.json()["item_key"] == "RD-0003"
    assert client.post(f"{API}/reports/{passed.id}/ticket").status_code == 409
    _send(client, "Q5", "x")                                         # a ticket the AI made up -> a new one
    _run(db_session, monkeypatch, [{"action": "comment", "ticket": "RD-0999", "title": "Made up", "messages": [1]}])
    assert db_session.query(SupportItem).count() == 4


def test_our_team_never_makes_a_ticket_and_a_reply_becomes_a_comment(client, db_session, fake, monkeypatch):
    _owner(client, db_session)
    _tick(client, make_tenant(db_session, name="4S Logistics"))
    client.put(f"{API}/team", json={"id": "77@lid", "name": "Divya", "on": True})
    _send(client, "T1", "LUT not captured")
    _run(db_session, monkeypatch, [_new(title="LUT number not captured")])
    _send(client, "T2", "we are fixing it", sender="77@lid", name="Divya", quoted="T1")
    _send(client, "T3", "good morning", sender="", name="Me", from_me=True)
    assert _run(db_session, monkeypatch) == []                       # the AI is not even asked
    assert db_session.query(SupportItem).count() == 1
    n = db_session.query(SupportItemNote).filter(SupportItemNote.kind == "comment").one()
    assert n.text == "we are fixing it" and n.user_name == "Divya (WhatsApp)"


def test_ask_me_first_waits_for_a_yes(client, db_session, fake, monkeypatch):
    _owner(client, db_session)
    _tick(client, make_tenant(db_session, name="4S Logistics"), mode="ask")
    _send(client, "A1", "one"); _send(client, "A2", "two", sender="66@lid")
    _run(db_session, monkeypatch, [_new(title="First thing")], [_new(title="Second thing")])
    assert db_session.query(SupportItem).count() == 0
    out = client.get(f"{API}/reports?result=draft").json()
    assert out["drafts"] == 2
    by = {r["draft_title"]: r["id"] for r in out["reports"]}
    assert client.post(f"{API}/reports/{by['First thing']}/ticket").json()["item_key"] == "RD-0001"
    assert client.post(f"{API}/reports/{by['Second thing']}/ignore").json()["result"] == "ignored"
    assert db_session.query(SupportItem).count() == 1


def test_ai_down_retries_then_keeps_the_report_as_a_plain_ticket(client, db_session, fake, monkeypatch):
    _owner(client, db_session)
    _tick(client, make_tenant(db_session, name="4S Logistics"))
    _send(client, "D1", "QUANTITY NOT TAKEN KPC", photo=b"img")
    monkeypatch.setattr(inbox, "RETRY_SECONDS", 0)
    for n in range(2):
        _run(db_session, monkeypatch, RuntimeError("down"))
        assert db_session.query(SupportItem).count() == 0
    _run(db_session, monkeypatch, RuntimeError("down"))
    item = db_session.query(SupportItem).one()
    assert item.title == "QUANTITY NOT TAKEN KPC" and item.status == "open"
    assert db_session.query(SupportItemFile).count() == 1


def test_deleted_while_waiting_and_a_short_job_number(client, db_session, fake, monkeypatch):
    _owner(client, db_session)
    t = make_tenant(db_session, name="4S Logistics")
    _tick(client, t)
    _send(client, "X1", "oops wrong group")
    assert _send(client, "X1", kind="revoke") == "revoke"
    assert _run(db_session, monkeypatch) == []
    grp = TemplateGroup(tenant_id=t.id, name="Sea", status="approved", mode="Sea Export")
    db_session.add(grp); db_session.commit()
    for ref in ("MAA/SE/04327/26-27", "MAA/AI/14327/26-27"):
        db_session.add(Job(tenant_id=t.id, group_id=grp.id, reference=ref, status="completed"))
    db_session.commit()
    assert inbox.find_job(db_session, "4327", t.id)[0].reference == "MAA/SE/04327/26-27"
    db_session.add(Job(tenant_id=t.id, group_id=grp.id, reference="BLR/AI/4327/26-27", status="completed")); db_session.commit()
    job, note = inbox.find_job(db_session, "4327", t.id)
    assert job is None and "2 jobs" in note


def test_owner_is_told_once_when_the_link_stays_down(client, db_session, fake, monkeypatch):
    told = []
    monkeypatch.setattr(inbox, "_tell_owner", lambda db: told.append(1))
    inbox.handle_event(db_session, {"type": "connected", "phone": "9"})
    inbox.check_link(db_session)                                     # no worker holds it: down from now
    assert told == []
    inbox.channel(db_session).down_since = inbox.now() - timedelta(minutes=11); db_session.commit()
    inbox.check_link(db_session); inbox.check_link(db_session)
    assert told == [1]
    fake.hashes[bi_queue.k_status(inbox.INBOX_ID)] = {"worker": "w1", "state": "connected"}
    inbox.check_link(db_session)
    assert inbox.channel(db_session).down_since is None


def test_late_ticket_reminder_goes_to_one_own_group_and_never_by_itself_before_the_first(client, db_session, fake, monkeypatch):
    """The owner picks one internal group and who is who; Send now queues one message with real tags;
    the daily one starts only after WhatsApp took the first, at the hour, not on Sunday, once a day."""
    from datetime import datetime, timezone

    from app.core import support_reminders as rem

    _owner(client, db_session)
    ash = make_user(db_session, role=SUPPORT, email="ash@x.com", full_name="Ashraf")
    mag = make_user(db_session, role=DEVELOPER, email="mag@x.com", full_name="Magesh")
    TEAM = "999@g.us"
    base = datetime(2026, 12, 28, 3, 0, tzinfo=timezone.utc)            # a Monday, 8:30 am here
    clock = {"t": base}
    monkeypatch.setattr(inbox, "now", lambda: clock["t"])

    def ticket(n, title, days, who, priority="medium", status="open"):
        db_session.add(SupportItem(number=n, kind="defect", title=title, details="", product="", module="", priority=priority,
                                   status=status, assigned_to_id=who and who.id, raised_by_name="x", source="form",
                                   created_at=base - timedelta(days=days)))
        db_session.commit()
    ticket(1, "Old *one* @all\nhere", 5, ash)
    ticket(2, "Urgent", 3, ash, "high", "in_progress")
    ticket(3, "Fresh", 1, ash)
    ticket(4, "Magesh's", 4, mag)
    ticket(5, "Fixed", 9, mag, status="fixed")
    ticket(6, "Nobody's", 3, None)

    def put(**kw):
        return client.put(f"{API}/reminders", json={"jid": TEAM, "hour": 10, "on": True, "members": {}, **kw})
    sent = lambda: [json.loads(x) for x in fake.lists.get(bi_queue.k_send(inbox.INBOX_ID), [])]      # noqa: E731
    remind = lambda: client.get("/api/v1/internal/wa/inbox/groups", headers=WORKER).json()["remind"]  # noqa: E731
    assert remind() == "" and client.post(f"{API}/reminders/send").status_code == 409                  # nothing picked
    assert put(jid="5@s.whatsapp.net").status_code == 422 and put(jid="777@g.us").status_code == 422   # private / unknown
    _tick(client, make_tenant(db_session, name="4S"))
    assert put(jid=JID).status_code == 422                                      # a group that makes tickets
    assert put().status_code == 200 and remind() == TEAM
    assert client.put(f"{API}/groups", json={"jid": TEAM, "watching": True}).status_code == 422       # nor the other way
    r = put(members={ash.id: "55@lid", mag.id: ""}).json()
    assert r["untagged"] == ["Magesh"] and r["count"] == 4 and "@Ashraf, 2 tickets" in r["preview"]

    assert client.post(f"{API}/reminders/send").status_code == 409              # not connected
    inbox.channel(db_session).status = "connected"
    db_session.commit()
    monkeypatch.setattr(bi_queue, "live", lambda t: {"worker": "w1"})
    clock["t"] = base + timedelta(hours=2)                                      # 10:30: not by itself yet
    assert rem.tick(db_session) is False and sent() == []
    assert client.post(f"{API}/reminders/send").json()["last"]["status"] == "sending"
    [job] = sent()
    assert (job["jid"], job["kind"], job["mentions"]) == (TEAM, "reminder", ["55@lid"])
    assert job["text"].splitlines()[2:] == [
        "@55, 2 tickets", "• RD-0002 Urgent: 3 days, in progress, high priority", "• RD-0001 Old one all here: 5 days, not started", "",
        "Magesh, 1 ticket", "• RD-0004 Magesh's: 4 days, not started", "",
        "Not assigned, 1 ticket", "• RD-0006 Nobody's: 3 days, not started", "", "Please press Start on the one you take."]
    assert client.post(f"{API}/reminders/send").status_code == 409              # still being sent

    def event(kind, send_id, **kw):
        inbox.handle_event(db_session, {"type": kind, "send_id": send_id, "tenant_id": inbox.INBOX_ID, **kw})
        return client.get(f"{API}/reminders").json()
    clock["t"] += timedelta(days=1)
    assert event("failed", job["send_id"], error="gone")["started"] is False and rem.tick(db_session) is False
    assert event("sent", "somebody-else")["started"] is False
    assert event("sent", job["send_id"])["started"] is True
    for days, hours, goes in ((1, 1, False), (1, 5, False), (1, 2, True), (1, 2.5, False), (6, 2, False), (7, 2, True)):
        clock["t"] = base + timedelta(days=days, hours=hours)                   # early, too late, on time, again, Sunday, Monday
        assert rem.tick(db_session) is goes, (days, hours)
    assert len(sent()) == 3
    put(on=False)
    clock["t"] = base + timedelta(days=8, hours=2)
    assert rem.tick(db_session) is False
    assert client.get(f"{API}/reminders").json()["people"][0]["member"] in ("55@lid", "")
    login(client, "ash@x.com")
    assert client.get(f"{API}/reminders").status_code == 404 and client.post(f"{API}/reminders/send").status_code == 404
