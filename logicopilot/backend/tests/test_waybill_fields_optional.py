"""No real waybill on the job -> the waybill's fields are optional, not mandatory; a real one makes
them mandatory again (app/core/waybill_fields.py). Found on JOB-FDF01E: the Air Waybill slot held
only the page Cargora draws from the pre-alert, and fifteen blank waybill fields blocked it."""
from types import SimpleNamespace as NS

import fitz

from app.api.v1.jobs import _build_detail, _unanswered_operator_fields
from app.core.prealert_shipments import build_awb_pdf
from app.core.waybill_fields import waybill_field_ids
from app.models.custom_field import CustomField
from app.models.field_mark import FieldMark
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def test_the_waybills_data_is_its_marks_its_only_source_fields_and_lookups_keyed_on_them():
    awb = NS(id="awb", doc_type="BL", marks=[NS(id="m-gross", label_name="Gross Wt"),
                                            NS(id="m-poe", label_name="port_of_entry")])
    inv = NS(id="inv", doc_type="Invoice", marks=[NS(id="m-invno", label_name="Invoice Number")])
    cfs = [
        NS(id="c-hawbdate", label_name="HBL Date", source_document_ids=["awb"], lookup_key_label=None),
        NS(id="c-country", label_name="Shipment Country", source_document_ids=["awb"], lookup_key_label=None),
        # keyed on a waybill-only computed field: found on the second pass
        NS(id="c-port", label_name="Shipment Port Code", source_document_ids=["awb"],
           lookup_key_label="Shipment Country"),
        NS(id="c-dest", label_name="Destination", source_document_ids=[], lookup_key_label="port_of_entry"),
        # reads the waybill AND another document: keeps its own setting
        NS(id="c-cont", label_name="Cont Type", source_document_ids=["awb", "inv"], lookup_key_label=None),
        # reads every document (no sources chosen): not the waybill's
        NS(id="c-any", label_name="Anything", source_document_ids=[], lookup_key_label=None),
        NS(id="c-mixkey", label_name="Customs House", source_document_ids=["awb", "inv"],
           lookup_key_label="port_of_entry,Invoice Number"),
    ]
    assert waybill_field_ids([awb, inv], cfs) == {"m-gross", "m-poe", "c-hawbdate", "c-country",
                                                  "c-port", "c-dest"}


def _real_waybill_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((50, 70), "AIR WAYBILL  Not Negotiable  Issued by DIMERCO")
    out = doc.tobytes()
    doc.close()
    return out


def _setup(db_session, tenant, tmp_path, waybill: str):
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(group)
    db_session.commit()
    awb = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Air Waybill", doc_type="BL",
                           is_required=False)
    inv = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice", doc_type="Invoice")
    db_session.add_all([awb, inv])
    db_session.commit()
    box = dict(page_number=1, x=0.1, y=0.1, width=0.1, height=0.1, ask_operator_required=True)
    gross = FieldMark(tenant_id=tenant.id, document_id=awb.id, label_name="Gross Wt", **box)
    poe = FieldMark(tenant_id=tenant.id, document_id=awb.id, label_name="port_of_entry", **box)
    invno = FieldMark(tenant_id=tenant.id, document_id=inv.id, label_name="Invoice Number", **box)
    hawb_date = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="HBL Date", kind="ai",
                            source_document_ids=[awb.id], ask_operator_required=True)
    dest = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="Destination", kind="hardcoded",
                       lookup_key_label="port_of_entry", ask_operator=True, ask_operator_required=True)
    db_session.add_all([gross, poe, invno, hawb_date, dest])
    db_session.commit()

    job = Job(tenant_id=tenant.id, group_id=group.id, reference=f"JOB-NOAWB-{waybill}", status="extracted",
              attachment_notes={"prealert_shipment": {"hawb": "DIM017689165"}})
    db_session.add(job)
    db_session.commit()
    path, name = None, None
    if waybill in ("generated", "real"):
        path = tmp_path / "awb.pdf"
        path.write_bytes(build_awb_pdf({"hawb": "DIM017689165"}) if waybill == "generated" else _real_waybill_pdf())
        name = "AWB_DIM017689165.pdf" if waybill == "generated" else "PENA2609981 HAWB.pdf"
    elif waybill in ("parked", "real image"):
        # parked and put back: the page is stored as an image, its text gone, its name kept
        path = tmp_path / "original.png"
        path.write_bytes(bytes([0x89]) + b'PNG fake image')
        name = "AWB_DIM017689165.pdf" if waybill == "parked" else "carrier scan.pdf"
    jd_awb = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=awb.id,
                         file_path=str(path) if path else None, page_count=1 if path else 0,
                         original_name=name)
    jd_inv = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=inv.id,
                         file_path=str(tmp_path / "inv.pdf"), page_count=1)
    db_session.add_all([jd_awb, jd_inv])
    db_session.commit()
    for mark, jd in ((gross, jd_awb), (poe, jd_awb), (invno, jd_inv)):
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, mark_id=mark.id,
                                     template_document_id=mark.document_id, job_document_id=jd.id,
                                     label_name=mark.label_name, extracted_value=""))
    for cf in (hawb_date, dest):
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, custom_field_id=cf.id,
                                     label_name=cf.label_name, extracted_value=""))
    db_session.commit()
    return job


def _flags(db_session, job):
    """What the job screen is told about each field - the same builder GET /jobs/{id} returns."""
    out = _build_detail(db_session, job)
    return {f.label_name: (f.mandatory, f.ask_operator_required) for f in out.field_values}


def test_only_the_page_drawn_from_the_pre_alert_makes_the_waybill_fields_optional(db_session, tmp_path):
    job = _setup(db_session, make_tenant(db_session), tmp_path, "generated")
    flags = _flags(db_session, job)
    for label in ("Gross Wt", "port_of_entry", "HBL Date", "Destination"):
        assert flags[label] == (False, False), label
    assert flags["Invoice Number"][0] is True          # the invoice is untouched
    assert "Destination" not in _unanswered_operator_fields(db_session, job)


def test_the_same_page_parked_and_put_back_as_an_image_is_still_no_waybill(db_session, tmp_path):
    job = _setup(db_session, make_tenant(db_session), tmp_path, "parked")
    assert _flags(db_session, job)["Gross Wt"] == (False, False)


def test_no_waybill_at_all_is_the_same(db_session, tmp_path):
    job = _setup(db_session, make_tenant(db_session), tmp_path, "none")
    assert _flags(db_session, job)["HBL Date"] == (False, False)


def test_a_real_waybill_makes_them_mandatory(db_session, tmp_path):
    for kind in ("real", "real image"):
        job = _setup(db_session, make_tenant(db_session, name=f"T {kind}"), tmp_path, kind)
        flags = _flags(db_session, job)
        for label in ("Gross Wt", "port_of_entry", "HBL Date"):
            assert flags[label][0] is True, (kind, label)
        assert flags["Destination"] == (True, True), kind
        assert "Destination" in _unanswered_operator_fields(db_session, job), kind
