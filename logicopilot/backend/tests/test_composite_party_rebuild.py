"""Combined Description takes the ERP party's saved format once that party is filled in.

The format is keyed on "ERP Consignee Name", which Auto ERP / the importer suggestion fill only
AFTER run_extraction has built the composite - so rebuild_party_composites runs right after them
(2026-12-07). An empty field also drops the brackets wrapped round it ("() DESCRIPTION")."""
from app.api.v1.jobs import _join_composite_pieces, rebuild_party_composites
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
from app.models.custom_field import CustomField
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

OPEN, CLOSE = {"fixed": "("}, {"fixed": ")"}
PART_FIRST = [OPEN, "Customer Part code", CLOSE, "product_description"]
PART_FIRST_SEPS = ["", "", "", " "]


def test_an_empty_field_takes_its_brackets_with_it():
    assert _join_composite_pieces(["(", "CP-1", ")", "WIDGET"], PART_FIRST_SEPS, PART_FIRST) == "(CP-1) WIDGET"
    assert _join_composite_pieces(["(", "", ")", "WIDGET"], PART_FIRST_SEPS, PART_FIRST) == "WIDGET"
    # A prefix that opens the bracket counts too.
    cfg = [{"fixed": "(P/N :"}, "item_material_code", CLOSE, "product_description"]
    assert _join_composite_pieces(["(P/N :", "", ")", "WIDGET"], PART_FIRST_SEPS, cfg) == "WIDGET"
    # Fixed text that is not just the closing bracket stays.
    cfg = ["product_description", {"fixed": "-PART NO."}, "Customer Part code", {"fixed": "(SPARE PARTS)"}]
    assert (_join_composite_pieces(["WIDGET", "-PART NO.", "", "(SPARE PARTS)"], ["", " ", "", ""], cfg)
            == "WIDGET -PART NO.(SPARE PARTS)")
    # Without the configured pieces the join is exactly as before.
    assert _join_composite_pieces(["(", "", ")", "WIDGET"], PART_FIRST_SEPS) == "() WIDGET"


def _job_with_lines(db_session):
    tenant = make_tenant(db_session)
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved")
    db_session.add(group)
    db_session.commit()
    tdoc = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice", doc_type="Invoice")
    db_session.add(tdoc)
    cf = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="Combined Description",
                     kind="composite", per_row=True, composite_source_labels=["product_description"],
                     composite_separators=[""])
    db_session.add(cf)
    db_session.commit()
    db_session.add(CompositeFieldConsigneeDefault(tenant_id=tenant.id, custom_field_id=cf.id,
                                                  consignee_key="ACME IMPORTS PRIVATE LIMITED",
                                                  source_labels=PART_FIRST, separators=PART_FIRST_SEPS))
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-T1", status="extracted")
    db_session.add(job)
    db_session.commit()
    jd = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=tdoc.id,
                     file_path="fake/none.pdf", page_count=1)
    db_session.add(jd)
    db_session.commit()
    lines = [("WIDGET", "CP-1", None), ("GADGET", "", None), ("BOLT", "CP-3", "TYPED BY HAND")]
    for i, (desc, part, typed) in enumerate(lines, start=1):
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, job_document_id=jd.id,
                                     label_name="product_description", extracted_value=desc, row_index=i))
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, job_document_id=jd.id,
                                     label_name="Customer Part code", extracted_value=part, row_index=i))
        # What run_extraction wrote: the template's own format, the party not known yet.
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, custom_field_id=cf.id,
                                     label_name="Combined Description", extracted_value=desc,
                                     corrected_value=typed, row_index=i))
    db_session.commit()
    return tenant, job, cf


def _descriptions(db_session, job, cf):
    rows = (db_session.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id)
            .order_by(JobFieldValue.row_index).all())
    return [(r.extracted_value, r.corrected_value) for r in rows]


def test_rebuilt_with_the_party_format_once_the_party_is_filled(db_session):
    tenant, job, cf = _job_with_lines(db_session)

    # No ERP party yet: nothing to rebuild with.
    assert rebuild_party_composites(db_session, job) == 0

    # Auto ERP / the importer suggestion fills the party ...
    db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                                 extracted_value="ACME IMPORTS PRIVATE LIMITED"))
    db_session.commit()
    assert rebuild_party_composites(db_session, job) == 2
    db_session.commit()

    assert _descriptions(db_session, job, cf) == [
        ("(CP-1) WIDGET", None),
        ("GADGET", None),                        # no part code: no "()" either
        ("(CP-3) BOLT", "TYPED BY HAND"),        # a person's correction stays what is shown
    ]
    # Run again: nothing left to change.
    assert rebuild_party_composites(db_session, job) == 0


