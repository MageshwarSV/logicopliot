"""BoE first copy -> Bond Documents (app/core/boe_first_copy.py): only ICEGATE's first-copy mails are opened (a
pre-alert in the same mailbox never is), only while the mailbox reads first copies; a warehouse BE fills the
job's pack - WH B/E no + date, gross weight, box 6 = TOT.ASS VAL, box 7 = TOT. AMOUNT - when the BE's importer
is the job's customer; watch fills nothing; a value a person typed is kept; unsure = held, never guessed.
The PDF reading (AI) is stood in for."""
from datetime import date
from email.message import EmailMessage

import pytest

from app.core import boe_first_copy as bfc
from app.core import ooc_copies as oc
from app.core.mail_crypto import encrypt_secret
from app.models.bond_profile import BondProfile
from app.models.boe_first_copy import BoeFirstCopy
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.ooc_copies import OocCopy, OocMailbox
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_ooc_automation import FakeImap

FLEX = "FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATE LIMITED"
SUBJECT = "Electronic first copy of BoE for Bill of Entry No5473495Dt03122026"


def _read(**kw) -> dict:
    r = {k: "" for k in bfc.FIELDS}
    r.update(be_no="5473495", be_date="03/12/2026", be_type="W", port_code="INMAA4", importer_name=FLEX,
             importer_address="PLOT NO 3 SIPCOT ORAGADAM 602105", iec="0402001234", gross_weight="357.000",
             total_assessable_value="1234567.89", total_amount="345678.00", house_bill="1078860315")
    r.update(kw)
    return r


def _mail(subject=SUBJECT, msgid="<f1@icegate>", pdf=True) -> bytes:
    m = EmailMessage()
    m["From"] = "noreply@icegate.gov.in"
    m["To"] = "imp1@4s.com"
    m["Subject"] = subject
    m["Message-ID"] = msgid
    m["Date"] = "Tue, 29 Dec 2026 11:04:05 +0530"
    m.set_content("Please find attached.")
    if pdf:
        m.add_attachment(b"%PDF-1.4 fake", maintype="application", subtype="pdf",
                         filename="5473495031220262INMAA4BE.pdf")
    return m.as_bytes()


@pytest.fixture()
def world(db_session, monkeypatch):
    t = make_tenant(db_session, name="4S")
    t.bond_documents_enabled = True
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved")
    db_session.add(g)
    db_session.flush()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-AAA111", status="completed")
    db_session.add(job)
    db_session.flush()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="ERP Consignee Name", extracted_value=FLEX))
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="HBL No", extracted_value="1078860315"))
    db_session.add(BondProfile(tenant_id=t.id, consignee_key=FLEX, warehouse_code="CDL1R036", branch_label="Kancheepuram",
                               importer_name="FLEXTRONICS TECHNOLOGIES INDIA PVT LTD", iec_no="0402001234",
                               warehouse_address="PLOT NO.3 PHASE II SIPCOT ORAGADAM 602105"))
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/AI/39999/26-27", trans_mode="Air", party_name="FLEX",
                                  be_sb_no="5473495", be_sb_date=date(2026, 12, 3), cargora_job_id=job.id))
    mb = OocMailbox(tenant_id=t.id, email="imp1@4s.com", provider="zoho", host="imap.zoho.in",
                    app_password_encrypted=encrypt_secret("pw"), mode="watch", last_uid=10, first_copy_mode="on")
    db_session.add(mb)
    db_session.commit()
    read = {"value": _read()}
    monkeypatch.setattr(bfc, "read_pdf", lambda pdf, tenant_id=None: dict(read["value"]))
    return t, mb, job, read


def _state(db, job) -> dict:
    db.refresh(job)
    return dict((job.bond_state or {}).get("state") or {})


def test_the_subject_is_a_first_copy_with_its_be_number_and_date():
    from app.core import icegate_copies as ic

    assert ic.kind_of(SUBJECT) == "first_boe"
    assert ic.number_and_date(SUBJECT) == ("5473495", "03-12-2026")


