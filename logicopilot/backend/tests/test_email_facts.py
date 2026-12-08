"""Facts a pre-alert mail states (MBL no. / date, vessel / voyage) go into the job's EMPTY fields after
extraction - anchored labels only, the house bill never taken, what the documents gave never overwritten
(JOB-1DFD22, 8 Dec 2026: the MBL was only in the mail body)."""
import uuid

from app.core.email_facts import fill_from_mail, read_facts

BODY = ("Dear Team,\nPlease find the pre-alert.\nVESSEL : ZHONG GU XIONG AN / 013W\nETD: 02-12-2026\n"
        "ETA: 10-12-2026\nMBL NO: GOSUHCM80714232\nMBL DATE: 02-12-2026\nThanks and Best Regards")
SUBJECT = "FW: OCEAN PRE ALERT DOCUMENT/BL NO : 1078668807// SHIPPER :NIDEC ADVANCED MOTOR"


def test_read_facts_labels_only():
    got = read_facts(SUBJECT, BODY)
    assert {k: v[0] for k, v in got.items()} == {"mbl_no": "GOSUHCM80714232", "mbl_date": "02-Dec-2026",
                                                  "vessel": "ZHONG GU XIONG AN", "voyage": "013W"}
    assert got["mbl_no"][1] == "MBL NO: GOSUHCM80714232"
    # the subject's MB# - never the HB# next to it
    s = read_facts("Fwd: FW: 72G0085735/AUTOMOTIVE/HB# 6840355813/MB# OOLU8883030720/ETA: 06-Nov-2026", "")
    assert s["mbl_no"][0] == "OOLU8883030720"
    # a house bill only: no MBL is made up
    assert "mbl_no" not in read_facts("Fwd: FLEX - HBL NO: 6911662149", "HBL: 897140033682\nBL NO: 1078668807")
    assert read_facts("", "Master BL No.: MEDUQ1234567\nVoyage No: FY520A")["voyage"][0] == "FY520A"


def test_fill_only_empty_fields_from_the_saved_mail(db_session, tmp_path, monkeypatch):
    from app.core import job_email
    from app.models.field_mark import FieldMark
    from app.models.job import Job, JobFieldValue
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    g = TemplateGroup(tenant_id=t.id, name="Sea", status="approved", mode="Sea Import")
    db_session.add(g)
    db_session.flush()
    doc = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Bill of lading")
    db_session.add(doc)
    db_session.flush()
    mark = FieldMark(tenant_id=t.id, document_id=doc.id, label_name="MBL_NUM", page_number=1, x=0, y=0, width=1,
                     height=1, display_label="Master Bill of Lading Number")
    db_session.add(mark)
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-1DFD22", status="extracted")
    db_session.add(job)
    db_session.flush()
    rows = {
        "mbl": JobFieldValue(tenant_id=t.id, job_id=job.id, template_document_id=doc.id, mark_id=mark.id,
                             label_name="MBL_NUM", extracted_value=""),             # matched by its display label
        "date": JobFieldValue(tenant_id=t.id, job_id=job.id, template_document_id=doc.id, label_name="MBL Date",
                              extracted_value=None),
        "vessel": JobFieldValue(tenant_id=t.id, job_id=job.id, template_document_id=doc.id, label_name="Vessel Name",
                                extracted_value="FROM THE DOCUMENT"),                # the documents win
        "hbl": JobFieldValue(tenant_id=t.id, job_id=job.id, template_document_id=doc.id, label_name="HBL No",
                             extracted_value=""),                                     # never filled from the mail
    }
    db_session.add_all(rows.values())
    db_session.commit()

    monkeypatch.setattr(job_email, "job_email_dir", lambda jid: tmp_path / jid)
    assert fill_from_mail(db_session, job) == 0                                       # no mail saved: nothing
    (tmp_path / job.id).mkdir()
    (tmp_path / job.id / "original.eml").write_text(f"Subject: {SUBJECT}\nContent-Type: text/plain\n\n{BODY}\n")
    assert fill_from_mail(db_session, job) == 2
    assert (rows["mbl"].extracted_value, rows["mbl"].value_source) == ("GOSUHCM80714232", "email")
    assert rows["mbl"].source_note == "From the pre-alert mail: MBL NO: GOSUHCM80714232"
    assert rows["date"].extracted_value == "02-Dec-2026"
    assert rows["vessel"].extracted_value == "FROM THE DOCUMENT" and rows["hbl"].extracted_value == ""
    assert fill_from_mail(db_session, job) == 0                                       # filled now: never again
