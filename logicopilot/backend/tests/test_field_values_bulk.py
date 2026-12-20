"""POST /jobs/{job_id}/field-values/bulk (correct_field_values_bulk) - the bulk update windows
(Bulk Update PQU, Apply CTH, Apply Country, IGST Levy Sr No) save every product in ONE request,
through the same steps as PATCH /job-field-values/{id}."""
from app.models.field_value_edit import FieldValueEdit
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import login, make_tenant, make_user


def _job_with_lines(db_session, tenant, n=3, reference="JOB-BULK"):
    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="approved")
    db_session.add(group)
    db_session.commit()
    db_session.refresh(group)
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=reference, status="extracted")
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    fvs = []
    for row in range(1, n + 1):
        fv = JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Product Quantity Unit",
                           row_index=row, set_index=1, extracted_value="NOS")
        db_session.add(fv)
        fvs.append(fv)
    header = JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Vessel Name", extracted_value="X")
    db_session.add(header)
    db_session.commit()
    for fv in fvs + [header]:
        db_session.refresh(fv)
    return job, fvs, header


def test_every_product_is_saved_in_one_request(client, db_session):
    tenant = make_tenant(db_session)
    job, fvs, _ = _job_with_lines(db_session, tenant)
    op = make_user(db_session, role="operator", tenant=tenant, email="op-bulk1@example.com")
    login(client, op.email)

    resp = client.post(f"/api/v1/jobs/{job.id}/field-values/bulk",
                       json={"updates": [{"id": fv.id, "value": " PCS "} for fv in fvs]})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"updated": 3}
    for fv in fvs:
        db_session.refresh(fv)
        assert fv.corrected_value == "PCS"          # stripped, as the single save does
    edits = db_session.query(FieldValueEdit).filter(FieldValueEdit.job_id == job.id).count()
    assert edits == 3                                # one history row per product


def test_a_value_of_another_job_saves_nothing(client, db_session):
    tenant = make_tenant(db_session)
    job, fvs, _ = _job_with_lines(db_session, tenant)
    other, other_fvs, _ = _job_with_lines(db_session, tenant, reference="JOB-BULK2")
    op = make_user(db_session, role="operator", tenant=tenant, email="op-bulk2@example.com")
    login(client, op.email)

    resp = client.post(f"/api/v1/jobs/{job.id}/field-values/bulk",
                       json={"updates": [{"id": fvs[0].id, "value": "PCS"}, {"id": other_fvs[0].id, "value": "PCS"}]})
    assert resp.status_code == 404
    db_session.refresh(fvs[0])
    assert fvs[0].corrected_value is None            # all or nothing


def test_a_job_level_box_is_refused(client, db_session):
    tenant = make_tenant(db_session)
    job, fvs, header = _job_with_lines(db_session, tenant)
    op = make_user(db_session, role="operator", tenant=tenant, email="op-bulk3@example.com")
    login(client, op.email)

    resp = client.post(f"/api/v1/jobs/{job.id}/field-values/bulk",
                       json={"updates": [{"id": fvs[0].id, "value": "PCS"}, {"id": header.id, "value": "Y"}]})
    assert resp.status_code == 400
    db_session.refresh(fvs[0])
    assert fvs[0].corrected_value is None
