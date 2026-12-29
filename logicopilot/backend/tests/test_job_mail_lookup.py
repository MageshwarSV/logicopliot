"""MBL / containers of a DSR's jobs from the customer's mailboxes: text, then OCR, the AI last and billed."""
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

import pytest

from app.core import billing, dsr
from app.core import container_places as cp
from app.core import job_mail_lookup as ml
from app.models.billable_page_event import BillablePageEvent
from app.models.container_place import JobMailFind
from app.models.erp_job_register import ErpJobRegister
from tests.test_container_places import A, B, REACHED, _rows, _setup, igm, ist

NO = "MAA/SI/00001/26-27"
JOB = {"job_no": NO, "tenant_id": "t", "keys": [("SUBJECT", "SI/00001/26-27"), ("TEXT", "HBL1234567"), ("TEXT", "INV-2026001")]}
MBL = "025G889420"


def mail(text, i="1", scans=()):
    return {"id": i, "subject": text[:40], "text": text, "scans": list(scans)}


def never(*_a):
    raise AssertionError("not to be called")


def test_text_first_and_which_number_is_which():
    got = ml.decide(JOB, [mail(f"Our ref HBL1234567 // MBL NO : {MBL} // CNTR {A[:4]} {A[4:]}")], ai_left=4, ask=never, read=never)
    assert (got["mbl"], got["sure"], got["containers"], got["how"], got["ai_pages"]) == (MBL, True, [A], "text", 0)
    got = ml.decide(JOB, [mail(f"INV-2026001 HBL NO: HBL1234567 BL NO : {MBL}")], read=never)
    assert (got["mbl"], got["sure"]) == (MBL, False)                             # "BL NO": ICEGATE has to confirm it
    got = ml.decide(JOB, [mail("CAN COPY // M:BLHPH261200043 // H: VHPGCNN2612004 // SI/00001/26-27")])
    assert got["mbl"] == "BLHPH261200043" and got["sure"]
    assert ml.numbers_in("MBL NO: HBL1234567 M/BL: ABCDEFGHIJ HPCU5268142", {"HBL1234567"}) == {"mbl": set(), "bl": set(), "containers": set()}


def test_mails_that_are_not_this_jobs():
    assert not ml.decide(JOB, [mail(f"MAA/SI/00002/26-27 HBL1234567 MBL NO {MBL}")])["how"]      # names another job
    assert not ml.decide(JOB, [mail(f"MBL NO {MBL}")])["how"]                                    # none of its numbers
    four = " ".join([A, B, "TIIU2885560", "TRHU8776448"])
    assert not ml.decide(JOB, [mail(f"HBL1234567 {four}")])["how"]                               # a list of shipments
    two = [mail(f"HBL1234567 MBL NO {MBL}", "1"), mail("HBL1234567 MBL NO SITGSHCEF00508", "2")]
    assert not ml.decide(JOB, two)["how"]                                                        # they disagree


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(ml, "page_images", lambda data: [data])
    return lambda png: png.decode()


def test_scans_then_the_ai_last(pages):
    asked = []
    ask = lambda t, p: asked.append(p) or {"mbl": MBL, "containers": ["HPCU 526814-1", "HPCU5268142"]}
    good = mail("HBL1234567", scans=[("bl.pdf", f"BILL OF LADING CONTAINER {A}".encode())])
    got = ml.decide(JOB, [good], ai_left=4, ask=never, read=pages)
    assert got["how"] == "ocr" and got["containers"] == [A] and len(got["seen"]) == 1
    bad = mail("HBL1234567", scans=[("inv.pdf", b"COMMERCIAL INVOICE"), ("bl.pdf", b"BILL OF LADING  unreadable"),
                                    ("x.pdf", b"ARRIVAL NOTICE ??"), ("y.pdf", b"CONTAINER ??")])
    assert not ml.decide(JOB, [bad], ai_left=0, ask=never, read=pages)["how"]                    # without AI
    got = ml.decide(JOB, [bad], ai_left=4, ask=ask, read=pages)
    assert (got["how"], got["mbl"], got["sure"], got["containers"], got["ai_pages"]) == ("ai", MBL, False, [A], 2)
    assert asked == [[b"BILL OF LADING  unreadable", b"ARRIVAL NOTICE ??"]]                      # never the invoice
    assert not ml.decide(JOB, [bad], ai_left=4, seen=got["seen"], ask=never, read=never)["how"]  # the same papers: not again
    got = ml.decide(JOB, [bad], ai_left=4, ask=lambda *_a: None, read=pages)
    assert got["cut"] and got["ai_pages"] == 0 and got["seen"] == []                             # not asked: nothing billed
    other = mail("no number", scans=[("bl.pdf", f"MAA/SI/00009/26-27 HBL1234567 {A}".encode())])
    assert not ml.decide(JOB, [other], ai_left=4, ask=never, read=pages)["how"]


def test_a_mail_is_read_without_marking_it():
    m = EmailMessage()
    m["Subject"], m["Message-ID"] = "CAN // SI/00001/26-27", "<a@b>"
    m.set_content(f"MBL NO: {MBL}")
    m.add_attachment(b"not a pdf", maintype="application", subtype="pdf", filename="BL.pdf")
    got = ml.read_mail(m.as_bytes())
    assert got["id"] == "<a@b>" and MBL in got["text"] and got["scans"] == [("bl.pdf", b"not a pdf")]
    assert ml.imap_day(date(2026, 12, 5)) == "05-Dec-2026"


