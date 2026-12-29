"""The Combined Description prints the customer's own part number, whichever field it was read into
(app/core/line_part_code.py)."""
import pytest

from app.api.v1.jobs import rebuild_party_composites
from app.core import cth_master_pick as pick
from app.core.line_part_code import PartList, is_customers_own
from app.core.returnable_defaults import is_crate_line
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
from app.models.custom_field import CustomField
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.returnable_default import ReturnableRowDefault
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

INDEX = pick.RowIndex([("CIS1-29-101933-01", "CONNECTOR", "85366990"), ("CIS1-29-102889-01", "CONNECTOR", "85366990"),
                       ("17-17817-02", "EEPROM", "85423200"), ("6131.02", "PANEL", "85177990"),
                       ("987685C", "BOARD", "85340000"), ("29537318", "HUB", "87084000")])
PARTS = PartList(pick.Sources(None, INDEX))
CUSTOMER, MATERIAL = "Customer Part code", "item_material_code"
OPEN, CLOSE = {"fixed": "("}, {"fixed": ")"}


@pytest.mark.parametrize("code, material, wanted", [
    ("", "CIS1-29-101933-01", True),                    # MAA/AI/39264: customer field empty
    ("1712241257", "CIS1-29-102889-01", True),          # ... and the two read the wrong way round
    ("29-101933-01", "CIS1-29-101933-01", True),        # the prefix lost in one of them
    ("CIS1-29-102889-01", "987685C", False),            # the customer's number is known: it stays
    ("6131.09", "987685C", False),                      # a variant of a known part is known too
    ("CIS1-17-17817-02", "17-17817-02", False),         # MAA/AI/38164: the fuller form stays
    ("", "1708142008", False),                          # not in the list: nothing is put in
    ("1712241257", "1708142008", False),
    ("CIS1-29-102889-01", "", False), ("", "", False),
    ("CIS1 29 102889 01", "CIS1-29-102889-01", False),  # the same number
])
def test_which_number_is_the_customers(code, material, wanted):
    assert is_customers_own(code, material, PARTS) is wanted


def test_without_a_part_list_nothing_is_known():
    assert is_customers_own("", "CIS1-29-101933-01", PartList(pick.Sources(None, None))) is False


def _job(db, lines, fmt=(OPEN, CUSTOMER, CLOSE, "product_description")):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved")
    db.add(g)
    db.commit()
    td = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="Invoice")
    cf = CustomField(tenant_id=t.id, group_id=g.id, label_name="Combined Description", kind="composite",
                     per_row=True, composite_source_labels=["product_description"], composite_separators=[""])
    cth = CustomField(tenant_id=t.id, group_id=g.id, label_name="Dump CTH Number", kind="lookup", per_row=True,
                      lookup_key_label=CUSTOMER)
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-P1", status="extracted")
    db.add_all([td, cf, cth, job])
    db.commit()
    db.add(CompositeFieldConsigneeDefault(tenant_id=t.id, custom_field_id=cf.id, consignee_key="ACME PRIVATE LIMITED",
                                          source_labels=list(fmt), separators=["", "", "", " "][:len(fmt)]))
    db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="ERP Consignee Name",
                         extracted_value="ACME PRIVATE LIMITED"))
    jd = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=td.id, page_count=1)
    db.add(jd)
    db.commit()
    for i, (code, material, desc, typed) in enumerate(lines, start=1):
        for label, value in ((CUSTOMER, code), (MATERIAL, material), ("product_description", desc)):
            db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, job_document_id=jd.id, label_name=label, row_index=i,
                                 extracted_value=value, corrected_value=typed if label == CUSTOMER else None))
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, custom_field_id=cf.id, row_index=i,
                             label_name="Combined Description", extracted_value=""))
    db.commit()
    return job, cf


def _said(db, job, label="Combined Description"):
    return [fv.value for fv in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.label_name == label, JobFieldValue.row_index.isnot(None))
        .order_by(JobFieldValue.row_index).all()]


@pytest.fixture()
def part_list(monkeypatch):
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: INDEX)


def test_the_description_carries_the_customers_number(db_session, part_list):
    job, _ = _job(db_session, [("", "CIS1-29-101933-01", "CONN A", None),
                               ("1712241257", "CIS1-29-102889-01", "CONN B", None),
                               ("CIS1-29-102889-01", "1712241257", "CONN C", None),
                               ("", "1708142008", "CONN D", None),
                               ("CIS1-17-17817-02", "17-17817-02", "PROM", None)])
    rebuild_party_composites(db_session, job)
    assert _said(db_session, job) == ["(CIS1-29-101933-01) CONN A", "(CIS1-29-102889-01) CONN B",
                                      "(CIS1-29-102889-01) CONN C", "CONN D", "(CIS1-17-17817-02) PROM"]
    # The two fields themselves stay as they were read.
    assert _said(db_session, job, CUSTOMER)[:2] == ["", "1712241257"]


def test_a_number_typed_by_hand_is_what_the_person_wants(db_session, part_list):
    job, _ = _job(db_session, [("1712241257", "CIS1-29-102889-01", "CONN", "MY-OWN-1")])
    rebuild_party_composites(db_session, job)
    assert _said(db_session, job) == ["(MY-OWN-1) CONN"]


def test_a_crate_keeps_its_marking(db_session, part_list):
    """Allison: the crate's "customer" number is its marking (GM5332), its material number is a known part."""
    crate = "DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES MATERIAL #29537318/CNTR#GM5332"
    job, _ = _job(db_session, [("GM5332", "29537318", crate, None), ("GM5332", "29537318", "HUB", None),
                               ("GM5332", "29537318", "RETURNABLE PACKAGING CRATES", None)])
    db_session.add(ReturnableRowDefault(
        tenant_id=job.tenant_id, group_id=job.group_id, label_name="product_description",
        value_pattern="DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES MATERIAL #{item_material_code}/CNTR#{x}"))
    db_session.commit()
    rebuild_party_composites(db_session, job)
    assert _said(db_session, job) == [f"(GM5332) {crate}", "(29537318) HUB", "(GM5332) RETURNABLE PACKAGING CRATES"]


def test_a_format_that_prints_both_numbers_is_left_alone(db_session, part_list):
    job, _ = _job(db_session, [("1712241257", "CIS1-29-102889-01", "CONN", None)], fmt=(CUSTOMER, MATERIAL))
    rebuild_party_composites(db_session, job)
    assert _said(db_session, job) == ["1712241257CIS1-29-102889-01"]


def test_a_failing_part_list_leaves_the_number_as_read(db_session, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no list")
    monkeypatch.setattr(pick, "sources", broken)
    job, _ = _job(db_session, [("1712241257", "CIS1-29-102889-01", "CONN", None)])
    rebuild_party_composites(db_session, job)
    assert _said(db_session, job) == ["(1712241257) CONN"]


def test_short_wording_never_makes_a_line_a_crate():
    rules = [ReturnableRowDefault(label_name="unit", value_pattern="NOS"),
             ReturnableRowDefault(label_name="", value_pattern="", skip_rows=True)]
    assert is_crate_line({"unit": "NOS", "product_description": "HUB"}, rules) is False
    assert is_crate_line({"product_description": "RETURNABLE PACKAGING CRATES 29537318"}, []) is True
