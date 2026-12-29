"""app/core/line_net_weight.py: an invoice that prints one net weight for all its products (JOB-CB7027)."""
from uuid import uuid4

from app.core import line_net_weight as w
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

LINES = [("ATORVASTATIN CALCIUM 20MG TABLET 1000S", "5208000"), ("ATORVASTATIN CALCIUM 80MG TABLET 1000S", "3888000")]
ROWS = [{"Product": "ATORVASTATIN CALCIUM TABLETS USP 80MG 1000S NORTHSTAR USA", "Net Weight": "2682.7"},
        {"Product": "ATORVASTATIN CALCIUM TABLETS USP 80MG 1000S NORTHSTAR USA", "Net Weight": "2,682.7"},
        {"Product": "ATORVASTATIN CALCIUM TABLETS USP 20 MG 1000S NORTHSTAR USA", "Net Weight": "2053.7"}]


def _never(_doc):
    raise AssertionError("the packing list must not be read")


def _job(db, lines=LINES, weights=(), unit="KGS", total="7419.100", packing=1):
    t = make_tenant(db, name=f"T{uuid4()}")
    g = TemplateGroup(tenant_id=t.id, name="Pharma", status="approved", mode="Sea Export", entry_mode="excel")
    db.add(g)
    db.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-W1", status="extracted")
    inv, pl = (TemplateDocument(tenant_id=t.id, group_id=g.id, name=n) for n in ("INVOICE", "Packing List"))
    db.add_all([job, inv, pl])
    db.commit()
    d = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id, page_count=3, set_index=2)
    db.add_all([d] + [JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=pl.id, page_count=1) for _ in range(packing)])
    db.commit()
    add = lambda label, value, row=None, doc=d.id, **kw: db.add(JobFieldValue(
        tenant_id=t.id, job_id=job.id, job_document_id=doc, row_index=row, label_name=label, extracted_value=value, **kw))
    add("net weight", total)
    for i, (text, qty) in enumerate(lines, 1):
        kg = weights[i - 1] if weights else None
        add("description", text, i)
        add("quantity", qty, i)
        add("SQC Quantity Unit", unit, i)
        add("SQC Quantity", kg, i)
        add("SQC Quantity", kg, i, doc=None, set_index=2)      # the template's AI field: the ERP Excel reads this one
    db.commit()
    return job


def _got(db, job):
    rows = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == "SQC Quantity").all()
    return sorted((fv.row_index, fv.job_document_id is None, fv.value) for fv in rows)


def test_batches_of_the_packing_list_are_added_up_per_product(db_session):
    job = _job(db_session)
    assert w.fill(db_session, job, reader=lambda d: ROWS) == 2
    assert _got(db_session, job) == [(1, False, "2053.700"), (1, True, "2053.700000"),
                                     (2, False, "5365.400"), (2, True, "5365.400000")]
    items = w.items_for(db_session, job)
    assert [i["status"] for i in items] == ["suggested"] * 2 and all(len(i["fv_ids"]) == 2 for i in items)


def test_a_weight_on_the_invoice_always_comes_first(db_session):
    for weights in (("2000", "5419.1"), ("2000", None)):
        job = _job(db_session, weights=weights)
        before = _got(db_session, job)
        assert w.fill(db_session, job, reader=_never) == 0 and _got(db_session, job) == before
    for kw in ({"unit": "NOS"}, {"total": None}):
        assert w.fill(db_session, _job(db_session, **kw), reader=_never) == 0
    job = _job(db_session)
    job.erp_status = "ok"
    assert w.fill(db_session, job, reader=_never) == 0


def test_one_product_takes_the_invoices_net_weight(db_session):
    job = _job(db_session, lines=LINES[:1])
    assert w.fill(db_session, job, reader=_never) == 1
    assert _got(db_session, job)[0][2] == "7419.100"


def test_without_a_packing_list_that_adds_up_the_weight_is_shared_and_shown(db_session):
    def broken(_d):
        raise RuntimeError("no credits")
    for reader, packing in ((lambda d: ROWS[:2], 1), (broken, 1), (_never, 0)):
        job = _job(db_session, packing=packing)
        assert w.fill(db_session, job, reader=reader) == 2
        kg = [float(v) for _r, ai, v in _got(db_session, job) if ai]
        assert round(sum(kg), 3) == 7419.1 and kg[0] > kg[1]
        assert {i["status"] for i in w.items_for(db_session, job)} == {"confirm"}


def test_names_strengths_and_packs_tell_products_apart():
    n = w._name
    a, b, c = n(LINES[0][0]), n(LINES[1][0]), n("OmeprazoleDRCapUSP20mg1000sHDPE WurUSA-NS")
    assert w.product_for("Atorvastatin Calcium Tablets 80 mg", [a, b, c]) == b
    assert w.product_for("Omeprazole DR Capsules USP 20mg (1000's Pack)", [a, b, c]) == c
    assert w.product_for("LOSARTAN CALCIUM TABLETS 20MG", [a, b, c]) is None      # another invoice's product
    small, big = n("LOSARTAN 50MG TABLET 90S"), n("LOSARTAN 50MG TABLET 1000S")
    assert w.product_for("LOSARTAN 50MG TABLETS 1000'S", [small, big]) == big
    assert w.product_for("LOSARTAN 50MG", [small, big]) is False


def test_a_packing_list_of_two_invoices_and_one_product_on_two_lines(db_session):
    twins = [("METOPROLOL TABLETS USP 50mg 1000's NC", "984"), ("METOPROLOL TABLETS USP 50mg 1000's NC", "1000")]
    job = _job(db_session, lines=twins, total="877.920")
    rows = [{"Product": "METOPROLOL TABLETS USP 50 mg (1000's Pack)", "Net Weight": "877.92"},
            {"Product": "METOPROLOL TABLETS USP 25 mg (500's Pack)", "Net Weight": "1016.07"}]
    assert w.fill(db_session, job, reader=lambda d: rows) == 2
    assert [v for _r, ai, v in _got(db_session, job) if ai] == ["435.420000", "442.500000"]
    assert {i["status"] for i in w.items_for(db_session, job)} == {"confirm"}       # the split is ours
