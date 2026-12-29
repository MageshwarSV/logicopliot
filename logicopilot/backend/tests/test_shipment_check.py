"""Shipment check (app/core/shipment_check.py) in Mail intake: a mail naming an AWB / HAWB Cargora already has is
held (On) or only noted (Watch); a skipped mail from outside naming a number Cargora has never seen is flagged as
a possible missed pre-alert. Off by default - then nothing changes."""
from datetime import datetime, timezone

from app.core import shipment_check as sc
from app.core.mail_crypto import encrypt_secret
from app.models.job import Job, JobFieldValue
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_user
from tests.test_mail_intake import FakeIMAP, _check, setup  # noqa: F401 - the fixture

PRE = ("x@dsv.com", "PRE ALERT // HAWB No : HEL0172433 // 17-12-2026 // NOKIA")


def _on(db, src, check="on"):
    src.mode, src.last_uid, src.uid_validity, src.shipment_check = "on", 0, "77", check
    db.commit()


def _job_with(db, t, hbl):
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db.add(g)
    db.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference="JOB-HEL", status="extracted")
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="HBL No", extracted_value=hbl))
    db.commit()


def _last(db):
    return db.query(MailIntakeLog).order_by(MailIntakeLog.created_at.desc(), MailIntakeLog.uid.desc()).first()


def test_numbers_leave_out_dates_and_master_bills():
    assert sc.numbers("PRE ALERT // HAWB No : HEL0172433 // 17-12-2026 MAWB 160-14596396 20261217") == {"HEL0172433"}
    assert sc.numbers("Today Landing - DHL AWB NO 7015926372 - NOKIA") == {"7015926372"}
    assert sc.numbers("Eway bill aai & ooc copy 08.12.2026") == set()


def test_a_date_with_the_month_name_is_not_a_shipment_number():
    # 22 Dec 2026: "ETD (22-Dec-26 09:05)" was read as "22DEC26" and held four real pre-alerts as "repeat"
    assert sc.numbers("RE: [PRE-ALERT]MB#232-71302442 / PENA2610308 MYPEN - INMAA / ETD (22-Dec-26 09:05:00)") \
        == {"PENA2610308"}
    assert sc.numbers("RE: 22G0590373/ADVANCED STERILIZATION PRODUCTS/HB# 4711989952 / ETA 21DEC2026") \
        >= {"4711989952"}
    for d in ("22DEC26", "21DEC2026", "22-Dec-26", "22.DEC.2026", "DEC22", "DEC-22-2026", "22DECEMBER2026",
              "01JAN27", "15SEPT2026"):
        assert sc._is_date(d), d
        assert sc.numbers(f"PRE ALERT HAWB ABC1234567 ETD {d}") == {"ABC1234567"}, d
    # real house bills that merely contain letters and digits stay numbers
    for n in ("HEL0172433", "PENA2610308", "KULA2605713", "DIM017692730", "SINA2629858", "MAR1234567", "MAR123456",
              "1MAYAB12", "DEC2026A1"):
        assert not sc._is_date(n), n


def test_on_holds_a_mail_whose_hawb_is_already_a_job(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t, "HEL-0172433")
    _on(db_session, src)
    dest = FakeIMAP({})
    res = _check(db_session, src, connect=lambda s: FakeIMAP({1: PRE}), connect_dest=lambda b: dest)
    row = _last(db_session)
    assert res["repeat"] == 1 and dest.appended == []
    assert row.decision == "repeat" and row.flag == sc.FLAG_HELD and "is already job JOB-HEL" in row.reason


def test_watch_only_notes_it_and_still_forwards(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t, "HEL0172433")
    _on(db_session, src, check="watch")
    dest = FakeIMAP({})
    _check(db_session, src, connect=lambda s: FakeIMAP({1: PRE}), connect_dest=lambda b: dest)
    row = _last(db_session)
    assert row.decision == "forwarded" and row.flag == sc.FLAG_WOULD_HOLD and len(dest.appended) == 1


