"""BoE first copy -> Bond Documents (app/core/boe_first_copy.py): only ICEGATE's first-copy mails are opened (a
pre-alert in the same mailbox never is), only while the mailbox reads first copies; a warehouse BE fills the
job's pack - WH B/E no + date, gross weight, box 6 = assessable value, box 7 = total duty - of the bonded warehouse
that the BE's ERP job's importer and ERP importer branch are (ERP job register); only those warehouses; watch fills
nothing; a value a person typed is kept; unsure = held, never guessed. Every value is the ERP's; no AI is asked."""
from datetime import date
from email.message import EmailMessage

import pytest

from app.core import boe_first_copy as bfc
from app.core import ooc_copies as oc
from app.core.mail_crypto import encrypt_secret
from app.models.bond_profile import BondProfile
from app.models.boe_first_copy import BoeFirstCopy
from app.models.dsr import ErpJobDetail
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.ooc_copies import OocCopy, OocMailbox
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_ooc_automation import FakeImap

FLEX = "FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATE LIMITED"
SUBJECT = "Electronic first copy of BoE for Bill of Entry No5473495Dt03122026"


MAIL = {"be_no": "5473495", "be_date": "03/12/2026", "port_code": "INMAA4"}
ERP = {"be_no": "5473495", "be_type": "In-Bond", "importer": FLEX, "iec": "0402001234", "gross_wt": "357.000 KGS",
       "assessable_value": "1234567.89", "duty_total": "345678.00", "hbl_no": "1078860315"}
ERP_JOB = "MAA/AI/39999/26-27"


def _erp(db, t, **kw):
    """The ERP job's own screen, as the robot read it."""
    db.query(ErpJobDetail).delete()
    db.add(ErpJobDetail(tenant_id=t.id, erp_job_no=ERP_JOB, data={**ERP, **kw}))
    db.commit()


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
                               erp_branch="33", importer_name="FLEXTRONICS TECHNOLOGIES INDIA PVT LTD", iec_no="0402001234",
                               warehouse_address="PLOT NO.3 PHASE II SIPCOT ORAGADAM 602105"))
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/AI/39999/26-27", trans_mode="Air",
                                  party_name="FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED", party_branch="33",
                                  doc_type="In-Bond", be_sb_no="5473495", be_sb_date=date(2026, 12, 3),
                                  cargora_job_id=job.id))
    mb = OocMailbox(tenant_id=t.id, email="imp1@4s.com", provider="zoho", host="imap.zoho.in",
                    app_password_encrypted=encrypt_secret("pw"), mode="watch", last_uid=10, first_copy_mode="on")
    db_session.add(mb)
    db_session.commit()
    _erp(db_session, t)

    def never(*_a, **_k):
        raise AssertionError("no AI for a first copy")
    monkeypatch.setattr("app.core.llm.create_chat_completion_with_retry", never)
    return t, mb, job, None


def _state(db, job) -> dict:
    db.refresh(job)
    return dict((job.bond_state or {}).get("state") or {})


def test_the_subject_is_a_first_copy_with_its_be_number_and_date():
    from app.core import icegate_copies as ic

    assert ic.kind_of(SUBJECT) == "first_boe"
    assert ic.number_and_date(SUBJECT) == ("5473495", "03-12-2026")


def test_amounts_and_weights_are_plain_numbers_or_nothing():
    assert bfc.number("1,357.000 KGS") == "1357.000" and bfc.number("12,34,567.89 INR") == "1234567.89"
    assert bfc.number("about 3 lakh") == "" and bfc.be_date("03-12-2026") == "03/12/2026"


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
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="on")
    db_session.commit()
    assert d["status"] == "filled" and d["kept"] == {"be_no": "952"}
    st = _state(db_session, job)
    assert st["be_no"] == "952" and st["duty_amount"] == "345678.00"
    assert job.bond_state["saved_by"] == "Pradeep"
    _erp(db_session, t, duty_total="345679.00")
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="on")      # an amended copy
    db_session.commit()
    assert d["filled"] == {"duty_amount": "345679.00"} and _state(db_session, job)["duty_amount"] == "345679.00"


