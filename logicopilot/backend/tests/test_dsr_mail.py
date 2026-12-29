"""Many DSRs per company: each customer's own layout, typed values, and the mail - never twice by itself on one day,
held when the ERP values are old, nothing without jobs, and Cargora named nowhere. Made-up customers only."""
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import dsr, dsr_formats, dsr_mail as dm
from app.core.mail_crypto import encrypt_secret
from app.models.dsr import DsrProfile, DsrSend, ErpJobDetail
from app.models.erp_job_register import ErpJobRegister
from app.models.erp_learning import ErpLearningRun
from app.models.job import Job, JobFieldValue
from app.models.ooc_copies import OocMailbox
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

NOW = datetime(2026, 12, 29, 3, 35, tzinfo=timezone.utc)          # Tuesday 09:05 India
NO = "MAA/SI/00001/26-27"


class Smtp:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def __call__(self, host):
        self.host = host
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def login(self, user, password):
        self.user = user

    def send_message(self, msg):
        if self.fail:
            raise OSError("no answer")
        self.sent.append(msg)


@pytest.fixture()
def world(db_session):
    db = db_session
    t = make_tenant(db, name="Made Up Logistics")
    box = OocMailbox(tenant_id=t.id, email="ops@madeup.example", provider="zoho", host="imap.zoho.in",
                     app_password_encrypted=encrypt_secret("pw"), mode="paused")
    db.add(box)
    db.flush()
    start = dsr_formats.start("nokia") | {"name": "ACME", "customer": "ACME", "enabled": True, "mail_mode": "auto",
                                          "mailbox_id": box.id, "mail_to": "a@acme.example", "mail_cc": "b@acme.example"}
    p = dsr.save_profile(db, t.id, start, by="x")
    p.cleared_from, p.updated_at = date(2026, 12, 1), NOW - timedelta(days=3)
    g = TemplateGroup(tenant_id=t.id, name="Sea Import", status="approved")
    db.add(g)
    db.flush()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-X1", status="completed")
    db.add(job)
    db.flush()
    for label, row, read, fixed in (("Supplier Name", 0, "READ SUPPLIER", "RIGHT SUPPLIER"), ("vessel_name", 0, "MV TEST", None),
                                    ("voyage_number", 0, "12E", None), ("container_number", 0, "AAAU1234567", None),
                                    ("container_number", 1, "BBBU1234567", None), ("container_type", 0, "40HC", None),
                                    ("container_type", 1, "20GP", None)):
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, row_index=row, extracted_value=read, corrected_value=fixed))
    db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=NO, branch="MAA", stream="Sea Import", customer="SOMEBODY", party_name="ACME INDIA",
                          job_date=date(2026, 12, 20), be_sb_no="1234567", cargora_job_id=job.id, dest_port="(INMAA1) Chennai Sea"))
    db.add(ErpJobRegister(tenant_id=t.id, erp_job_no="BLR/SI/00002/26-27", branch="BLR", stream="Sea Import", party_name="ACME INDIA",
                          job_date=date(2026, 12, 20)))
    db.add(ErpJobDetail(tenant_id=t.id, erp_job_no=NO, read_at=NOW - timedelta(hours=10), data={
        "be_no": "1234567", "mbl_no": "MBL9", "hbl_no": "HBL9", "bcd": "100.00", "sws": "10.00", "igst": "199.89",
        "assessable_value": "1000.50", "duty_total": "310.00", "milestones": {"Assessed": "21-Dec-2026 20:52", "Duty Paid": "22-Dec-2026 10:00"}}))
    db.commit()
    return t, p, box


def _nokia_row(db, p):
    s = dsr.build(db, p)["sheets"][0]
    return s, s["rows"][0]


def test_every_layout_builds_its_own_headings(db_session, world):
    from openpyxl import load_workbook

    t, p, _box = world
    want = {"foxconn_technology": (["LIVE", "CLEARED"], 30, 31), "nokia": (["LIVE", "DUTY CAME BILLS"], 35, 35),
            "expeditors": (["Live", "Cleared"], 21, 21), "kuehne_nagel": (["Sea Import"], 21, None),
            "husky": (["Current Job", "Cleared Job"], 24, 24), "seg": (["Intransit Shpts", "Duty", "Cleared Shpts"], 22, 20)}
    for key, (names, live, cleared) in want.items():
        s = dsr_formats.start(key)
        for k in ("columns", "cleared_columns", "sheets", "cleared_sheet"):
            setattr(p, k, s[k])
        built = dsr.build(db_session, p)
        wb = load_workbook(io.BytesIO(dsr.to_excel(built)))
        assert wb.sheetnames == names and len(list(wb[names[0]][1])) == live, key
        assert len(built["sheets"][0]["rows"]) == 1
        if cleared:
            assert len(list(wb[names[-1]][1])) == cleared, key
        for f in (s["columns"], s["cleared_columns"], *[x.get("columns", []) for x in s["sheets"]]):
            assert len({c["key"] for c in f}) == len(f), key


