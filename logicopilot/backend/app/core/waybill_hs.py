"""The HS code and goods wording printed on a job's bill of lading / air waybill (29 Dec 2026).

JOB-D80F4A: 19 lines of phone protective film, no HS code on the invoice, names like "HSG MASK" and
"BTY +ACH SUB CYCLONE PF". The tariff AI took them for phone parts and a battery, while the house
bill said "SELF-ADHESIVE PROTECTIVE FILM HS:3919909090".

It is a hint for the AI, never a value put on every line: measured on 30 days, a waybill often
prints one code for a mixed shipment (valves, screws and labels under one HS), so each line is
still judged by its own words."""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_CODE = r"\d{4}[ .]?\d{2}(?:[ .]?\d{2}){0,2}"
_PRINTED = re.compile(r"\bH\.?\s?S\.?(?:\s?N)?\.?(?:\s*(?:CODE|NO|NUMBER)S?)?\.?\s*[:#\-.]*\s*"
                      rf"({_CODE}(?:\s*[,/;&]\s*{_CODE})*)(?!\d)", re.I)
MAX_CODES = 6
_BEFORE = 90


def printed(text: str | None) -> list[tuple[str, str]]:
    """[(HS digits, the words printed just before it)] - each code once, in order."""
    flat = " ".join((text or "").split())
    out: list[tuple[str, str]] = []
    for m in _PRINTED.finditer(flat):
        words = flat[max(0, m.start() - _BEFORE):m.start()]
        words = words.split(" ", 1)[-1] if m.start() > _BEFORE else words
        for part in re.split(r"[,/;&]", m.group(1)):
            digits = re.sub(r"\D", "", part)
            if len(digits) in (6, 8, 10) and digits not in {d for d, _w in out}:
                out.append((digits, words.strip()))
    return out[:MAX_CODES]


def of_job(db: Session, job) -> list[tuple[str, str]]:
    """The codes on the job's waybill PDFs that carry their own text. A scan gives nothing. Never raises."""
    import fitz

    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    out: list[tuple[str, str]] = []
    try:
        paths = [p for (p,) in db.query(JobDocument.file_path)
                 .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
                 .filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None),
                         TemplateDocument.doc_type == "BL").all()]
        for path in paths:
            if not path.lower().endswith(".pdf"):
                continue
            with fitz.open(path) as pdf:
                text = "\n".join(page.get_text() for page in pdf)
            out += [(d, w) for d, w in printed(text) if d not in {x for x, _w in out}]
    except Exception:  # noqa: BLE001 - only a hint: the job goes on without it
        logger.exception("job %s: could not look for an HS code on the waybill", getattr(job, "reference", None))
    return out[:MAX_CODES]
