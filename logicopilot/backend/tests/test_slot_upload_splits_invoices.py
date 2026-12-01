"""A PDF put straight into the Invoice slot with its own Upload button is split into one
document per invoice, wherever the invoice number printed on its pages changes - the same split
the mail and Smart Upload already make (doc_sets.split_claim_pages_by_invoice_number).

Found live 2026-12-01, JOB-060872: "201 invoice-1.pdf" held invoices 2490658 / 2490659 /
2490660, one a page. Uploaded into the Invoice slot it was read as ONE invoice - the first one's
number and date, all three products under it - and the ERP refused it.
"""
from pathlib import Path

import app.api.v1.jobs as jobs_api
from app.models.job import Job, JobDocument
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import login, make_tenant, make_user

# The words around the number as the OCR gave them on JOB-060872 (label and value on their
# own lines).
_PAGE = "Gold Circuit Electronics Ltd.\nInvoice\nBU CODE:\nInvoice NO:\n{no}\nSOLD TO:\nDATE:\n21-NOV-2026\n"


def _pdf(pages: int) -> bytes:
    import fitz

    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=200, height=200)
    return doc.tobytes()


def _setup(db_session, doc_type="Invoice"):
    tenant = make_tenant(db_session)
    # An operator cannot log in to a tenant with no active Tenant Admin (auth.login).
    make_user(db_session, role="tenant_admin", tenant=tenant, email="admin-split@example.com")
    group = TemplateGroup(tenant_id=tenant.id, name="Air import", status="approved")
    db_session.add(group)
    db_session.flush()
    slot = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice",
                            doc_type=doc_type)
    db_session.add(slot)
    db_session.flush()
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-060872", status="extracted")
    db_session.add(job)
    db_session.flush()
    db_session.add(JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=slot.id,
                               file_path=None, page_count=0, file_index=0))
    db_session.commit()
    return tenant, slot, job


def _ocr_reading(monkeypatch, numbers: list[str]):
    """The page reader, answering by page number (the slot split renders page_1.png, ...)."""
    calls = []

    def fake(path):
        n = int(Path(path).stem.split("_")[1])
        calls.append(n)
        return {"text": _PAGE.format(no=numbers[n - 1]), "tokens": []}

    monkeypatch.setattr(jobs_api, "ocr_page_image", fake)
    return calls


def _upload(client, db_session, tenant, job, slot, content):
    op = make_user(db_session, role="operator", tenant=tenant, email="op-split@example.com")
    login(client, op.email)
    return client.post(f"/api/v1/jobs/{job.id}/documents/{slot.id}/upload",
                       files={"file": ("201 invoice-1.pdf", content, "application/pdf")})


def _docs(db_session, job, slot):
    return (db_session.query(JobDocument)
            .filter(JobDocument.job_id == job.id, JobDocument.template_document_id == slot.id,
                    JobDocument.file_path.isnot(None))
            .order_by(JobDocument.file_index).all())


def test_three_invoices_in_one_pdf_become_three_invoice_documents(client, db_session,
                                                                  monkeypatch):
    tenant, slot, job = _setup(db_session)
    _ocr_reading(monkeypatch, ["2490658", "2490659", "2490660"])

    resp = _upload(client, db_session, tenant, job, slot, _pdf(3))
    assert resp.status_code == 200, resp.text

    docs = _docs(db_session, job, slot)
    assert [d.page_count for d in docs] == [1, 1, 1]
    assert [d.original_name for d in docs] == [
        "201 invoice-1.pdf (invoice 1 of 3)", "201 invoice-1.pdf (invoice 2 of 3)",
        "201 invoice-1.pdf (invoice 3 of 3)"]
    assert all(Path(d.file_path).exists() for d in docs)


def test_one_invoice_over_several_pages_stays_one_document(client, db_session, monkeypatch):
    tenant, slot, job = _setup(db_session)
    _ocr_reading(monkeypatch, ["2490658", "2490658", "2490658"])

    assert _upload(client, db_session, tenant, job, slot, _pdf(3)).status_code == 200
    docs = _docs(db_session, job, slot)
    assert [(d.page_count, d.original_name) for d in docs] == [(3, "201 invoice-1.pdf")]


def test_a_slot_that_is_not_an_invoice_is_never_split_or_read(client, db_session, monkeypatch):
    tenant, slot, job = _setup(db_session, doc_type="BL")
    calls = _ocr_reading(monkeypatch, ["111111", "222222"])

    assert _upload(client, db_session, tenant, job, slot, _pdf(2)).status_code == 200
    assert [d.page_count for d in _docs(db_session, job, slot)] == [2]
    assert calls == []


def test_a_page_that_cannot_be_read_lands_the_file_whole(client, db_session, monkeypatch):
    tenant, slot, job = _setup(db_session)

    def broken(path):
        raise RuntimeError("Document AI is down")

    monkeypatch.setattr(jobs_api, "ocr_page_image", broken)
    assert _upload(client, db_session, tenant, job, slot, _pdf(3)).status_code == 200
    assert [d.page_count for d in _docs(db_session, job, slot)] == [3]
