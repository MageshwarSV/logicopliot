"""Which bill the entry takes the house bill number from, when an import job holds two.

A shipment that a forwarder sends on another carrier's bill arrives with both papers: the house bill,
made out to the importer, and the carrier's own bill, made out to the forwarder's office here. Both are
"a bill of lading", so both sit in that slot and both answer "HBL No". The ERP column is pinned to the slot
(from_document), not to a file, so the winner was entry_values_and_rows' last tie-break, `fv.id` - a random
UUID. JOB-5A3E96 (30 Dec 2026, SEG Automotive) was about to be entered under 83783599, the shipping line's
bill to Scan Global India, instead of SHAS039744.

The papers settle it: the house bill names the importer, the carrier's bill does not. Over 45 days of
Sea and Air Import, 65 jobs held bills of different numbers. On 52 exactly that split them, and wherever the
freight certificate printed the house number too, it was the number on the bill naming the importer.

So: when at least one bill of the job names the importer (the job's ERP Consignee Name), a bill that does not
name it gives no bill number, bill date or supplier - its shipper is the forwarder's office abroad, which went
into the ERP as the manufacturer. A bill with no text to read (a scan) is one of those: on all of them the
readable copy was the same bill with its number read right, or the real house bill.

Decided per label, and only where the importer's bill answers it. A value a person typed is never dropped, and
several bills that all name the importer (a consolidated shipment) are left as they are. Nothing is written.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

LABELS = {"hbl no", "hbl number", "hawb no", "hawb number", "hbl date",
          "supplier name", "supplier address", "supplier city", "supplier country"}
_BILL_TYPE = "BL"
_PARTY = "ERP Consignee Name"
# Enough of the name to be the company, short of the ending a paper spells its own way (PVT LTD, (I), LIMITED).
_NAME_CHARS, _NAME_MIN = 12, 6


def _plain(text: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _label(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def page_texts(jd) -> list[str]:
    """The text of each page of a job document, as kept at extraction."""
    data = jd.extracted_json if isinstance(jd.extracted_json, dict) else {}
    return [p if isinstance(p, str) else str((p or {}).get("text") or "") for p in (data.get("pages") or [])]


def carrier_bill_value_ids(db, job, job_fvs) -> set[str]:
    """Ids of the readings the entry must ignore: those of a bill that does not name the importer, beside one
    that does and that answers the same field."""
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    party = next((_plain(fv.value) for fv in job_fvs if fv.label_name == _PARTY and fv.row_index is None
                  and (fv.value or "").strip()), "")[:_NAME_CHARS]
    if len(party) < _NAME_MIN:
        return set()
    bills = (db.query(JobDocument).join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
             .filter(JobDocument.job_id == job.id, TemplateDocument.doc_type == _BILL_TYPE).all())
    if len(bills) < 2:
        return set()
    house = {jd.id for jd in bills if party in _plain(" ".join(page_texts(jd)))}
    others = {jd.id for jd in bills} - house
    if not house or not others:
        return set()

    read = [fv for fv in job_fvs if fv.row_index is None and _label(fv.label_name) in LABELS]
    answered = {_label(fv.label_name) for fv in read if fv.job_document_id in house and (fv.value or "").strip()}
    ignored = {fv.id for fv in read if fv.job_document_id in others and _label(fv.label_name) in answered
               and not (fv.corrected_value or "").strip()}
    if ignored:
        logger.info("job %s: %d value(s) of a carrier's bill ignored - it is not made out to the importer, and the "
                    "house bill on the job is", getattr(job, "reference", job.id), len(ignored))
    return ignored