@pytest.mark.parametrize("change, status", [
    ({"be_type": "Home"}, "not_warehouse"),
    ({"iec": "9999999999"}, "importer_differs"),
    ({"be_no": "1111111"}, "be_differs"),
    ({"assessable_value": ""}, "no_values"),
    ({"duty_total": ""}, "no_values"),
    ({"gross_wt": "0.000 KGS"}, "no_values"),
    ({"challan_amount": "345600"}, "duty_differs"),              # ICEGATE's challan is another amount: held
])
def test_anything_unsure_fills_nothing(db_session, world, change, status):
    t, mb, job, _ = world
    _erp(db_session, t, **change)
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="on")
    db_session.commit()
    assert d["status"] == status and _state(db_session, job) == {}


@pytest.mark.parametrize("duty, challan, status", [
    ("3901033.00", "3901034", "would_fill"),       # MAA/SI/04203: ICEGATE rounds BCD, SWS and IGST one by one
    ("491839.00", "491840", "would_fill"),         # MAA/SI/04204
    ("1319041.00", "1319042", "would_fill"),       # MAA/SI/04176
    ("1341199.00", "1341199", "would_fill"),
    ("1319041.00", "1319043", "duty_differs"),     # anything larger
    ("1319041.00", "1319042.50", "duty_differs"),
    ("1319041.00", "1319040", "duty_differs"),     # less than the duty: not the rounding
    ("16941896.00", "16997595", "duty_differs"),   # interest or a fine on top
])
def test_the_challan_may_be_one_rupee_more_and_nothing_else(db_session, world, duty, challan, status):
    t, mb, job, _ = world
    _erp(db_session, t, duty_total=duty, challan_amount=challan)
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert d["status"] == status
    if status == "would_fill":
        assert d["filled"]["duty_amount"] == duty          # the ERP's duty, as the customs copy prints it


def test_the_job_screen_has_the_be_number_when_the_job_list_misses_it(db_session, world):
    t, mb, job, _ = world
    db_session.query(ErpJobRegister).update({"be_sb_no": "", "be_sb_date": None})
    db_session.commit()
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert (d["status"], d["erp_job_no"]) == ("would_fill", ERP_JOB)
    assert bfc.decide(db_session, t.id, {**MAIL, "be_no": "547349"}, mode="watch")["status"] == "no_job"   # never a part


def test_a_job_with_several_shipments_is_held(db_session, world):
    t, mb, job, _ = world
    db_session.query(ErpJobRegister).update({"cargora_job_id": None})
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="HBL No", extracted_value="025G910397"))
    db_session.commit()
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="on")
    db_session.commit()
    assert d["status"] == "two_jobs" and "025G910397" in d["reason"] and _state(db_session, job) == {}


def test_another_be_never_replaces_what_the_first_one_filled(db_session, world):
    t, mb, job, _ = world
    assert bfc.decide(db_session, t.id, dict(MAIL), mode="on")["status"] == "filled"
    db_session.query(ErpJobRegister).update({"be_sb_no": "6039441"})
    db_session.commit()
    _erp(db_session, t, be_no="6039441", duty_total="206489.00")
    d = bfc.decide(db_session, t.id, {**MAIL, "be_no": "6039441"}, mode="on")
    db_session.commit()
    st = _state(db_session, job)
    assert d["status"] == "two_jobs" and st["be_no"] == "5473495" and st["duty_amount"] == "345678.00"


def test_what_is_not_in_the_erp_yet_is_matched_again_later(db_session, world):
    t, mb, job, _ = world
    db_session.query(ErpJobDetail).delete()                      # neither the job list nor the job's screen has it
    db_session.query(ErpJobRegister).update({"be_sb_no": ""})
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({12: _mail()}))
    row = db_session.query(BoeFirstCopy).one()
    assert row.status == "no_job"
    db_session.query(ErpJobRegister).update({"be_sb_no": "5473495"})
    row.last_checked_at = None
    db_session.commit()
    assert bfc.rematch(db_session, mb) == {"no_values": 1} and _state(db_session, job) == {}   # the job is not read yet
    _erp(db_session, t, challan_amount="345678")                                                # agrees with the duty
    row.last_checked_at = None
    db_session.commit()
    assert bfc.rematch(db_session, mb) == {"filled": 1}
    assert _state(db_session, job)["duty_amount"] == "345678.00"


