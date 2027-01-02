"""One job per invoice, except for the exporters on the template's list (app/core/invoice_split.py)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from app.api.v1 import jobs as jobs_api
from app.core import invoice_split as sp
from app.core.job_email import job_email_dir, read_email_meta, save_original_email
from app.core.system_settings import set_extraction_engine
from app.models.field_mark import FieldMark
from app.models.job import Job, JobDocument, JobEvent, JobFieldValue, UnmatchedUploadPage
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

LIST = ["SANMAR MATRIX METALS LIMITED", "ACCURATE PRODUCTS CORPORATION PVT LTD", "SUNDARAM-CLAYTON LIMITED",
        "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD", "CATERPILLAR INDIA PRIVATE LIMITED", "POLYHOSE INDIA PVT LTD",
        "ARGO-HYTOS PRIVATE LIMTED", "TRIUMPH INTERNATIONAL (INDIA) PVT LTD", "MADRAS INDUSTRIAL PRODUCTS"]
MASTER = {sp.name_key(n) for n in ("POLYHOSE INDIA (RUBBER) PVT. LTD", "POLYHOSE SATO-SHOJI METAL WORKS PRIVATE LIMITED",
                                   "CATERPILLAR INDIA ENGINEERING SOLUTIONS PRIVATE LIMITED")}


@pytest.mark.parametrize("printed, listed", [
    ("ARGO-HYTOS (P) LIMITED", "ARGO-HYTOS PRIVATE LIMTED"),
    ("M/s. Accurate Products Corporation Pvt.Ltd.", "ACCURATE PRODUCTS CORPORATION PVT LTD"),
    ("SUNDRAM-CLAYTON LIMITED", "SUNDARAM-CLAYTON LIMITED"),
    ("Caterpillar India Private Limited, Small Drivetrain Systems", "CATERPILLAR INDIA PRIVATE LIMITED"),
    ("Nokia Solutions & Networks India Private Limited", "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD"),
    ("TRIUMPH INTERNATIONAL INDIA PRIVATE LIMITED", "TRIUMPH INTERNATIONAL (INDIA) PVT LTD"),
    ("POLYHOSE INDIA (RUBBER) PVT LTD", None), ("CATERPILLAR INDIA ENGINEERING SOLUTIONS PVT LTD", None),
    ("ACCURATE STEEL FORGINGS (I) LTD", None), ("SUNDRAM FASTENERS LIMITED", None), ("PRIVATE LIMITED", None), ("", None)])
def test_names(printed, listed):
    assert sp.on_list(printed, LIST, MASTER.__contains__) == listed


def doc(i, kind, s, number=None, exporter="AUTOTECH INDUSTRIES (INDIA) PRIVATE LIMITED", name="", text="x"):
    return {"id": i, "kind": kind, "set": s, "number": number, "exporter": exporter, "name": name, "text": text}


def parts(docs, copies=None):
    found, why = sp.plan(docs, LIST, copies or {}, MASTER.__contains__)
    return [p["docs"] for p in found], why


def test_each_invoice_takes_its_own_packing_list():
    got, _ = parts([doc("i1", "Invoice", 1, "26-27/02656", name="Exp Inv No 02656.pdf"),
                    doc("i2", "Invoice", 2, "26-27/02633", name="Exp Inv No 02633.pdf"),
                    doc("p1", "PackingList", 1), doc("p2", "PackingList", None, name="Packing 02633.xlsx")])
    assert got == [["i1", "p1"], ["i2", "p2"]]


def test_a_shared_packing_list_goes_to_every_job():
    two = [doc("i1", "Invoice", 1, "JREXP0872627"), doc("i2", "Invoice", 2, "JREXP0882627")]
    assert parts([*two, doc("p", "PackingList", 1, text="")])[0] == [["i1", "p"], ["i2", "p"]]
    assert parts([*two, doc("p", "PackingList", 1, text="JREXP0872627, JREXP0882627")])[0] == [["i1", "p"], ["i2", "p"]]
    assert parts([*two, doc("p", "PackingList", 1, text="Inv JREXP0872627")])[0] == [["i1", "p"], ["i2"]]


def test_numbers_of_one_year_are_different_invoices():
    got, why = parts([doc("i1", "Invoice", 1, "EXP/008/26-27"), doc("i2", "Invoice", 2, "EXP/009/26-27")])
    assert len(got) == 2 and not why


@pytest.mark.parametrize("second, says", [
    (doc("i2", "Invoice", 2, None), "number"), (doc("i2", "Invoice", 2, "INV-2002", exporter=None), "exporter"),
    (doc("i2", "Invoice", 2, "INV-10O1"), "same invoice"), (doc("i2", "Invoice", 2, "INV-101"), "same invoice")])
def test_not_clear_stays_one_job(second, says):
    got, why = parts([doc("i1", "Invoice", 1, "INV-1001"), second])
    assert got == [] and says in why


def test_listed_one_invoice_and_rupee_copy_stay():
    a = doc("i1", "Invoice", 1, "INV-1001", exporter="Argo-Hytos (P) Limited")
    assert parts([a, doc("i2", "Invoice", 2, "INV-2002", exporter=None)]) == ([], "")
    assert parts([doc("i1", "Invoice", 1, "INV-1001")]) == ([], "")
    assert parts([doc("i1", "Invoice", 1, "INV-1001"), doc("i2", "Invoice", 2, "GST-77")], {2: 1}) == ([], "")


def test_setting():
    on = sp.clean_setting({"on": True, "keep_together": [" A  B ", "A B"]}, None)
    assert on["keep_together"] == ["A B"]
    assert sp.clean_setting({"keep_together": ["C"]}, on) == {"since": on["since"], "keep_together": ["C"]}
    assert sp.clean_setting({"on": False}, on) is None
    with pytest.raises(ValueError):
        sp.clean_setting({"keep_together": ["Pvt Ltd"]}, None)


# ------------------------------------------------------------------ the whole read
@pytest.fixture
def mail_job(db_session, tmp_path, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    set_extraction_engine(db_session, "ocr_gpt4o_mini")
    tenant = make_tenant(db_session)
    group = TemplateGroup(tenant_id=tenant.id, name="4S - Sea Export", status="ready", mode="Sea Export",
                          invoice_split={"since": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
                                         "keep_together": LIST})
    db_session.add(group)
    db_session.flush()
    slots = {}
    for i, (name, kind) in enumerate((("INVOICE", "Invoice"), ("Packing List", "PackingList"))):
        t = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name=name, doc_type=kind, order_index=i)
        db_session.add(t)
        db_session.flush()
        slots[kind] = t
        for label in ("invoice number", "EXPORTER NAME"):
            db_session.add(FieldMark(tenant_id=tenant.id, document_id=t.id, label_name=label, page_number=1,
                                     x=0.1, y=0.1, width=0.2, height=0.05))
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-MAIL", status="extracting")
    db_session.add(job)
    db_session.flush()
    for i, number in enumerate(("INV-1001", "INV-2002", "INV-3003")):
        jd = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=slots["Invoice"].id, file_index=i,
                         original_name=f"{number}.pdf", page_count=1)
        db_session.add(jd)
        db_session.flush()
        _file(jd, number)
    jd = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=slots["PackingList"].id,
                     original_name="PL.pdf", page_count=1)
    db_session.add(jd)
    db_session.flush()
    _file(jd, "PACKING INV-1001 INV-2002 INV-3003")
    page = tmp_path / "jobs" / job.id / "unmatched" / "a.png"
    page.parent.mkdir(parents=True)
    page.write_bytes(b"png")
    db_session.add(UnmatchedUploadPage(tenant_id=tenant.id, job_id=job.id, original_filename="x.pdf", page_number=1,
                                       image_path=str(page), ocr_text="x"))
    db_session.commit()
    save_original_email(job.id, None, [("x.pdf", b"x")], "a@b.c", "Invoices")
    return job


def _file(jd, text):
    folder = jobs_api._job_doc_dir(jd.id)
    (folder / "pages").mkdir(parents=True)
    (folder / "original.pdf").write_text(text)
    jd.file_path = str(folder / "original.pdf")


def _read(db, job, exporter="Autotech Industries (India) Private Limited", **kw):
    """Reads the job; a child's read is only asked for (its queue is not part of this test)."""
    page = lambda folder, _p: {"text": (Path(folder) / "original.pdf").read_text()}  # noqa: E731

    def fields(text, *_a, **_k):
        number = text.split()[0] if not text.startswith("PACKING") else text.split()[1]
        return {"invoice number": number, "EXPORTER NAME": exporter}

    asked = []
    with patch("app.api.v1.jobs.get_page_ocr", side_effect=page), \
            patch("app.api.v1.jobs.extract_document_fields", side_effect=fields), \
            patch("app.api.v1.jobs._begin_extraction", side_effect=lambda _db, j, *a, **k: asked.append(j)):
        jobs_api.run_extraction(db, job, **kw)
    db.refresh(job)
    return asked


