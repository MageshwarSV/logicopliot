"""Air Import: freight and misc charges only from a freight certificate, never from the air waybill.

4S (25 Dec 2026, asked several times): the rate printed on an air waybill is not the freight to declare. The
charges are taken only when a certificate came as a document of its own, or as a page of its own inside one
file. With only an air waybill the four boxes stay empty: Freight Amount, its currency, Misc Charge Amount,
its currency.

Why a rule here: a carrier's document is allowed to fill the Freight Certificate slot when nothing else does
(see freight_source.py), which stays right for a bill of lading. Set per template
(TemplateGroup.charges_need_certificate, on for 4S's Air Import by migration awbcharges02; there is no screen
switch, on purpose) and only for Air Import.

What is an air waybill page: the IATA form's own printed box names. Measured on 4S's last 30 days (520 air
documents): certificates carry 0-1 of them, waybills 7-10.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from app.core.freight_source import CARRIER_DOC_TYPE, _is_freight_slot
from app.core.incoterm_charges import (FREIGHT_CURRENCY_LABELS, FREIGHT_LABELS, MISC_CURRENCY_LABELS,
                                       MISC_LABELS)

logger = logging.getLogger(__name__)

_FORM_WORDS = tuple(re.compile(p) for p in (
    r"nature and quantity", r"handling information", r"airport of departure", r"airport of destination",
    r"declared value for carriage", r"rate ?class|chargeable weight", r"shipper'?s? (name|certif)",
    r"issuing carrier", r"accounting information", r"not negotiable"))
WAYBILL_AT = 5


def is_waybill_page(text: str | None) -> bool:
    body = " ".join(str(text or "").split()).lower().replace("’", "'")
    return sum(bool(p.search(body)) for p in _FORM_WORDS) >= WAYBILL_AT


def _pages(jd) -> list[str]:
    data = jd.extracted_json if isinstance(jd.extracted_json, dict) else {}
    pages = data.get("pages")
    if isinstance(pages, list) and pages:
        return [str(p.get("text") or "") if isinstance(p, dict) else str(p or "") for p in pages]
    return [str(data.get("text") or "")]


def _from_waybill(pages: list[str], found_page, also_in_waybill_slot: bool) -> bool:
    """Was a value of this freight-slot document read from an air waybill?"""
    marks = [is_waybill_page(p) for p in pages]
    if not any(p.strip() for p in pages):
        return also_in_waybill_slot                 # nothing readable: the same file is the waybill
    if not any(marks):
        return False
    if not any(p.strip() and not m for p, m in zip(pages, marks)):
        return True                                 # nothing but waybill pages
    return bool(found_page and 1 <= found_page <= len(marks) and marks[found_page - 1])


def rule_on(group) -> bool:
    return bool(group is not None and getattr(group, "charges_need_certificate", False)
                and " ".join(str(getattr(group, "mode", "") or "").replace("_", " ").split()).upper() == "AIR IMPORT")


def clear_waybill_charges(db: Session, job) -> list[str]:
    """Empty the charges read from an air waybill. Labels emptied, for the log. Does not commit.
    A value a person typed is theirs and stays; a completed job is the record of what was filed."""
    from app.models.job import JobDocument, JobFieldValue
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    if job is None or job.status == "completed" or not rule_on(db.get(TemplateGroup, job.group_id)):
        return []
    docs = (db.query(JobDocument, TemplateDocument)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id).all())
    is_carrier = lambda td: (td.doc_type or "").strip().upper() == CARRIER_DOC_TYPE       # noqa: E731
    waybill_files = {(jd.original_name or "").strip().lower() for jd, td in docs if is_carrier(td)} - {""}
    freight = {jd.id: (_pages(jd), (jd.original_name or "").strip().lower() in waybill_files)
               for jd, td in docs if _is_freight_slot(td.name, td.doc_type)}
    carrier_ids = {jd.id for jd, td in docs if is_carrier(td)}

    fvs = (db.query(JobFieldValue)
           .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all())
    has = lambda fv: bool((fv.corrected_value or fv.extracted_value or "").strip())       # noqa: E731
    emptied: list[str] = []

    def drop(fv) -> None:
        if (fv.corrected_value or "").strip() or not (fv.extracted_value or "").strip():
            return
        fv.extracted_value = ""
        fv.corrected_value = None
        emptied.append(fv.label_name)

    for amounts, currencies in ((FREIGHT_LABELS, FREIGHT_CURRENCY_LABELS), (MISC_LABELS, MISC_CURRENCY_LABELS)):
        mine = [fv for fv in fvs if (fv.label_name or "").strip().lower() in amounts]
        money = [fv for fv in fvs if (fv.label_name or "").strip().lower() in currencies]
        for fv in mine + money:
            if fv.job_document_id in carrier_ids:
                drop(fv)
            elif fv.job_document_id in freight:
                pages, shared = freight[fv.job_document_id]
                if _from_waybill(pages, fv.found_page, shared):
                    drop(fv)
        if not any(has(fv) for fv in mine):         # no amount left: its currency goes with it
            for fv in money:
                drop(fv)
    if emptied:
        logger.info("job %s: %s emptied - read from the air waybill, no freight certificate",
                    job.reference, ", ".join(sorted(set(emptied))))
    return emptied