def test_a_party_without_its_own_format_is_left_as_read(db_session):
    tenant, job, cf = _job_with_lines(db_session)
    db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                                 extracted_value="SOMEONE ELSE PRIVATE LIMITED"))
    db_session.commit()
    assert rebuild_party_composites(db_session, job) == 0
    assert [d for d, _ in _descriptions(db_session, job, cf)] == ["WIDGET", "GADGET", "BOLT"]


def test_a_re_read_auto_erp_job_gets_the_party_format_back(db_session, monkeypatch):
    """MAA/AI/37515: Auto ERP sent it, it was re-read, and the importer pick came back with the
    restored corrections only after the composites were joined - so the lines held the template's
    format. The importer suggestion is skipped for an Auto ERP job, but the rebuild must not be."""
    from app.api.v1.jobs import _suggest_importer_for_review
    from app.core import importer_suggest

    tenant, job, cf = _job_with_lines(db_session)
    job.auto_erp_submitted = True
    # The pick Auto ERP made earlier, restored by the re-read.
    db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                                 extracted_value="", corrected_value="ACME IMPORTS PRIVATE LIMITED"))
    db_session.commit()
    suggested = []
    monkeypatch.setattr(importer_suggest, "safe_suggest_importer", lambda db, j: suggested.append(j.id))

    _suggest_importer_for_review(db_session, job)

    assert suggested == []                       # Auto ERP's own picks are left alone
    assert [d for d, _ in _descriptions(db_session, job, cf)] == ["(CP-1) WIDGET", "GADGET", "(CP-3) BOLT"]


def _fake_auto_erp_picker(calls):
    """Stands in for auto_erp.fill_operator_defaults: fills ERP Consignee Name only when empty."""
    def fake(db, job, branch=None, items=None, unsure=None):
        calls.append(job.id)
        fv = (db.query(JobFieldValue)
              .filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == "ERP Consignee Name",
                      JobFieldValue.row_index.is_(None)).first())
        if fv is not None and (fv.value or "").strip():
            return []
        if fv is None:
            fv = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name="ERP Consignee Name")
            db.add(fv)
        fv.extracted_value = "ACME IMPORTS PRIVATE LIMITED"
        db.flush()
        return ["ERP Consignee Name = ACME IMPORTS PRIVATE LIMITED"]
    return fake


def test_a_re_read_empties_auto_erps_pick_and_it_is_picked_again(db_session, monkeypatch):
    """MAA/AI/38302: Auto ERP's importer pick is a READING, not a correction, so the re-read after
    the ERP entry left it empty - and the 93 lines bare. The pick is made again, the same way, and
    the lines take the importer's format."""
    from app.api.v1.jobs import _suggest_importer_for_review
    from app.core import auto_erp, importer_suggest

    tenant, job, cf = _job_with_lines(db_session)
    job.auto_erp_submitted = True
    db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                                 extracted_value=""))        # what the re-read left
    db_session.commit()
    picked, suggested = [], []
    monkeypatch.setattr(auto_erp, "fill_operator_defaults", _fake_auto_erp_picker(picked))
    monkeypatch.setattr(importer_suggest, "safe_suggest_importer", lambda db, j: suggested.append(j.id))

    _suggest_importer_for_review(db_session, job)

    assert picked == [job.id] and suggested == []
    assert [d for d, _ in _descriptions(db_session, job, cf)] == ["(CP-1) WIDGET", "GADGET", "(CP-3) BOLT"]


def test_a_job_auto_erp_did_not_send_still_gets_the_suggestion(db_session, monkeypatch):
    from app.api.v1.jobs import _suggest_importer_for_review
    from app.core import auto_erp, importer_suggest

    tenant, job, cf = _job_with_lines(db_session)
    picked, suggested = [], []
    monkeypatch.setattr(auto_erp, "fill_operator_defaults", _fake_auto_erp_picker(picked))
    monkeypatch.setattr(importer_suggest, "safe_suggest_importer", lambda db, j: suggested.append(j.id))

    _suggest_importer_for_review(db_session, job)

    assert picked == [] and suggested == [job.id]


def test_a_job_not_waiting_for_review_is_left_alone(db_session, monkeypatch):
    from app.api.v1.jobs import _suggest_importer_for_review
    from app.core import importer_suggest

    tenant, job, cf = _job_with_lines(db_session)
    job.status = "processing"
    db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                                 extracted_value="ACME IMPORTS PRIVATE LIMITED"))
    db_session.commit()
    monkeypatch.setattr(importer_suggest, "safe_suggest_importer", lambda db, j: None)

    _suggest_importer_for_review(db_session, job)

    assert [d for d, _ in _descriptions(db_session, job, cf)] == ["WIDGET", "GADGET", "BOLT"]