def test_what_is_read_is_made_safe_for_a_customs_form():
    got = bfc.clean({"be_no": "BE 5473495", "be_date": "03-12-2026", "be_type": "Warehouse",
                     "gross_weight": "1,357.000 KGS", "total_assessable_value": "12,34,567.89",
                     "total_amount": "about 3 lakh", "port_code": "inmaa4"})
    assert got["be_no"] == "5473495" and got["be_date"] == "03/12/2026" and got["be_type"] == "W"
    assert got["gross_weight"] == "1357.000" and got["total_assessable_value"] == "1234567.89"
    assert got["total_amount"] == ""                       # not a number -> never printed
    assert got["port_code"] == "INMAA4" and set(got) == set(bfc.FIELDS)


def test_only_first_copies_are_opened_and_the_pack_is_filled(db_session, world):
    t, mb, job, _ = world
    prealert = _mail(subject="PRE ALERT // HAWB 1078860315", msgid="<p1@agent>")
    ooc = _mail(subject="Electronic Final OOC copy of BoE for Bill of Entry No5473495Dt03122026", msgid="<o1@icegate>")
    imap = FakeImap({11: prealert, 12: _mail(), 13: ooc})
    opened = []
    real = imap.uid

    def uid(cmd, *args):
        if cmd != "SEARCH" and "HEADER.FIELDS" not in args[1]:
            opened.append(args[0])
        return real(cmd, *args)

    imap.uid = uid
    counts = oc.check(db_session, mb, connect=lambda *a: imap)
    assert "11" not in opened                              # the pre-alert is never opened
    assert counts.get("first_copy_filled") == 1
    st = _state(db_session, job)
    assert st["be_no"] == "5473495" and st["be_date"] == "03/12/2026" and st["gross_weight"] == "357.000"
    assert st["assessable_value"] == "1234567.89"         # box 6 Value of goods U/r = TOT.ASS VAL
    assert st["duty_amount"] == "345678.00"               # box 7 Duty amount involved = TOT. AMOUNT
    assert st["warehouse_code"] == "CDL1R036"
    row = db_session.query(BoeFirstCopy).one()
    assert row.status == "filled" and row.job_reference == "JOB-AAA111" and row.matched_by == "register"
    assert db_session.query(OocCopy).count() == 1         # the OOC copy is still OOC's, as before
    assert oc.check(db_session, mb, connect=lambda *a: FakeImap({11: prealert, 12: _mail()})) == {}   # never twice


def test_off_opens_nothing_and_watch_fills_nothing(db_session, world):
    t, mb, job, _ = world
    mb.first_copy_mode = "off"
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({12: _mail()}))
    assert db_session.query(BoeFirstCopy).count() == 0
    mb.first_copy_mode, mb.last_uid = "watch", 10
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({12: _mail()}))
    row = db_session.query(BoeFirstCopy).one()
    assert row.status == "would_fill" and row.filled["assessable_value"] == "1234567.89"
    assert _state(db_session, job) == {}


def test_a_value_a_person_typed_is_kept_and_its_own_values_are_updated(db_session, world):
    t, mb, job, read = world
    job.bond_state = {"state": {"be_no": "952"}, "saved_by": "Pradeep"}
    db_session.commit()
    d = bfc.decide(db_session, t.id, _read(), mode="on")
    db_session.commit()
    assert d["status"] == "filled" and d["kept"] == {"be_no": "952"}
    st = _state(db_session, job)
    assert st["be_no"] == "952" and st["duty_amount"] == "345678.00"
    assert job.bond_state["saved_by"] == "Pradeep"
    d = bfc.decide(db_session, t.id, _read(total_amount="345679.00"), mode="on")      # an amended copy
    db_session.commit()
    assert d["filled"] == {"duty_amount": "345679.00"} and _state(db_session, job)["duty_amount"] == "345679.00"