def test_the_duty_the_milestones_and_the_linked_job_fill_the_row(db_session, world):
    t, p, _box = world
    s, r = _nokia_row(db_session, p)
    assert [r[k] for k in ("bcd", "sws", "igst", "ass_value", "duty_total")] == [100, 10, 199.89, 1000.5, 310]
    assert r["duty_paid_date"] == "22.12.2026" and r["duty_came"] == "DUTY CAME ON : 21.12.2026"
    assert (r["mbl"], r["hbl"]) == ("MBL9", "HBL9")                                 # the register has none
    assert r["supplier"] == "RIGHT SUPPLIER" and r["vessel"] == "MV TEST / 12E"     # a correction wins
    assert r["container_no"] == "AAAU1234567, BBBU1234567" and (r["containers"], r["c20"], r["c40"]) == (2, 1, 1)
    assert len(s["rows"]) == 1                                                      # the Bangalore job is not on it


def test_a_typed_value_wins_and_survives_and_is_never_a_formula(client, db_session, world):
    from openpyxl import load_workbook

    t, p, _box = world
    make_user(db_session, email="ta@x.com", role=TENANT_ADMIN, tenant=t)
    login(client, "ta@x.com")

    def put(col, value, job=NO):
        return client.put(f"/api/v1/dsr/{p.id}/cell", json={"job": job, "column": col, "value": value}).status_code
    assert put("remarks", "=1+1") == 200 and put("duty_total", "311") == 200
    assert put("ref", "X") == 400 and put("nothing", "X") == 400 and put("remarks", "X", "BLR/SI/00002/26-27") == 404
    d = db_session.query(ErpJobDetail).one()
    d.data = {**d.data, "duty_total": "999.00"}                                     # read again: the typed one stays
    db_session.commit()
    s, r = _nokia_row(db_session, p)
    assert r["duty_total"] == "311" and r["remarks"] == "=1+1"
    ws = load_workbook(io.BytesIO(dsr.to_excel(dsr.build(db_session, p))))["LIVE"]
    assert ws.cell(row=2, column=s["columns"].index("remarks") + 1).data_type == "s"
    assert put("duty_total", "") == 200
    assert _nokia_row(db_session, p)[1]["duty_total"] == 999


def _rows(db):
    db.expire_all()
    return [(r.status, r.reason) for r in db.query(DsrSend).order_by(DsrSend.created_at).all()]


def test_it_goes_once_at_its_time_from_the_companys_mailbox_and_names_nobody_else(db_session, world):
    t, p, box = world
    smtp = Smtp()
    assert dm.tick(db_session, NOW - timedelta(minutes=10), smtp) == {} and dm.tick(db_session, NOW - timedelta(days=2), smtp) == {}   # not yet; Sunday
    assert dm.tick(db_session, NOW, smtp) == {"sent": 1}
    assert dm.tick(db_session, NOW, smtp) == {} and dm.tick(db_session, NOW + timedelta(minutes=30), smtp) == {}
    msg = smtp.sent[0]
    assert len(smtp.sent) == 1 and smtp.host == "smtp.zoho.in" and smtp.user == "ops@madeup.example"
    assert (msg["To"], msg["Cc"], msg["From"]) == ("a@acme.example", "b@acme.example", "ops@madeup.example")
    assert msg["Subject"] == "ACME - Daily Status Report - 29.12.2026"
    assert "Made Up Logistics" in msg.get_body().get_content() and b"cargora" not in msg.as_bytes().lower()
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(next(msg.iter_attachments()).get_content()))
    assert not any(b"cargora" in z.read(n).lower() for n in z.namelist())
    row = db_session.query(DsrSend).one()
    assert row.status == "sent" and row.jobs == 1 and row.message_id == msg["Message-ID"] and row.sent_by == ""


def test_a_failed_or_unclear_send_is_not_repeated_by_itself(db_session, world):
    t, p, _box = world
    assert dm.tick(db_session, NOW, Smtp(fail=True)) == {"error": 1}
    good = Smtp()
    assert dm.tick(db_session, NOW + timedelta(minutes=10), good) == {} and good.sent == []
    db_session.query(DsrSend).update({"status": "sending"})                         # stopped in the middle
    db_session.commit()
    assert dm.tick(db_session, NOW + timedelta(minutes=20), good) == {} and good.sent == []


