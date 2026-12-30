"""A sea shipment mailed to the Air Import mailbox becomes a Sea Import job (RD-0031)."""
from email.message import EmailMessage
from unittest.mock import MagicMock, patch

import fitz
import pytest

from app.core import shipment_kind as sk
from app.core.email_puller import _pull_one_mailbox
from app.models.job import Job, JobDocument
from app.models.job_event import JobEvent
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

BL = ("BILL OF LADING\nPORT OF LOADING\nSHANGHAI\nPORT OF DISCHARGE\nCHENNAI, INDIA\nPLACE OF RECEIPT\n"
      "PLACE OF DELIVERY\nNOTIFY PARTY\nMEASUREMENT\n")
BL_OUT = BL.replace("SHANGHAI", "CHENNAI").replace("CHENNAI, INDIA", "HAMBURG")
AWB = ("AIR WAYBILL\nAirport of Departure\nHONG KONG\nAirport of Destination\nCHENNAI\nHandling Information\n"
       "Accounting Information\nNature and Quantity of Goods\nChargeable Weight\nNot negotiable\n")
DHL = ("HAWB No.:\n9AN5694\nShipper's Name and Address\nShipper's Account Number\nNot Negotiable\nHouse Air Waybill\n"
       "Consignee's Name and Address\nDeclared Value for Carriage\nDeclared Value for Customs\nNotify\nOrigin Station\nDestination Station\n"
       "Flight 1 / date / via\nFlight 2 / date / via\n{0}\n{1}\nSQ0510 / 31\nReference Number(s)\n"
       "Handling Information\nRate Class\nChargeable\nNature and Quantity of Goods\nTotal Other Charges Due Agent\n"
       "Signature of Issuing Carrier or its Agent\n")
AWB_OUT = AWB.replace("HONG KONG", "HYDERABAD").replace("CHENNAI", "CHICAGO")
INVOICE = "COMMERCIAL INVOICE\nby sea, bill of lading to follow\nTOTAL 100 USD\n"


def pdf(*pages: str) -> bytes:
    doc = fitz.open()
    for text in pages:
        doc.new_page().insert_text((40, 40), text)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture()
def groups(db_session):
    tenant = make_tenant(db_session)
    out = {}
    for name, mode in (("4S - Air Import", "Air Import"), ("4S - Sea Import", "Sea Import"),
                       ("4S - Air Export", "Air Export"), ("4S - Sea Export", "Sea Export"),
                       ("Sea/Air Export Pharma", "Sea Export")):
        g = TemplateGroup(tenant_id=tenant.id, name=name, mode=mode, status="ready", excel_mode="sheet")
        db_session.add(g)
        db_session.flush()
        db_session.add(TemplateDocument(tenant_id=tenant.id, group_id=g.id, name="Waybill", doc_type="BL",
                                        order_index=0))
        out[name] = g
    db_session.commit()
    return out


def goes_to(db, group, pages, subject="Pre-Alert"):
    found = sk.right_template(db, group, [("a.pdf", pdf(*pages))], subject)
    return found[0].name if found else None