def test_the_house_bill_and_the_branch_come_from_the_job_screen_when_the_register_has_none(db_session, world):
    t, mb, job, _ = world
    db_session.query(ErpJobRegister).update({"party_branch": "", "hbl_no": "", "mbl_no": "", "cargora_job_id": None})
    db_session.commit()
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert d["status"] == "no_branch"                                   # nobody knows the branch
    _erp(db_session, t, importer_branch="33 (33)")
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert (d["status"], d["warehouse_code"], d["matched_by"]) == ("would_fill", "CDL1R036", "house_bill")
    assert "from the ERP job" in d["reason"]
    _erp(db_session, t, importer_branch="KANCHEEPURAM - BR-2 (2)")      # written another way, and no warehouse code
    assert bfc.decide(db_session, t.id, dict(MAIL), mode="watch")["status"] == "not_bond"
    _erp(db_session, t, importer_branch="KANCHEEPURAM - BR-2 (2)", warehouse_code="CDL1R036")
    assert bfc.decide(db_session, t.id, dict(MAIL), mode="watch")["status"] == "would_fill"


HONHAI = "FOXCONN HON HAI TECHNOLOGY INDIA MEGA DEVELOPMENT PRIVATE LIMITED"


def _foxconn(db, t, job, *, party_branch="WH-7", quotation="JUSDA INDIA SUPPLY CHAIN MANAGEMENT PRIVATE LIMITED",
             quotation_branch="Anna nagar"):
    """Foxconn Hon Hai's two warehouses (Sriperumbudur = ERP branch WH-7, Devanahalli = 9); the job billed to JUSDA."""
    for code, label, br in (("CDL1R019", "Sriperumbudur", "WH-7"), ("DEVANAHALLI", "Devanahalli (Bangalore)", "9")):
        db.add(BondProfile(tenant_id=t.id, consignee_key=HONHAI, warehouse_code=code, branch_label=label, erp_branch=br,
                           importer_name="FOXCONN HON HAI TECHNOLOGY INDIA MEGA DEVELOPMENT PVT LTD"))
    reg = db.query(ErpJobRegister).one()
    reg.party_name, reg.party_branch, reg.quotation, reg.quotation_branch = HONHAI, party_branch, quotation, quotation_branch
    db.query(JobFieldValue).filter(JobFieldValue.label_name == "ERP Consignee Name").update({"extracted_value": HONHAI})
    db.commit()
    return reg


def test_the_importers_erp_branch_picks_its_warehouse(db_session, world):
    t, mb, job, _ = world
    _foxconn(db_session, t, job, party_branch="9")
    _erp(db_session, t, importer=HONHAI, iec="")
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="on")
    db_session.commit()
    assert d["status"] == "filled" and d["warehouse_code"] == "DEVANAHALLI"     # branch 9 = Devanahalli
    assert _state(db_session, job)["warehouse_code"] == "DEVANAHALLI" and "ERP branch 9" in d["reason"]


@pytest.mark.parametrize("party_branch, quotation, quotation_branch, status, code", [
    ("WH-7", "JUSDA INDIA SUPPLY CHAIN MANAGEMENT PRIVATE LIMITED", "Anna nagar", "would_fill", "CDL1R019"),
    ("", HONHAI, "9", "no_branch", ""),                      # the quotation branch is who is billed: never used
    ("", "JUSDA INDIA SUPPLY CHAIN MANAGEMENT PRIVATE LIMITED", "Anna nagar", "no_branch", ""),
    ("WH - 2", "JUSDA INDIA SUPPLY CHAIN MANAGEMENT PRIVATE LIMITED", "Anna nagar", "not_bond", ""),  # not in the list
])
def test_only_the_listed_importer_branches_never_the_quotation_branch(db_session, world, party_branch, quotation,
                                                                quotation_branch, status, code):
    t, mb, job, _ = world
    _foxconn(db_session, t, job, party_branch=party_branch, quotation=quotation, quotation_branch=quotation_branch)
    _erp(db_session, t, importer=HONHAI, iec="", importer_address="CHENNAI")
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert (d["status"], d["warehouse_code"]) == (status, code)
    assert _state(db_session, job) == {}