@pytest.mark.parametrize("change, status", [
    ({"be_type": "H"}, "not_warehouse"),
    ({"importer_name": "FOXCONN TECHNOLOGY (INDIA) PRIVATE LIMITED", "iec": ""}, "importer_differs"),
    ({"iec": "9999999999"}, "importer_differs"),
    ({"total_assessable_value": "", "total_amount": "", "gross_weight": "", "importer_name": ""}, "unreadable"),
])
def test_anything_unsure_fills_nothing(db_session, world, change, status):
    t, mb, job, _ = world
    d = bfc.decide(db_session, t.id, _read(**change), mode="on")
    db_session.commit()
    assert d["status"] == status and _state(db_session, job) == {}


def test_no_job_yet_is_matched_again_later_from_the_house_bill(db_session, world):
    t, mb, job, read = world
    db_session.query(ErpJobRegister).delete()
    db_session.query(JobFieldValue).filter(JobFieldValue.label_name == "HBL No").delete()
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({12: _mail()}))
    row = db_session.query(BoeFirstCopy).one()
    assert row.status == "no_job" and row.read["house_bill"] == "1078860315"
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="HBL No", extracted_value="1078860315"))
    row.last_checked_at = None
    db_session.commit()
    assert bfc.rematch(db_session, mb) == {"filled": 1}
    assert _state(db_session, job)["duty_amount"] == "345678.00"


def test_two_warehouses_the_be_warehouse_code_picks_one_else_the_operator(db_session, world):
    t, mb, job, _ = world
    second = BondProfile(tenant_id=t.id, consignee_key=FLEX, warehouse_code="CDL1R099", branch_label="Other",
                         importer_name=FLEX, warehouse_address="SOMEWHERE 600001")
    db_session.add(second)
    db_session.commit()
    profiles = db_session.query(BondProfile).all()
    assert bfc.pick_warehouse(profiles, _read(warehouse_code="CDL1R099")).warehouse_code == "CDL1R099"
    assert bfc.pick_warehouse(profiles, _read()).warehouse_code == "CDL1R036"          # PIN 602105
    assert bfc.pick_warehouse(profiles, _read(importer_address="CHENNAI")) is None


def test_the_operators_save_keeps_the_gross_weight_and_what_the_first_copy_filled(client, db_session, world):
    t, mb, job, _ = world
    bfc.decide(db_session, t.id, _read(), mode="on")
    db_session.commit()
    make_user(db_session, email="sa@x.com", role=SUPER_ADMIN)
    login(client, "sa@x.com")
    pack = client.get(f"/api/v1/jobs/{job.id}/bond-pack").json()
    assert pack["typed"]["gross_weight"] == "357.000"
    typed = {**pack["typed"], "description_of_goods": "CONNECTOR"}
    assert client.put(f"/api/v1/jobs/{job.id}/bond-pack", json={"state": typed}).status_code == 200
    db_session.expire_all()
    job = db_session.get(Job, job.id)
    assert job.bond_state["state"]["gross_weight"] == "357.000"
    assert job.bond_state["first_copy"]["filled"]["duty_amount"] == "345678.00"


def test_super_admin_switches_a_mailbox_and_lists_the_copies(client, db_session, world):
    t, mb, job, _ = world
    make_user(db_session, email="sa@x.com", role=SUPER_ADMIN)
    login(client, "sa@x.com")
    r = client.put(f"/api/v1/ooc-copies/first-copies/mailboxes/{mb.id}", json={"mode": "watch"})
    assert r.status_code == 200 and r.json()["first_copy_mode"] == "watch" and r.json()["mode"] == "watch"
    assert client.put(f"/api/v1/ooc-copies/first-copies/mailboxes/{mb.id}", json={"mode": "send"}).status_code == 400
    db_session.expire_all()
    oc.check(db_session, db_session.get(OocMailbox, mb.id), connect=lambda *a: FakeImap({12: _mail()}))
    rows = client.get("/api/v1/ooc-copies/first-copies").json()
    assert len(rows) == 1 and rows[0]["status"] == "would_fill"
    got = client.post("/api/v1/ooc-copies/first-copies/try", data={"tenant_id": t.id, "subject": SUBJECT},
                      files={"file": ("be.pdf", b"%PDF-1.4 fake", "application/pdf")}).json()
    assert got["status"] == "would_fill" and got["job_reference"] == "JOB-AAA111"
