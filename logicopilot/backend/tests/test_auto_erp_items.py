"""The Auto ERP submission checklist (app/core/auto_erp_items.py, api/v1/auto_erp_items.py).

The reasons below are the exact words Auto ERP writes; each must land in the right bucket,
because the bucket is what tells an operator which values to check first.
"""
import pytest

from app.core.auto_erp_items import classify, document_item, field_item, grouped_items
from app.models.job import Job, JobFieldValue
from tests.conftest import login, make_user
from tests.test_duplicate_email_scoping import _group, _tenant


@pytest.mark.parametrize("how,status", [
    ('exact match for "Nokia Solutions & Networks India Pvt. Ltd."', "matched"),
    ("names the job branch Chennai", "matched"),
    ("only branch", "matched"),
    ("AI from the consignee address", "suggested"),
    ('AI match for "AIT Worldwide"', "suggested"),
    ('close match for "Nokia Solutions"', "suggested"),
    ('nearest choice for "pcs"', "suggested"),
    ("same as the other lines", "suggested"),
    ("Country of Origin not printed - the shipper's country", "suggested"),
    ("most used on this template's jobs", "default"),
    ("first choice", "default"),
    ("first branch", "default"),
    ("placeholder", "default"),
    ("Terms of Invoice not on the invoice", "default"),
    ("no match on the documents - first option, check it in the ERP", "confirm"),
])
def test_each_reason_lands_in_its_bucket(how, status):
    assert classify(how) == status


class _FV:
    def __init__(self, id, label, row):
        self.id, self.label_name, self.row_index = id, label, row


def test_lines_with_the_same_value_and_reason_are_one_row():
    touched = [(_FV(f"fv{i}", "Product Quantity Type", i), "NOS", "most used on this template's jobs", f"line {i}")
               for i in range(1, 4)]
    touched.append((_FV("fv9", "Product Quantity Type", 9), "KGS", "same as the other lines", "line 9"))
    rows = grouped_items(touched)
    assert [(r["value"], r["where"], len(r["fv_ids"])) for r in rows] == [("NOS", "3 lines", 3), ("KGS", "line 9", 1)]


def _job_with_items(db):
    tenant = _tenant(db)
    group = _group(db, tenant, name="Air Import", mode="Air Import")
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-AUTO1", status="failed",
              auto_erp_submitted=True)
    db.add(job)
    db.flush()
    fv = JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Erp Entry Name",
                       extracted_value="AIT WORLDWIDE LOGISTICS")
    fv2 = JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                        extracted_value="NOKIA SOLUTIONS")
    db.add_all([fv, fv2])
    db.flush()
    job.auto_erp_items = {"items": [
        field_item("ERP Consignee Name", "NOKIA SOLUTIONS", "exact match for \"Nokia\"", [fv2]),
        field_item("Erp Entry Name", "AIT WORLDWIDE LOGISTICS",
                   "no match on the documents - first option, check it in the ERP", [fv]),
        document_item("Freight Certificate"),
    ]}
    db.commit()
    return tenant, job, fv


def test_the_list_puts_what_needs_confirming_first_and_counts_it(client, db_session):
    tenant, job, _fv = _job_with_items(db_session)
    op = make_user(db_session, role="operator", tenant=tenant, email="op@example.com")
    login(client, op.email)

    body = client.get(f"/api/v1/jobs/{job.id}/auto-erp-items").json()
    assert [i["status"] for i in body["items"]] == ["confirm", "confirm", "matched"]
    assert body["open"] == 2


def test_confirm_and_a_correction_both_count_as_checked(client, db_session):
    tenant, job, fv = _job_with_items(db_session)
    op = make_user(db_session, role="operator", tenant=tenant, email="op@example.com")
    login(client, op.email)
    items = client.get(f"/api/v1/jobs/{job.id}/auto-erp-items").json()["items"]
    doc = next(i for i in items if i["kind"] == "document")

    assert client.post(f"/api/v1/jobs/{job.id}/auto-erp-items/{doc['key']}/confirm").status_code == 200
    fv.corrected_value = "EXPEDITORS INTERNATIONAL"
    db_session.commit()

    body = client.get(f"/api/v1/jobs/{job.id}/auto-erp-items").json()
    assert body["open"] == 0
    entry = next(i for i in body["items"] if i["label"] == "Erp Entry Name")
    assert entry["changed"] is True and entry["current"] == "EXPEDITORS INTERNATIONAL"


def test_support_reads_but_cannot_confirm(client, db_session):
    _tenant_, job, _fv = _job_with_items(db_session)
    sup = make_user(db_session, role="support", tenant=None, email="sup@example.com")
    login(client, sup.email)

    items = client.get(f"/api/v1/jobs/{job.id}/auto-erp-items")
    assert items.status_code == 200
    key = items.json()["items"][0]["key"]
    assert client.post(f"/api/v1/jobs/{job.id}/auto-erp-items/{key}/confirm").status_code == 403


def test_an_older_job_gets_its_checklist_from_the_note(client, db_session):
    """The note of JOB-6B658A (production, 30 Nov 2026), word for word."""
    tenant = _tenant(db_session)
    group = _group(db_session, tenant, name="Air Import", mode="Air Import")
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-6B658A", status="failed",
              auto_erp_submitted=True, auto_erp_note=(
        "Sent to the ERP automatically after extraction (Auto ERP Submission). Branch: Chennai. "
        "Picked automatically: Erp Entry Name = AIT WORLDWIDE LOGISTICS INDIA PRIVATE LIMITED (no match on the "
        "documents - first option, check it in the ERP); ERP Consignee Name = NOKIA SOLUTIONS AND NETWORKS INDIA "
        "PRIVATE LIMITED (exact match for \"Nokia Solutions & Networks India Pvt. Ltd.\"); branch_name = CHENNAI "
        "(names the job branch Chennai); ERP Importer Address / Branch Code = SEZ ORAGADAM (AI from the consignee "
        "address); product quantity type = NOS (2 lines), most used on this template's jobs."))
    db_session.add(job)
    db_session.flush()
    for label, value, row in [("Erp Entry Name", "AIT WORLDWIDE LOGISTICS INDIA PRIVATE LIMITED", None),
                              ("product quantity type", "NOS", 1), ("product quantity type", "NOS", 2)]:
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=label,
                                     extracted_value=value, row_index=row))
    db_session.commit()
    op = make_user(db_session, role="operator", tenant=tenant, email="op@example.com")
    login(client, op.email)

    items = client.get(f"/api/v1/jobs/{job.id}/auto-erp-items").json()["items"]
    got = {(i["label"], i["status"], len(i["fv_ids"])) for i in items}
    assert got == {("Erp Entry Name", "confirm", 1), ("ERP Consignee Name", "matched", 0),
                   ("branch_name", "matched", 0), ("ERP Importer Address / Branch Code", "suggested", 0),
                   ("product quantity type", "default", 2)}
    qty = next(i for i in items if i["label"] == "product quantity type")
    assert qty["where"] == "2 lines" and qty["value"] == "NOS"
    db_session.refresh(job)
    assert job.auto_erp_items["from_note"] is True