def _find(db, monkeypatch, mode="ai", fmt="foxconn_technology"):
    t, p = _setup(db, monkeypatch, {NO: []}, fmt=fmt)
    r = db.query(ErpJobRegister).one()
    r.hbl_no, r.invoice_no, r.dest_port = "HBL1234567", "INV-2026001, X", "(INMAA) Chennai"
    p.mail_search = mode
    db.commit()
    monkeypatch.setattr(dsr, "_now", lambda: ist(12, 29, 20))
    return t, p


def test_a_mails_mbl_goes_to_icegate_and_its_container_to_ldb(db_session, monkeypatch):
    t, p = _find(db_session, monkeypatch, "off")
    assert ml.due(db_session) == []                                              # off until switched on
    p.mail_search = "free"
    db_session.commit()
    j = ml.due(db_session)[0]
    assert j["keys"] == [("SUBJECT", "SI/00001/26-27"), ("TEXT", "HBL1234567"), ("TEXT", "INV-2026001")] and j["ai_left"] == 0
    assert j["since"] == date(2026, 11, 15)
    search = lambda _b, jobs: ({jobs[0]["job_no"]: [mail(f"HBL1234567 BL NO {MBL} {B}")]}, "")
    assert ml.tick(db_session, boxes=[("h", "e", "p", "INBOX")], search=search, ask=never)["text"] == 1
    assert ml.due(db_session, ist(12, 31)) == []
    r = _rows(db_session, p)[NO]
    assert r["mbl"] == "" and r["container_no"] == ""                            # leads only: nothing confirmed yet
    assert cp.igm_due(db_session) == [(t.id, MBL, "HBL1234567", "INMAA")] and cp.due(db_session) == [(t.id, B)]
    cp.keep_igm(db_session, t.id, MBL, "HBL1234567", igm(containers=(A,)))
    assert cp.due(db_session) == [(t.id, A)]                                     # ICEGATE's container wins
    cp.keep(db_session, t.id, A, REACHED)
    r = _rows(db_session, p)[NO]
    assert (r["mbl"], r["igm_no"], r["container_no"], r["cfs"]) == (MBL, "1222430", A, "CONTINENTAL")
    assert db_session.query(BillablePageEvent).count() == 0


def test_a_container_shows_once_ldb_has_its_trip(db_session, monkeypatch):
    t, p = _find(db_session, monkeypatch, "free", fmt="nokia")                   # no CFS column: still checked
    j = ml.due(db_session)[0]
    ml.keep(db_session, j, {**ml.decide(j, []), "containers": [A], "how": "ocr"})
    assert cp.due(db_session) == [(t.id, A)] and _rows(db_session, p)[NO]["container_no"] == ""
    cp.keep(db_session, t.id, A, REACHED)
    assert _rows(db_session, p)[NO]["container_no"] == A


def test_ai_pages_are_billed_on_the_job(db_session, monkeypatch, pages):
    t, _p = _find(db_session, monkeypatch)
    monkeypatch.setattr(ml, "ocr", pages)
    monkeypatch.setattr(ml.decide, "__kwdefaults__", {**ml.decide.__kwdefaults__, "read": pages})
    scan = mail("HBL1234567", scans=[("bl.pdf", b"BILL OF LADING")])
    down = lambda _b, _jobs: ({NO: [scan]}, "login failed")
    ask = lambda *_a: {"mbl": "", "containers": [A]}
    box = [("h", "e", "p", "INBOX")]
    assert ml.tick(db_session, boxes=box, search=down, ask=never)["boxes_failed"] == 1       # its mail may have it free
    assert ml.due(db_session) == []
    monkeypatch.setattr(dsr, "_now", lambda: ist(12, 29, 22))
    got = ml.tick(db_session, boxes=box, search=lambda _b, _jobs: ({NO: [scan]}, ""), ask=ask)
    assert got["ai"] == 1 and got["ai_pages"] == 1
    e = db_session.query(BillablePageEvent).one()
    assert (e.job_id, e.job_reference, e.shipment_type, e.page_count, e.is_rerun) == ("erp:" + NO, NO, "Sea Import", 1, True)
    e.created_at = datetime(2026, 12, 29, tzinfo=timezone.utc)
    db_session.commit()
    u = billing.compute_usage(db_session, t.id, date(2026, 12, 1))
    assert (u.total_pages, u.pages_rerun, u.deleted_jobs_billed, u.deleted_pages) == (1, 1, 0, 0)
    row = billing._resolve_job_billing_rows(db_session, billing._job_billing_query(db_session, t.id, date(2026, 12, 1)).all())[0]
    assert row.status == "erp_job_only" and row.job_reference == NO
    assert db_session.query(JobMailFind).one().ai_pages == 1


def test_when_a_job_is_looked_for_again(db_session, monkeypatch):
    _t, p = _find(db_session, monkeypatch, "free")
    j = ml.due(db_session)[0]
    ml.keep(db_session, j, {**ml.decide(j, []), "seen": ["x"]})
    now = ist(12, 29, 20)
    assert ml.due(db_session, now + timedelta(hours=11)) == []
    assert ml.due(db_session, now + timedelta(hours=13))[0]["seen"] == ["x"]
    p.mail_search = "ai"                                                          # the AI may now see the same scans
    db_session.commit()
    assert ml.due(db_session, now + timedelta(hours=1))[0]["seen"] == []
