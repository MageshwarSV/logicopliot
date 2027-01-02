"""Alert mails to a customer's own managers (app/core/manager_alerts.py)."""
import itertools
from datetime import datetime, timedelta, timezone

import pytest

from app.core import manager_alerts as ma
from app.core import support_alerts as sa
from app.models.job import Job
from app.models.ooc_copies import OocCopy, OocMailbox
from app.models.support_activity import SupportActivity
from tests.conftest import make_tenant, make_user

NOW = datetime.now(timezone.utc)
_n = itertools.count(1)


def put(db, **kw):
    now = sa.get_config(db)
    sa.set_config(db, now["sla"], kw.pop("alert_emails", now["alert_emails"]), **kw)


@pytest.fixture()
def w(db_session):
    db = db_session
    t = make_tenant(db, name="Acme")

    def person(mail, role, streams=None, branches=()):
        u = make_user(db, tenant=t, email=mail, role=role)
        u.manager_view = {"streams": streams, "branches": list(branches)} if streams else None
        return u
    people = {"se": person("se@a.in", "manager", ["Sea Export"], ["MAA"]),
              "si": person("si@a.in", "manager", ["Sea Import"], ["MAA"]),
              "rest": person("rest@a.in", "tenant_admin", ["Sea Export", "Sea Import", "Air Export", "Air Import"], ["BLR", "HYD"]),
              "none": person("boss@a.in", "tenant_admin")}
    boxes = {k: OocMailbox(tenant_id=t.id, email=f"{k}@a.in", copy_kind=k, name=k, host="imap.zoho.in", mode="on",
                           app_password_encrypted="-", live_from=NOW - timedelta(days=9)) for k in ("ooc", "leo")}
    db.add_all(boxes.values())
    db.commit()
    put(db, alert_emails=["us@axiora.in"], manager_mail={t.id: {"mode": "on", "cc": ["cc@a.in"]}})
    out = []

    def send(_db, tid, to, cc, subject, body, **kw):
        out.append({"to": to, "cc": cc, "subject": subject, "body": body, **kw})
    w = type("W", (), {"db": db, "t": t, "people": people, "boxes": boxes, "out": out, "send": staticmethod(send)})

    def copy(kind, status, hours=5, **kw):
        c = OocCopy(**{"tenant_id": t.id, "mailbox_id": boxes[kind].id, "copy_kind": kind, "message_id": f"m{next(_n)}", "mode": "Sea",
                       "be_no": str(1000 + next(_n)), "status": status, "received_at": NOW - timedelta(hours=hours), **kw})
        db.add(c)
        db.commit()
        return c
    w.copy = staticmethod(copy)
    w.run = staticmethod(lambda hours=0: ma.run(db, NOW + timedelta(hours=hours), send))
    return w


def test_each_manager_gets_only_their_type_and_branch(w):
    w.copy("leo", "no_chain", erp_job_no="MAA/SE/04437/26-27", party_name="ZF", be_no="1131064")
    w.copy("ooc", "no_email", erp_job_no="BLR/SI/00012/26-27", quotation="ACME", be_no="55")
    assert w.run() == 2
    got = {m["to"][0]: m for m in w.out}
    assert set(got) == {"se@a.in", "rest@a.in"}
    assert "1131064" in got["se@a.in"]["body"] and "MAA/SE/04437/26-27" in got["se@a.in"]["body"]
    assert got["se@a.in"]["cc"] == ["cc@a.in"] and got["se@a.in"]["reply_to"] == ["us@axiora.in"]
    assert "1131064" not in got["rest@a.in"]["body"]


def test_told_once_and_at_most_one_mail_an_hour(w):
    w.copy("leo", "no_chain", erp_job_no="MAA/SE/1/26-27")
    assert w.run() == 1
    w.copy("leo", "pick_chain", erp_job_no="MAA/SE/2/26-27")
    assert w.run(0.5) == 0                                # new, but the last mail is not an hour old
    assert w.run(1.1) == 1
    assert "MAA/SE/2/" in w.out[1]["body"] and "MAA/SE/1/" not in w.out[1]["body"]
    assert w.run(3) == 0


def test_a_mail_that_failed_is_tried_again(w):
    w.copy("leo", "no_chain", erp_job_no="MAA/SE/1/26-27")

    def broken(*a, **k):
        raise OSError("mail server down")
    assert ma.run(w.db, NOW, broken) == 0
    assert w.db.query(SupportActivity).filter_by(kind=ma.KIND).count() == 0
    assert w.run() == 1