def _papers(db, job):
    return sorted(d.original_name for d in db.query(JobDocument).filter(JobDocument.job_id == job.id) if d.file_path)


def _numbers(db, job):
    """The numbers of the job's invoices (the shared packing list names the first one on every job)."""
    return {v.extracted_value for v in db.query(JobFieldValue).join(
        JobDocument, JobDocument.id == JobFieldValue.job_document_id).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.label_name == "invoice number",
        JobDocument.original_name != "PL.pdf")}


def test_three_invoices_become_three_jobs(db_session, mail_job):
    children = _read(db_session, mail_job)
    assert len(children) == 2 and db_session.query(Job).count() == 3
    assert mail_job.status == "extracted" and _numbers(db_session, mail_job) == {"INV-1001"}
    assert _papers(db_session, mail_job) == ["INV-1001.pdf", "PL.pdf"]
    for child, number in zip(children, ("INV-2002", "INV-3003")):
        assert _papers(db_session, child) == [f"{number}.pdf", "PL.pdf"]
        rows = db_session.query(JobDocument).filter(JobDocument.job_id == child.id).all()
        assert all(Path(d.file_path).is_file() and d.file_index == 0 for d in rows)
        assert read_email_meta(child.id)["subject"] == "Invoices" and sp.mail_job_id(child) == mail_job.id
        loose = db_session.query(UnmatchedUploadPage).filter(UnmatchedUploadPage.job_id == child.id).one()
        assert Path(loose.image_path).is_file() and child.id in loose.image_path
        assert _read(db_session, child) == []              # its own read never splits again
        assert child.status == "extracted" and _numbers(db_session, child) == {number}
    files = [d.file_path for d in db_session.query(JobDocument) if d.file_path]
    assert len(files) == len(set(files)) == 6
    assert _read(db_session, mail_job, is_rerun=True) == []


