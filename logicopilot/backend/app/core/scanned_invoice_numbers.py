"""Invoice numbers off the page IMAGES, for a scanned PDF holding several invoices.

A combined PDF (several invoices back to back) is split wherever the invoice number printed on
its pages changes - doc_sets.split_claim_pages_by_invoice_number, which reads each page's TEXT.
Production reads PDFs with OCR_ENGINE=pdftext: the PDF's own text layer, no OCR. A scanned PDF
has none, so every page came back empty, no number was found, and all its invoices stayed ONE
document. MAA/AI/37327/26-27 (production, 2026-12-09): six Vishay invoices, one a page, were
read as one invoice and went to the ERP that way - the same supplier's "Comm. Inv." label the
split already knows, never seen because there was no text to see it in.

fill_scanned_page_texts asks the vision model - the one that reads these pages for extraction
anyway - for the number each page prints, ONLY when every page of the claim is blank, and hands
it back as that page's text, "Invoice No: <number>". The split, the grouping by number and
everything after them then work exactly as they do on a PDF with text. A PDF with text is never
touched; one number (or none) found, or any failure, leaves the pages as they were.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from app.core import doc_sets

logger = logging.getLogger(__name__)

# One vision call per page: a scanned file longer than this is left as it is.
MAX_PAGES = 60
# Characters a reading of a scan confuses with one another, each mapped to one stand-in. Digits
# map to themselves, so two all-digit numbers are only ever "the same" when they are.
_LOOKALIKE = str.maketrans({"I": "1", "J": "1", "L": "1", "O": "0", "Q": "0", "D": "0",
                            "S": "5", "B": "8", "R": "8", "Z": "2", "G": "6"})
_LABEL = "Invoice Number"
_PROMPT = (
    "Return the number of THIS commercial invoice as printed on this page - the value under or "
    "beside \"Invoice No\", \"Invoice Number\", \"Commercial Invoice No\" or \"Comm. Inv.\" (Vishay "
    "prints it under \"Comm. Inv. / Delivery Note\"). On a packing list: the invoice number it "
    "names, else its delivery number. Never a purchase order, sales order, billing reference, "
    "waybill, customer or tax number, and never a date. Return only the number exactly as printed, "
    "or an empty string when this page prints none (a terms and conditions page, a continuation "
    "page)."
)


def _read_number(image: Path, tenant_id: str | None) -> str | None:
    from app.core.config import get_settings
    from app.core.extraction import extract_document_fields_from_images

    got = extract_document_fields_from_images(
        [image], [{"label": _LABEL, "prompt": _PROMPT, "variations": []}],
        model=get_settings().vision_engine_model, tenant_id=tenant_id)
    value = str((got or {}).get(_LABEL) or "").strip()
    return value if doc_sets.looks_like_invoice_number(value) else None


def fill_scanned_page_texts(doc_type: str | None, page_texts: dict[int, str],
                            page_images: dict[int, Path | str], tenant_id: str | None = None,
                            reader: Callable[[Path], str | None] | None = None) -> dict[int, str]:
    """`page_texts` with "Invoice No: <number>" for each page of a blank (scanned) multi-page
    Invoice / Packing List claim, read off `page_images` (page -> image). Returns `page_texts`
    itself - unchanged - whenever there is nothing to do or nothing to split by."""
    if (doc_type not in doc_sets.GROUPABLE_DOC_TYPES or not 2 <= len(page_texts) <= MAX_PAGES
            or any((t or "").strip() for t in page_texts.values())):
        return page_texts
    images = {p: Path(page_images[p]) for p in sorted(page_texts)
              if page_images.get(p) and Path(page_images[p]).exists()}
    if len(images) < 2:
        return page_texts
    read = reader or (lambda path: _read_number(path, tenant_id))
    try:
        with ThreadPoolExecutor(max_workers=min(6, len(images))) as pool:
            numbers = dict(zip(images, pool.map(read, images.values())))
    except Exception:  # noqa: BLE001 - never a reason to lose a document: it stays whole
        logger.warning("could not read invoice numbers off %d scanned page(s)", len(images), exc_info=True)
        return page_texts
    # A reading that differs from an earlier page's only in look-alike characters is that same
    # number misread: Christie's one 4-page invoice "3144318 RI" came back "3144318-B1" on two of
    # its pages (BLR/AI/4285/26-27), Pegasus' "IV6122445A" once as "JV6122445A" (MAA/AI/37168).
    # Two numbers made only of digits are never merged - 6819953336 and 6819953337 are two
    # Vishay invoices.
    keys: dict[int, str] = {}
    first_by_shape: dict[str, str] = {}
    for p in sorted(numbers):
        if numbers[p]:
            key = doc_sets.normalise_key(numbers[p])
            keys[p] = first_by_shape.setdefault(key.translate(_LOOKALIKE), key)
    if len(set(keys.values())) < 2:
        return page_texts
    logger.info("scanned %s pages without text: invoice numbers read off the page images %s",
                doc_type, {p: numbers[p] for p in sorted(numbers)})
    return {p: (f"Invoice No: {keys[p]}" if p in keys else page_texts[p]) for p in page_texts}