def test_old_or_failed_reads_hold_it_and_a_fresh_read_lets_it_go(db_session, world):
    t, p, _box = world
    smtp = Smtp()
    db_session.add(ErpLearningRun(kind="dsr", tenant_id=t.id, status="failed", error="login down", created_at=NOW - timedelta(hours=9)))
    db_session.commit()
    assert dm.tick(db_session, NOW, smtp) == {"held": 1} and "login down" in _rows(db_session)[0][1]
    db_session.add(ErpLearningRun(kind="dsr", tenant_id=t.id, status="done", created_at=NOW - timedelta(minutes=30)))
    db_session.query(ErpJobDetail).update({"read_at": NOW - timedelta(days=2)})
    db_session.query(DsrSend).update({"updated_at": NOW - timedelta(minutes=10)})
    db_session.commit()
    assert dm.tick(db_session, NOW, smtp) == {"held": 1} and "1 of 1 open jobs" in _rows(db_session)[0][1]
    db_session.query(ErpJobDetail).update({"read_at": NOW})
    db_session.query(DsrSend).update({"updated_at": NOW - timedelta(minutes=10)})
    db_session.commit()
    assert dm.tick(db_session, NOW + timedelta(hours=3), smtp) == {}                # too late in the day: a person's call
    assert dm.tick(db_session, NOW + timedelta(minutes=20), smtp) == {"sent": 1} and len(smtp.sent) == 1


def test_no_jobs_sends_nothing_and_review_waits_for_a_person(db_session, world):
    t, p, _box = world
    smtp = Smtp()
    p.mail_mode = "review"
    db_session.commit()
    assert dm.tick(db_session, NOW, smtp) == {"review": 1} and smtp.sent == []
    out = dm.send_now(db_session, p, by="Asha", now=NOW, smtp_factory=smtp)
    assert out["row"].status == "sent" and out["row"].sent_by == "Asha" and len(_rows(db_session)) == 1
    db_session.query(ErpJobRegister).delete()
    db_session.query(DsrSend).delete()
    p.mail_mode = "auto"
    db_session.commit()
    assert dm.tick(db_session, NOW, smtp) == {"no_jobs": 1} and len(smtp.sent) == 1
    assert "no jobs" in dm.send_now(db_session, p, by="Asha", now=NOW, smtp_factory=smtp)["error"]


def test_send_now_asks_first_when_the_values_are_old_and_replaces_the_automatic_one(db_session, world):
    t, p, _box = world
    smtp = Smtp()
    db_session.query(ErpJobDetail).update({"read_at": NOW - timedelta(days=3)})
    db_session.commit()
    early = NOW - timedelta(minutes=20)
    assert "hold" in dm.send_now(db_session, p, by="Asha", now=early, smtp_factory=smtp) and smtp.sent == []
    assert dm.send_now(db_session, p, by="Asha", anyway=True, now=early, smtp_factory=smtp)["row"].status == "sent"
    db_session.query(ErpJobDetail).update({"read_at": NOW})
    db_session.commit()
    assert dm.tick(db_session, NOW, smtp) == {} and len(smtp.sent) == 1              # not a second one to the customer


def test_a_mail_that_would_name_cargora_is_held(db_session, world):
    t, p, _box = world
    dsr.type_cell(db_session, p, NO, "remarks", "see Cargora", by="x")
    smtp = Smtp()
    assert dm.tick(db_session, NOW, smtp) == {"held": 1} and smtp.sent == []
    assert "names Cargora" in _rows(db_session)[0][1]


def test_our_own_dsr_mail_is_never_a_pre_alert(db_session, world):
    from app.core.mail_intake import _parse_headers

    t, p, _box = world
    msg, _name = dm.message(db_session, p, dsr.build(db_session, p), NOW)
    assert _parse_headers(msg.as_bytes())["x_cargora"] == "dsr"


def test_one_customer_at_two_branches_is_two_dsrs(db_session, world):
    t, p, _box = world
    q = dsr.save_profile(db_session, t.id, dsr.profile_out(p) | {"name": "ACME BLR", "branches": ["BLR"], "mail_mode": "off"}, by="x")
    assert [r.erp_job_no for r in dsr.scope_rows(db_session, q)] == ["BLR/SI/00002/26-27"]
    assert dsr.same_jobs(db_session, t.id, dsr.profile_out(q), q.id) == "" and db_session.query(DsrProfile).count() == 2