def test_listed_exporter_stays_one_job_and_says_nothing(db_session, mail_job):
    assert _read(db_session, mail_job, "ARGO-HYTOS (P) LIMITED") == []
    assert db_session.query(Job).count() == 1 and len(_papers(db_session, mail_job)) == 4
    assert not db_session.query(JobEvent).filter(JobEvent.note.like("%invoice%")).count()


def test_unclear_exporter_stays_one_job_with_a_note(db_session, mail_job):
    assert _read(db_session, mail_job, "") == []
    assert db_session.query(Job).count() == 1 and mail_job.status == "extracted"
    assert db_session.query(JobEvent).filter(JobEvent.note.like("Kept as one job%exporter%")).count() == 1


@pytest.mark.parametrize("case", ["off", "older job", "not from a mail", "re-read"])
def test_every_other_job_is_left_alone(db_session, mail_job, case):
    group = db_session.get(TemplateGroup, mail_job.group_id)
    if case == "off":
        group.invoice_split = None
    elif case == "older job":
        mail_job.created_at = datetime.now(timezone.utc) - timedelta(days=1)
    elif case == "not from a mail":
        (job_email_dir(mail_job.id) / "meta.json").unlink()
    db_session.commit()
    assert _read(db_session, mail_job, is_rerun=case == "re-read") == []
    assert db_session.query(Job).count() == 1 and len(_papers(db_session, mail_job)) == 4


def test_a_split_that_fails_leaves_one_whole_job(db_session, mail_job):
    with patch("app.core.invoice_split._copy_loose_papers", side_effect=OSError("disk full")):
        assert _read(db_session, mail_job) == []
    assert db_session.query(Job).count() == 1 and mail_job.status == "extracted"
    assert len(_papers(db_session, mail_job)) == 4 and len(_numbers(db_session, mail_job)) == 3
    assert all(Path(d.file_path).is_file() for d in db_session.query(JobDocument) if d.file_path)