def test_a_number_forwarded_from_another_mailbox_is_held(db_session, setup):
    t, _, src = setup
    other = MailIntakeSource(tenant_id=t.id, email="kamatchi@4s.com", provider="zoho", host="imap.zoho.in",
                             app_password_encrypted=encrypt_secret("y"), mode="on", folder="INBOX")
    db_session.add(other)
    db_session.commit()
    db_session.add(MailIntakeLog(tenant_id=t.id, source_id=other.id, message_id="<earlier@x>", sender="x@dsv.com",
                                 subject="FW: PRE ALERT HEL0172433 NOKIA", decision="forwarded",
                                 created_at=datetime.now(timezone.utc)))
    db_session.commit()
    _on(db_session, src)
    dest = FakeIMAP({})
    _check(db_session, src, connect=lambda s: FakeIMAP({1: PRE}), connect_dest=lambda b: dest)
    row = _last(db_session)
    assert row.decision == "repeat" and "already forwarded from kamatchi@4s.com" in row.reason and dest.appended == []


def test_a_skipped_mail_with_a_new_number_is_a_possible_miss(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t, "5550001111")
    _on(db_session, src, check="watch")
    mails = {1: ("ops@dhl.com", "Today Landing - DHL AWB NO 7015926372 - BOSCH"),       # new number, outside
             2: ("staff@4s.com", "Checklist 7015926373 for approval"),                # the customer's own staff
             3: ("ops@dhl.com", "CARGO DHL AWB No - CARGO 5550001111"),               # already a job
             4: ("ops@dhl.com", "Eway bill aai & ooc copy 08.12.2026")}               # no number
    res = _check(db_session, src, connect=lambda s: FakeIMAP(mails), connect_dest=lambda b: FakeIMAP({}))
    flags = {r.uid: r.flag for r in db_session.query(MailIntakeLog).all()}
    assert res["skipped"] == 4 and res["possible_misses"] == 1
    assert flags == {1: sc.FLAG_NEW, 2: "", 3: "", 4: ""}


def test_off_changes_nothing(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t, "HEL0172433")
    _on(db_session, src, check="off")
    dest = FakeIMAP({})
    _check(db_session, src, connect=lambda s: FakeIMAP({1: PRE, 2: ("ops@dhl.com", "Landing AWB 7015926372")}),
           connect_dest=lambda b: dest)
    assert len(dest.appended) == 1 and {r.flag for r in db_session.query(MailIntakeLog)} == {""}


def test_api_switch_and_log_filter(client, db_session, setup):
    t, _, src = setup
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    assert login(client, "sa@x.com").status_code == 200
    assert client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"shipment_check": "maybe"}).status_code == 422
    r = client.patch(f"/api/v1/mail-intake/sources/{src.id}", json={"shipment_check": "watch"})
    assert r.status_code == 200 and r.json()["shipment_check"] == "watch"
    db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id="<f@x>", sender="ops@dhl.com",
                                 subject="Landing AWB 7015926372", decision="skipped", flag=sc.FLAG_NEW,
                                 created_at=datetime.now(timezone.utc)))
    db_session.commit()
    rows = client.get("/api/v1/mail-intake/log", params={"source_id": src.id, "flag": "new_number"}).json()
    assert len(rows) == 1 and rows[0]["flag"] == "new_number"
    assert client.get("/api/v1/mail-intake/sources").json()[0]["possible_misses_today"] == 1