def test_off_sends_nothing_and_test_goes_only_to_us(w):
    w.copy("leo", "no_chain", erp_job_no="MAA/SE/1/26-27")
    put(w.db, manager_mail={})
    assert w.run() == 0
    put(w.db, manager_mail={w.t.id: {"mode": "test", "cc": ["cc@a.in"]}})
    assert w.run() == 1
    m = w.out[0]
    assert m["to"] == ["us@axiora.in"] and m["cc"] == [] and m["subject"].startswith("[TEST]") and "se@a.in" in m["body"]
    put(w.db, manager_mail={w.t.id: {"mode": "on"}})      # the test did not use it up
    assert w.run() == 1 and w.out[1]["to"] == ["se@a.in"]


def test_other_settings_keep_the_switch(w):
    put(w.db, alert_emails=["x@y.in"])
    assert sa.get_config(w.db)["manager_mail"] == {w.t.id: {"mode": "on", "cc": ["cc@a.in"]}}


def test_waits_before_telling_about_a_number_without_a_job(w):
    w.copy("leo", "no_job", hours=1, port_code="INMAA1")
    assert ma.find(w.db, w.t.id, NOW) == []
    assert len(ma.find(w.db, w.t.id, NOW + timedelta(hours=4))) == 1


def test_a_copy_without_a_job_takes_the_branch_of_its_port(w):
    w.copy("leo", "sent", erp_job_no="MAA/SE/9/26-27", port_code="INMAA1")
    w.copy("leo", "no_job", port_code="INMAA1")
    w.copy("leo", "no_job", port_code="INXXX1", be_no="777")
    items = {i["branch"]: i for i in ma.find(w.db, w.t.id, NOW)}
    assert set(items) == {"MAA", ""} and items[""]["stream"] == "Sea Export"
    w.run()
    assert sorted(m["to"][0] for m in w.out) == ["rest@a.in", "se@a.in"]       # branch not known: everybody of that type
    assert all("777" in m["body"] for m in w.out)


def test_a_customer_without_email_is_one_line(w):
    for no in ("501", "502", "502"):
        w.copy("ooc", "no_email", erp_job_no="MAA/SI/1/26-27", quotation="ACME LTD", quotation_branch="NORTH", be_no=no)
    (i,) = ma.find(w.db, w.t.id, NOW)
    assert i["text"] == "OOC copies for ACME LTD (NORTH): BE 501, BE 502"


def test_our_own_faults_and_old_or_paused_things_are_not_told(w):
    w.copy("leo", "error", erp_job_no="MAA/SE/1/26-27")
    w.copy("leo", "sent", erp_job_no="MAA/SE/1/26-27")
    w.copy("leo", "no_chain", hours=100, erp_job_no="MAA/SE/1/26-27")
    w.copy("ooc", "no_email", erp_job_no="MAA/SI/1/26-27")
    w.boxes["ooc"].mode = "paused"
    w.db.commit()
    assert ma.find(w.db, w.t.id, NOW) == []


def test_documents_the_robot_could_not_attach(w):
    def job(said, no):
        w.db.add(Job(tenant_id=w.t.id, group_id="g1", reference=f"J{next(_n)}", status="completed", erp_status="ok", erp_submitted_at=NOW,
                     erp_captured={"documents_in_erp": {"value": said}, "ERP_Job_No": {"value": no}}))
    job("Attached: INVOICE. Not attached, add by hand: INVOICE #3, Packing List.", "HYD/AE/1729/26-27")
    job("Attached: INVOICE.", "HYD/AE/1730/26-27")
    w.db.commit()
    assert [i["text"] for i in ma.find(w.db, w.t.id, NOW)] == ["HYD/AE/1729/26-27: INVOICE #3, Packing List"]
    assert w.run() == 1 and w.out[0]["to"] == ["rest@a.in"]


def test_the_mail_goes_from_the_customers_mailbox(w, monkeypatch):
    sent = []

    class Smtp:
        def __init__(self, host): self.host = host
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, user, pw): self.user = user
        def send_message(self, m): sent.append((self.user, m))
    monkeypatch.setattr("app.core.mail_crypto.decrypt_secret", lambda s: "pw")
    ma.deliver(w.db, w.t.id, ["se@a.in"], ["cc@a.in"], "S", "B", reply_to=["us@axiora.in"], smtp_factory=Smtp)
    user, m = sent[0]
    assert user == "leo@a.in" and m["Cc"] == "cc@a.in" and m["Reply-To"] == "us@axiora.in" and m["X-Copy-Forward"]
