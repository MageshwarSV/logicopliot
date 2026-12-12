"""No real waybill on the job: the waybill's fields are optional - shown and editable, not mandatory.

JOB-FDF01E (12 Dec 2026). The pre-alert mail carried no air waybill, so Cargora drew its own
one-page "AIR WAYBILL (PRE-ALERT)" (prealert_shipments.build_awb_pdf) - the HAWB number and the
mode, nothing else - and filed it in the Air Waybill slot. A filled slot reads as "the waybill is
here", so fifteen mandatory fields - gross weight, packages, ports, supplier, HAWB date,
destination, customs house - stood blank and mandatory, and the document could not be approved
for want of a waybill that does not exist. An empty slot never had this problem: a document that
is not there has no tab to approve.

The rule (the user's): a waybill or bill of lading that is NOT available makes its data optional,
still on the screen so whatever the operator knows can be typed and sent; one that IS available
makes it mandatory exactly as the template says. "Not available" = no file in any waybill slot
(template document type "BL": Air Waybill, Bill of lading), or only pages Cargora generated from
the pre-alert. Upload the carrier's waybill and the same fields are mandatory again - nothing is
stored, it is worked out every time the job is read.

The waybill's data is:
- every field marked on a waybill document;
- a computed field whose every source document is a waybill (HAWB Date, Shipment Country ...);
- a field looked up from keys that are all waybill data (Destination from Port of Entry, Customs
  House Code from Port of Entry + Transport Mode, Shipment Port Code from Shipment Country + City).
A field that also reads another document keeps its own setting.
"""
from __future__ import annotations

import functools
import os

WAYBILL_DOC_TYPE = "BL"


@functools.lru_cache(maxsize=4096)
def _generated(path: str, mtime: float) -> bool:
    from app.core.prealert_shipments import is_generated_awb

    return is_generated_awb(path)


def is_generated(path) -> bool:
    """A page Cargora drew from the pre-alert, not a carrier's waybill. Cached per file version:
    the job screen asks on every load."""
    try:
        return _generated(str(path), os.path.getmtime(path))
    except OSError:
        return False


def waybill_slots(documents) -> set[str]:
    """The template's waybill documents (ids)."""
    return {d.id for d in documents if (getattr(d, "doc_type", "") or "") == WAYBILL_DOC_TYPE}


def generated_name(job) -> str | None:
    """The file name the pre-alert waybill gets on this job (prealert_shipments.awb_filename),
    from the shipment the puller kept on it - None when the job came with no pre-alert row."""
    notes = job.attachment_notes if isinstance(getattr(job, "attachment_notes", None), dict) else {}
    shipment = notes.get("prealert_shipment")
    if not isinstance(shipment, dict) or not shipment.get("hawb"):
        return None
    from app.core.prealert_shipments import awb_filename

    return awb_filename(shipment)


def is_generated_doc(jd, name: str | None = None) -> bool:
    """This slot holds the page drawn from the pre-alert. Read off the PDF's own note; and, for
    the same page parked and put back - stored then as an IMAGE, with no text left to read the
    note off (JOB-FDF01E, 12 Dec 2026) - by the name the page was generated under. A carrier's
    PDF is always judged by its content, so a sender naming theirs the same way is never fooled."""
    path = jd.file_path
    if not path:
        return False
    if is_generated(path):
        return True
    return bool(name) and not str(path).lower().endswith(".pdf") and jd.original_name == name


def has_real_waybill(job_documents, slots: set[str], name: str | None = None) -> bool:
    return any(jd.template_document_id in slots and jd.file_path and not is_generated_doc(jd, name)
               for jd in job_documents)


def waybill_field_ids(documents, custom_fields) -> set[str]:
    """Ids of the marks and custom fields that are the waybill's data (see the module docstring)."""
    slots = waybill_slots(documents)
    marks = [m for d in documents if d.id in slots for m in (d.marks or [])]
    ids = {m.id for m in marks}
    labels = {m.label_name for m in marks}
    changed = True
    while changed:                      # a lookup keyed on a waybill-only computed field
        changed = False
        for c in custom_fields:
            if c.id in ids:
                continue
            keys = [k.strip() for k in (getattr(c, "lookup_key_label", None) or "").split(",") if k.strip()]
            sources = {s for s in (c.source_document_ids or []) if s}
            if (keys and all(k in labels for k in keys)) or (not keys and sources and sources <= slots):
                ids.add(c.id)
                labels.add(c.label_name)
                changed = True
    return ids


def optional_on_this_job(db, job, group, custom_fields=None) -> set[str]:
    """Ids of the fields that are optional on THIS job because it has no real waybill. Empty when
    it has one, or when its template has no waybill slot (exports)."""
    slots = waybill_slots(group.documents) if group is not None else set()
    if not slots:
        return set()
    from app.models.job import JobDocument

    if has_real_waybill(db.query(JobDocument).filter(JobDocument.job_id == job.id).all(), slots,
                        generated_name(job)):
        return set()
    if custom_fields is None:
        from app.models.custom_field import CustomField

        custom_fields = db.query(CustomField).filter(CustomField.group_id == group.id).all()
    return waybill_field_ids(group.documents, custom_fields)