def test_no_branch_yet_the_bes_own_warehouse_code_decides_and_must_agree(db_session, world):
    t, mb, job, _ = world
    _foxconn(db_session, t, job, party_branch="", quotation_branch="")
    _erp(db_session, t, importer=HONHAI, iec="", warehouse_code="CDL1R019")
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert d["status"] == "would_fill" and d["warehouse_code"] == "CDL1R019"
    reg = db_session.query(ErpJobRegister).one()
    reg.party_branch = "9"
    db_session.commit()
    _erp(db_session, t, importer=HONHAI, iec="", warehouse_code="CDL1R019")
    d = bfc.decide(db_session, t.id, dict(MAIL), mode="watch")
    assert d["status"] == "warehouse_differs"


def test_an_erp_job_that_is_not_a_cargora_job_waits_and_is_matched_again(db_session, world):
    t, mb, job, _ = world
    reg = db_session.query(ErpJobRegister).one()
    reg.cargora_job_id = None
    db_session.query(JobFieldValue).filter(JobFieldValue.label_name == "HBL No").delete()
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({12: _mail()}))
    row = db_session.query(BoeFirstCopy).one()
    assert row.status == "no_cargora_job" and row.erp_job_no == "MAA/AI/39999/26-27" and "Kancheepuram" in row.reason
    reg.cargora_job_id, row.last_checked_at = job.id, None
    db_session.commit()
    assert bfc.rematch(db_session, mb) == {"filled": 1}


def test_a_home_bill_in_the_register_is_not_for_the_pack(db_session, world):
    t, mb, job, _ = world
    db_session.query(ErpJobRegister).update({"doc_type": "Home"})
    db_session.commit()
    _erp(db_session, t, be_type="")
    assert bfc.decide(db_session, t.id, dict(MAIL), mode="on")["status"] == "not_warehouse"


def test_the_warehouse_screen_keeps_the_erp_branch_when_it_does_not_send_it(client, db_session, world):
    from app.models.user import TENANT_ADMIN

    t, mb, job, _ = world
    make_user(db_session, email="ta@x.com", role=TENANT_ADMIN, tenant=t)
    login(client, "ta@x.com")
    p = client.get("/api/v1/master-data/bonded-warehouses").json()
    p = (p["profiles"] if isinstance(p, dict) else p)[0]
    assert p["erp_branch"] == "33"
    body = {k: v for k, v in p.items() if k not in ("id", "erp_branch")}
    assert client.put(f"/api/v1/master-data/bonded-warehouses/{p['id']}", json=body).status_code == 200
    db_session.expire_all()
    assert db_session.query(BondProfile).one().erp_branch == "33"
    body["erp_branch"] = "33, 33 (33)"
    assert client.put(f"/api/v1/master-data/bonded-warehouses/{p['id']}", json=body).json()["erp_branch"] == "33, 33 (33)"


def test_the_operators_save_keeps_the_gross_weight_and_what_the_first_copy_filled(client, db_session, world):
    t, mb, job, _ = world
    bfc.decide(db_session, t.id, dict(MAIL), mode="on")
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
    assert r.json()["tenant_id"] == t.id                          # the screen checks a BE for this customer
    assert client.put(f"/api/v1/ooc-copies/first-copies/mailboxes/{mb.id}", json={"mode": "send"}).status_code == 400
    db_session.expire_all()
    oc.check(db_session, db_session.get(OocMailbox, mb.id), connect=lambda *a: FakeImap({12: _mail()}))
    rows = client.get("/api/v1/ooc-copies/first-copies").json()
    assert len(rows) == 1 and rows[0]["status"] == "would_fill"
    got = client.post("/api/v1/ooc-copies/first-copies/try", data={"tenant_id": t.id, "subject": SUBJECT},
                      files={"file": ("be.pdf", b"%PDF-1.4 fake", "application/pdf")}).json()
    assert got["status"] == "would_fill" and got["job_reference"] == "JOB-AAA111"