def test_a_forwarded_mail_that_made_no_job_does_not_hold_the_next(db_session, setup):
    """The agent's first "Pre-Alert Notification" had no documents (no job); the next mail with them must go."""
    from app.models.email_seen import EmailSeen

    t, _, src = setup
    db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id="<first@x>", sender="x@dsv.com",
                                 subject="Pre-Alert Notification HEL0172433", decision="forwarded",
                                 created_at=datetime.now(timezone.utc)))
    db_session.add(EmailSeen(message_id="<first@x>", verdict="no_documents"))
    db_session.commit()
    _on(db_session, src)
    dest = FakeIMAP({})
    _check(db_session, src, connect=lambda s: FakeIMAP({1: PRE}), connect_dest=lambda b: dest)
    assert _last(db_session).decision == "forwarded" and len(dest.appended) == 1


def test_a_possible_miss_needs_a_shipment_word_and_is_flagged_once(db_session, setup):
    t, _, src = setup
    _on(db_session, src, check="watch")
    mails = {1: ("ops@dhl.com", "CARGO DHL AWB No - CARGO 7015926372 BOSCH"),
             2: ("ops@dhl.com", "RE: CARGO DHL AWB No - CARGO 7015926372 BOSCH"),             # same number again
             3: ("sales@vendor.com", "RE: Quotation 1079195807 for invoice INV2026001")}      # no shipment word
    res = _check(db_session, src, connect=lambda s: FakeIMAP(mails), connect_dest=lambda b: FakeIMAP({}))
    assert res["possible_misses"] == 1
    assert {r.uid: r.flag for r in db_session.query(MailIntakeLog)} == {1: sc.FLAG_NEW, 2: "", 3: ""}


def test_an_unlabelled_master_waybill_is_not_the_shipment_when_a_house_is_named():
    # 23 Dec 2026, kamatchi@: the second Flex house under one master was held because the first house's mail
    # had named the same master, with no MAWB label in front of it.
    assert sc.numbers("RE: PRE-ALERT // SIN TO MAA // 217-10886573 // SEC138542369") == {"SEC138542369"}
    assert sc.numbers("RE: <FLEX> PRE-ALERT DOC.  M: 160-13139033  H: TPEA2673607    CNEE/FLEXTRONICS TECH") \
        == {"TPEA2673607"}
    assert sc.numbers("RE: Consol Agent Pack - 23271302475 / PENAA000746 ETD (2026-12-23   09:05) / "
                      "ETA (2026-12-25 10:45) / From MYPEN / To INMAA") == {"PENAA000746"}
    # a direct shipment is known only by its master: kept
    assert sc.numbers("PRE ALERT AWB 176-68972735") == {"17668972735"}
    # an 11-digit number without the airline check digit is not a master
    assert sc.numbers("PRE ALERT 21710886574 / SEC138542369") == {"21710886574", "SEC138542369"}


def test_a_second_house_under_the_same_master_goes_through(db_session, setup):
    t, _, src = setup
    db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id="<house1@x>", sender="x@flex.com",
                                 subject="PRE-ALERT // SIN TO MAA // 217-10886573 // SEC138542364 NOKIA",
                                 decision="forwarded", created_at=datetime.now(timezone.utc)))
    db_session.commit()
    # the first house's job also read the master as an "HBL No" (a freight certificate page)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference="MAA/AI/39139", status="completed")
    db_session.add(j)
    db_session.commit()
    for v in ("SEC138542364", "217-10886573"):
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="HBL No", extracted_value=v))
    db_session.commit()
    _on(db_session, src)
    dest = FakeIMAP({})
    house2 = ("x@flex.com", "PRE-ALERT // SIN TO MAA // 217-10886573 // SEC138542369 NOKIA")
    again = ("y@flex.com", "PRE-ALERT // SIN TO MAA // 217-10886573 // SEC138542364 NOKIA")
    _check(db_session, src, connect=lambda s: FakeIMAP({1: house2, 2: again}), connect_dest=lambda b: dest)
    rows = {r.uid: r for r in db_session.query(MailIntakeLog).filter(MailIntakeLog.uid.isnot(None))}
    assert rows[1].decision == "forwarded" and len(dest.appended) == 1
    # the first house itself is still held
    assert rows[2].decision == "repeat" and "SEC138542364" in rows[2].reason


