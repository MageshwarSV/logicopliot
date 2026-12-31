"""Deleting a wrong invoice takes its whole product line, the fixed values too (JOB-A19CE0, 25 Dec 2026): nine
fixed duty values stayed behind and the ERP was sent a first product with a blank CTH."""
from app.api.v1.jobs import _drop_document_values, _drop_lines_without_a_document
from app.models.custom_field import CustomField
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _job(db, packing_reads_line=False, lines_only=False):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", mode="Air Import")
    db.add(g)
    db.flush()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="Invoice")
    pl = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Packing List", doc_type="Packing List")
    duty = CustomField(tenant_id=t.id, group_id=g.id, label_name="IGST Duty", kind="hardcoded")
    box = CustomField(tenant_id=t.id, group_id=g.id, label_name="Containers", kind="ai", multi_value_from_document=True)
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-1", status="extracted")
    db.add_all([inv, pl, duty, box, job])
    db.flush()

    def val(label, s, jd=None, cf=None):
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, extracted_value="x", row_index=1,
                             set_index=s, job_document_id=jd and jd.id, custom_field_id=cf and cf.id,
                             template_document_id=jd and jd.template_document_id))
    docs = {}
    for s in (1, 2):
        docs[s] = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id, set_index=s,
                              original_name=f"i{s}.pdf")
        db.add(docs[s])
        db.flush()
        val("product_description", s, docs[s])
        val("IGST Duty", s, cf=duty)
    val("Containers", None, cf=box)
    if packing_reads_line:
        p = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=pl.id, set_index=1, original_name="p.pdf")
        db.add(p)
        db.flush()
        val("item_quantity", 1, p)
    db.commit()
    if lines_only:
        db.query(JobFieldValue).filter_by(job_document_id=docs[1].id).delete()
        _drop_lines_without_a_document(db, job, 1)
    else:
        _drop_document_values(db, job, docs[1])
    db.commit()
    return sorted((f.label_name, f.set_index) for f in db.query(JobFieldValue).filter_by(job_id=job.id))


def test_nothing_of_the_deleted_invoice_is_left(db_session):
    assert [x for x in _job(db_session) if x[1] == 1] == []


def test_the_other_invoice_and_the_containers_stay(db_session):
    assert {x for x in _job(db_session, lines_only=True)} == {("product_description", 2), ("IGST Duty", 2),
                                                          ("Containers", None)}


def test_a_line_the_packing_list_still_reads_keeps_its_fixed_values(db_session):
    left = _job(db_session, packing_reads_line=True)
    assert ("IGST Duty", 1) in left and ("item_quantity", 1) in left


def _copies(db, first="PUMP", second="PUMP"):
    """One invoice filed twice; each copy reads line 1, and the line has its CTH. The second copy is removed."""
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", mode="Air Import")
    db.add(g)
    db.flush()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="Invoice")
    cth = CustomField(tenant_id=t.id, group_id=g.id, label_name="CTH", kind="lookup")
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-1", status="extracted")
    db.add_all([inv, cth, job])
    db.flush()
    docs = [JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id, set_index=1, original_name="i.pdf")
            for _ in range(2)]
    db.add_all(docs)
    db.flush()
    add = lambda label, value, **kw: db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label,
                                                          extracted_value=value, row_index=1, **kw))
    for d, text in zip(docs, (first, second)):
        add("product_description", text, job_document_id=d.id, template_document_id=inv.id)
        add("item_quantity", "1", job_document_id=d.id, template_document_id=inv.id)
    add("CTH", "85235100", custom_field_id=cth.id, set_index=1)
    db.commit()
    _drop_document_values(db, job, docs[1])
    db.commit()
    return sorted((f.label_name, f.extracted_value) for f in db.query(JobFieldValue).filter_by(job_id=job.id))


def test_removing_the_second_copy_of_an_invoice_keeps_the_cth_of_its_lines(db_session):
    """JOB-9C2F18 (31 Dec 2026): both lines lost their CTH and the ERP refused the job."""
    assert _copies(db_session) == [("CTH", "85235100"), ("item_quantity", "1"), ("product_description", "PUMP")]


def test_a_line_that_reads_differently_does_not_inherit_the_cth(db_session):
    assert "CTH" not in dict(_copies(db_session, second="VALVE"))