@pytest.mark.parametrize("box,pages,subject,to", [
    ("4S - Air Import", [INVOICE, BL], "Pre-Alert | 6396094762", "4S - Sea Import"),      # JOB-A0858E
    ("4S - Air Import", [""], "SEA INV#90026121601/ BL#NSSLASHK26L01725", "4S - Sea Import"),   # JOB-7565A4
    ("4S - Sea Import", [AWB], "Pre-Alert", "4S - Air Import"),
    ("4S - Air Export", [""], "Aurobindo U3 _Ocean_ RE: Unit 3", "4S - Sea Export"),
    ("4S - Air Import", [BL_OUT], "documents", "4S - Sea Export"),                          # both words change
    # stays where it is
    ("4S - Air Import", [AWB], "Pre-Alert", None),
    ("4S - Air Import", [AWB], "FW: Import from Vietnam FCL - Custom Clearance", None),     # the form beats the subject
    ("4S - Air Import", [AWB, BL], "SEA", None),                                            # both forms: not sure
    ("4S - Air Import", [INVOICE], "Pre-Alert", None),                                      # words alone prove nothing
    ("4S - Air Import", [""], "PRE ALERT SHPR:LAIRD TECHNOLOGIES (SEA) PTE LTD", None),
    ("4S - Air Import", [""], "High Sea Sale No.2655948105", None),
    ("4S - Air Export", [""], "Nominated shipment by Air , LCL Invoices", None),
    ("4S - Sea Import", [BL], "Pre-Alert", None),
    ("4S - Sea Export", [BL_OUT], "documents", None),
    ("Sea/Air Export Pharma", [""], "Annora-Air-Shipment", None),                           # takes both
    ("Sea/Air Export Pharma", [AWB_OUT], "Annora-Air-Shipment", None),
    ("Sea/Air Export Pharma", [BL_OUT], "Annora-Sea-Shipment", None),
    ("Sea/Air Export Pharma", [DHL.format("HYDERABAD", "SINGAPORE")], "HAWB", None),
    # ... but not imports
    ("Sea/Air Export Pharma", [INVOICE, DHL.format("SINGAPORE", "BANGALORE")], "HAWB# 9AN5694", "4S - Air Import"),
    ("Sea/Air Export Pharma", [AWB], "Pre-Alert", "4S - Air Import"),
    ("Sea/Air Export Pharma", [BL], "Pre-Alert", "4S - Sea Import"),
    ("Sea/Air Export Pharma", [""], "Air import from Singapore to Bangalore", None),        # words alone prove nothing
    ("4S - Air Import", [DHL.format("SINGAPORE", "BANGALORE")], "HAWB# 9AN5694", None),
    ("4S - Air Import", [DHL.format("BANGALORE", "SINGAPORE")], "HAWB", "4S - Air Export"),
])
def test_where_a_mail_goes(db_session, groups, box, pages, subject, to):
    assert goes_to(db_session, groups[box], pages, subject) == to


def test_no_sister_template_or_another_excel_setting_changes_nothing(db_session, groups):
    groups["4S - Sea Import"].excel_mode = "legacy"
    db_session.commit()
    assert goes_to(db_session, groups["4S - Air Import"], [BL]) is None
    groups["4S - Sea Import"].excel_mode = "sheet"
    groups["4S - Sea Import"].name = "Something else"
    db_session.commit()
    assert goes_to(db_session, groups["4S - Air Import"], [BL]) is None


def test_an_import_on_the_template_for_both_waits_when_there_is_a_choice(db_session, groups):
    db_session.add(TemplateGroup(tenant_id=groups["4S - Air Import"].tenant_id, name="Air Import two", mode="Air Import",
                                 status="ready", excel_mode="sheet"))
    db_session.commit()
    assert goes_to(db_session, groups["Sea/Air Export Pharma"], [AWB]) is None


def test_a_damaged_file_never_stops_the_mail(db_session, groups):
    assert sk.right_template(db_session, groups["4S - Air Import"], [("a.pdf", b"no pdf")], "Pre-Alert") is None


@pytest.mark.parametrize("page,to", [(BL, "4S - Sea Import"), (AWB, "4S - Air Import")])
def test_the_job_is_made_on_the_right_template(db_session, groups, page, to):
    msg = EmailMessage()
    msg["Message-ID"], msg["From"], msg["Subject"] = "<kind-1@example.com>", "agent@example.com", "Pre-Alert"
    msg.set_content("Please find attached.")
    msg.add_attachment(pdf(page), maintype="application", subtype="pdf", filename="bl.pdf")
    conn = MagicMock()
    conn.search.return_value = ("OK", [b"1"])
    conn.fetch.return_value = ("OK", [(b"1 (BODY.PEEK[] {n}", msg.as_bytes())])
    box, right = groups["4S - Air Import"], groups[to]
    doc = db_session.query(TemplateDocument).filter_by(group_id=right.id).one()
    kind = "sea" if to == "4S - Sea Import" else "air"
    with patch("app.core.email_puller._connect", return_value=conn), \
         patch("app.core.docai.ocr_page_image", return_value={"text": page, "tokens": []}), \
         patch(f"app.core.classifier_{kind}_import.assign_documents_detailed",
               return_value=[[{"key": doc.id, "pages": [1], "evidence": "waybill"}]]):
        res = _pull_one_mailbox(db_session, tenant_id=box.tenant_id, forced_group_id=box.id,
                                mail_email="air@example.com", mail_app_password="x", mail_host="imap.zoho.com")
    assert res["ok"] is True, res
    job = db_session.query(Job).one()
    assert job.group_id == right.id
    assert {d.template_document_id for d in db_session.query(JobDocument).filter_by(job_id=job.id)} == {doc.id}
    notes = [e.note for e in db_session.query(JobEvent).filter_by(job_id=job.id) if "mailbox" in (e.note or "")]
    assert bool(notes) == (right is not box)