KN = "harini.m@kuehne-nagel.com"


def test_an_agents_own_reference_on_every_subject_is_not_the_shipment(db_session, setup):
    """29 Dec 2026: every Kuehne + Nagel export subject ends "(PM11-217754)"; read as a number it held each new K+N
    pre-alert as the same shipment as the first one (J.R. Industries 28 Dec, Newall 29 Dec - no job)."""
    from app.models.mail_intake import MailIntakeRule

    t, _, src = setup
    rule = db_session.query(MailIntakeRule).one()
    rule.must_contain, rule.any_of = [], []          # as the arun@ rule: every K+N mail but replies
    for i, subject in enumerate((
            "#TN#1079459271: CRD 15-Dec/SB# BKG2031973 / Load ID 140167472/OCEAN /LCL/NEWALL ENGINEERING WORKS/SGSIN (PM11-217754)",
            "#TN#1079539576: CRD 15-Dec/SB# BKG2110782 / Load ID 140167291/OCEAN /LCL/UNIFLEX PRECISION PRODUCTS PVT LTD/SGSIN (PM11-217754)",
            "#TN#1079558211: CRD 17-Dec/SB# BKG2122121 / Load ID 140167480/OCEAN /LCL/HEF Durferrit Mechanical Elements Pvt. Ltd/SGSIN (PM11-217754)/ INV754")):
        db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id=f"<kn{i}@x>", sender=KN, subject=subject,
                                     decision="forwarded", created_at=datetime.now(timezone.utc)))
    db_session.commit()
    _on(db_session, src)
    dest = FakeIMAP({})
    new1 = (KN, "#TN#1079709801: CRD 19-Dec/SB# BKG2120224 / Load ID 140169147/OCEAN /LCL/J.R.INDUSTRIES/SGSIN (PM11-217754)")
    again = ("sham.kumar@kuehne-nagel.com",
             "1079558211 // : CRD 17-Dec/SB# BKG2122121 / Load ID 140167480/OCEAN /LCL/HEF Durferrit Mechanical Elements Pvt. Ltd/SGSIN (PM11-217754)/ INV754")
    new2 = (KN, "#TN#1079727546: CRD 21-Dec/SB# BKG2141982 / Load ID 140194605/OCEAN /LCL/NEWALL ENGINEERING WORKS/SGSIN (PM11-217754)")
    _check(db_session, src, connect=lambda s: FakeIMAP({1: new1, 2: again, 3: new2}), connect_dest=lambda b: dest)
    rows = {r.uid: r for r in db_session.query(MailIntakeLog).filter(MailIntakeLog.uid.isnot(None))}
    assert rows[1].decision == "forwarded" and rows[3].decision == "forwarded" and len(dest.appended) == 2
    # the real repeat (the same TN / SB / Load ID as 19 Dec) is still held - by its own number, not the reference
    assert rows[2].decision == "repeat" and "PM11217754" not in rows[2].reason


def test_one_earlier_mail_is_not_enough_to_call_a_number_shared():
    """Shared only when two forwarded mails carry it with nothing else in common; a reminder that repeats the
    house bill and adds an invoice number is still the same shipment."""
    k = sc.Known.__new__(sc.Known)
    k._with, k.shared, k.sent, k.jobs = {}, set(), {}, {}
    k.add("PRE ALERT HAWB HEL0172433 NOKIA", "a@x")
    k.add("PRE ALERT HAWB HEL0172433 INVOICE 98765432", "a@x")
    assert "HEL0172433" not in k.shared and k.find({"HEL0172433"})
    k.add("PRE ALERT PM11-217754 HAWB ABC1234567", "a@x")
    k.add("PRE ALERT PM11-217754 HAWB XYZ7654321", "a@x")
    assert k.shared == {"PM11217754"} and k.find({"PM11217754", "NEW1234567"}) is None
