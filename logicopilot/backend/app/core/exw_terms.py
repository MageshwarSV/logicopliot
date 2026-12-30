"""Two papers of one import invoice, one printing EXW: the terms are FOB (RD-0010, 30 Dec 2026).

MAA/AI/39200: the supplier's invoice says EXW (declared as FOB), the courier's own invoice of the same goods
"Delivered at Place" (declared as CIF). Both are in one invoice set, and which of the two reached the ERP was
chance. 4S filed FOB; their rule: a document that says EXW is FOB. Nothing else changes: two papers that differ
without EXW on either stay as they were read (a DAP pack is filed as CIF).

The Terms of Invoice box holds FOB for EXW, FCA and FOB alike, so the printed word is looked for: in the
document's own text, or - a scan has none - by asking for it on the page picture. Only asked on such a pair:
34 invoices of about 3,900 in December. A value typed by a person is never changed.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.incoterm_charges import TOI_LABELS

logger = logging.getLogger(__name__)

SOURCE = "exw_terms"
_EXW = re.compile(r"\bEXW\b|\bEX\s*[-.]?\s*WORKS?\b", re.I)
_ENOUGH_TEXT = 50               # characters; fewer = a scan
_SPEC = {"label": "Printed delivery term", "variations": [], "description": "", "example": "", "anchor_text": "",
         "format_hint": "",
         "prompt": "The delivery term (Incoterm) exactly as it is printed on this page, for example EXW, Ex Works, "
                   "FCA, FOB, CIF, DAP, Delivered at Place. Copy it, never translate it into another term. "
                   "Empty when the page prints none."}


def says_exw(text: str | None) -> bool:
    return bool(_EXW.search(text or ""))


def settle(papers: list[tuple[str, str]], prints_exw) -> list[str]:
    """`papers` = (document id, FOB / CIF / C&F) of one invoice. The ids that take FOB from the paper printing EXW."""
    terms = {t for _, t in papers}
    if "FOB" not in terms or len(terms) < 2:
        return []
    if not any(prints_exw(d) for d, t in papers if t == "FOB"):
        return []
    return [d for d, t in papers if t != "FOB"]


def _prints_exw(db: Session, doc_id: str, folder: Path, tenant_id: str | None) -> bool:
    from app.core.config import get_settings
    from app.core.extraction import extract_document_fields_from_images
    from app.models.job import JobDocument

    doc = db.get(JobDocument, doc_id)
    data = doc.extracted_json if doc is not None and isinstance(doc.extracted_json, dict) else {}
    text = str(data.get("text") or "")
    if len(text.strip()) >= _ENOUGH_TEXT:
        return says_exw(text)
    pages = [p for p in (folder / "pages" / f"page_{n}.png" for n in (1, 2, 3)) if p.exists()]
    if not pages:
        return False
    got = extract_document_fields_from_images(pages, [_SPEC], model=get_settings().vision_engine_model,
                                              tenant_id=tenant_id) or {}
    return says_exw(got.get(_SPEC["label"]))


def apply(db: Session, job, doc_dir) -> int:
    """Put FOB in the other papers' box where one paper of the same invoice prints EXW. Does not commit.
    `doc_dir(document id)` = its folder. Never stops a read."""
    from app.models.job import JobFieldValue
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    try:
        group = db.get(TemplateGroup, job.group_id) if job.group_id else None
        if job.status == "completed" or group is None or not (group.mode or "").strip().lower().endswith("import"):
            return 0
        invoices = {t.id for t in db.query(TemplateDocument).filter(TemplateDocument.group_id == group.id).all()
                    if (t.doc_type or "").strip().lower() == "invoice"}
        by_set: dict[int, list] = {}
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all():
            if (fv.label_name or "").strip().lower() in TOI_LABELS and fv.set_index and fv.job_document_id \
                    and fv.template_document_id in invoices and (fv.value or "").strip():
                by_set.setdefault(fv.set_index, []).append(fv)
        changed = 0
        for s, fvs in by_set.items():
            if any((fv.corrected_value or "").strip() for fv in fvs):
                continue
            losers = settle([(fv.job_document_id, fv.value.strip().upper()) for fv in fvs],
                            lambda d: _prints_exw(db, d, Path(doc_dir(d)), job.tenant_id))
            for fv in fvs:
                if fv.job_document_id in losers:
                    was, fv.extracted_value = fv.value, "FOB"
                    fv.value_source, fv.source_note = SOURCE, f"another paper of this invoice says EXW = FOB (this one: {was})"
                    changed += 1
            if losers:
                logger.info("job %s: invoice %s is FOB - one of its papers says EXW", job.reference, s)
        return changed
    except Exception:  # noqa: BLE001 - the terms stay as read
        logger.warning("job %s: EXW check failed", getattr(job, "reference", ""), exc_info=True)
        return 0
