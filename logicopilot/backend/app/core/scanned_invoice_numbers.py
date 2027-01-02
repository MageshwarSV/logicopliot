"""Invoice numbers off the page IMAGES, for a PDF holding several invoices.

A combined PDF (several invoices back to back) is split wherever the invoice number printed on
its pages changes - doc_sets.split_claim_pages_by_invoice_number, which reads each page's TEXT.
Production reads PDFs with OCR_ENGINE=pdftext: the PDF's own text layer, no OCR. A scanned PDF
has none, so every page came back empty, no number was found, and all its invoices stayed ONE
document. MAA/AI/37327/26-27 (production, 2026-12-09): six Vishay invoices, one a page, were
read as one invoice and went to the ERP that way - the same supplier's "Comm. Inv." label the
split already knows, never seen because there was no text to see it in.

fill_scanned_page_texts asks the vision model - the one that reads these pages for extraction
anyway - for the number each page prints, and hands it back as that page's text,
"Invoice No: <number>". The split, the grouping by number and everything after them then work
exactly as they do on a PDF with text.

It runs whenever the TEXT yields no invoice number at all - a blank scan, or a page whose
label nobody has taught us. Flex and Altera head theirs "CI NO": MAA/AI/37725's three
invoices each had 2,158 characters of good text and still read as ONE invoice, which went to
the ERP carrying all three invoices' goods (12 Dec 2026, raised by the customer). A document
whose text already names a number is never touched and costs nothing. One number (or none)
read off the images, or any failure, leaves the pages exactly as they were.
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
    "Return the number of THIS commercial invoice as printed on this page - whatever the page heads "
    "it with (\"Invoice No\", \"Invoice Number\", \"Commercial Invoice No\", \"CI No\", \"Comm. Inv.\" - "
    "Vishay prints it under \"Comm. Inv. / Delivery Note\") and wherever it stands, also with no "
    "heading at all when it is clearly the number that identifies this document. Judge by what each "
    "value means, not by which one is nearest to the heading. On a packing list: the invoice number it "
    "names, else the number that identifies this packing list or its shipment (packing list / packing "
    "slip / packing no, shipping ref, consignment, delivery number). On an invoice that "
    "heads no number as its invoice number: the number that identifies this document the same way. "
    "Never a purchase order, sales order, billing reference, shipment id, waybill, customer or tax number, never a "
    "plant, vendor, order type or item code, and never a date. Read every digit; return only the number "
    "exactly as printed, or an empty string when this page prints none (a terms and conditions page, a "
    "continuation page)."
)


#: Written beside a page picture by classification, which already looked at that picture and
#: already returns JSON - see doc_sets.PAGE_INVOICE_NUMBER_QUESTION. Read back here, so the
#: split costs no call of its own. Same shape as page_turn's own sidecar, for the same reason.
SIDECAR_SUFFIX = ".invoiceno.txt"


def _sidecar(image_path: Path) -> Path:
    return image_path.with_name(image_path.name + SIDECAR_SUFFIX)


def remember(image_path: Path, number) -> None:
    """Keep what classification read off this page. Never raises - a page whose number cannot
    be kept is simply asked about again later, which is what used to happen every time."""
    try:
        value = str(number or "").strip()[:40]
        side = _sidecar(Path(image_path))
        if value:
            side.write_text(value, encoding="utf-8")
        elif side.exists():
            side.unlink()
    except Exception:  # noqa: BLE001
        logger.debug("could not keep the invoice number beside %s", image_path, exc_info=True)


def recall(image_path: Path) -> str | None:
    """What classification read off this page, or None. Never raises."""
    try:
        side = _sidecar(Path(image_path))
        if side.exists():
            return (side.read_text(encoding="utf-8").strip() or None)
    except Exception:  # noqa: BLE001
        pass
    return None


def _read_number(image: Path, tenant_id: str | None) -> str | None:
    from app.core.config import get_settings
    from app.core.extraction import extract_document_fields_from_images

    got = extract_document_fields_from_images(
        [image], [{"label": _LABEL, "prompt": _PROMPT, "variations": []}],
        model=get_settings().vision_engine_model, tenant_id=tenant_id)
    value = str((got or {}).get(_LABEL) or "").strip()
    return value if doc_sets.looks_like_invoice_number(value) else None


def _one_key_per_number(numbers: dict[int, str | None]) -> dict[int, str]:
    """Page -> number key, a reading that differs from an earlier page's only in look-alike
    characters taken as that same number misread: Christie's one 4-page invoice "3144318 RI" came
    back "3144318-B1" on two of its pages (BLR/AI/4285/26-27), Pegasus' "IV6122445A" once as
    "JV6122445A" (MAA/AI/37168). Two numbers made only of digits are never merged - 6819953336
    and 6819953337 are two Vishay invoices."""
    keys: dict[int, str] = {}
    first_by_shape: dict[str, str] = {}
    for p in sorted(numbers):
        if numbers[p]:
            key = doc_sets.normalise_key(numbers[p])
            keys[p] = first_by_shape.setdefault(key.translate(_LOOKALIKE), key)
    return keys


#: Fewer characters than this is a scan with a stray mark, not a page whose text can check anything.
_MIN_TEXT = 40


def _as_printed(value: str | None, text: str | None) -> str | None:
    """The AI's number when it can be believed: printed on the page (or one misread character away
    from a word that is), or on a scan, where there is nothing to check it against. Else None."""
    if not value or not doc_sets.looks_like_invoice_number(value):
        return None
    text = text or ""
    if len(text.strip()) < _MIN_TEXT:
        return value
    value = doc_sets.corrected_invoice_number(value, text)
    return value if doc_sets.normalise_key(value) in doc_sets.normalise_key(text) else None


def _misread(a: str, b: str) -> bool:
    """Up to two characters apart (wrong, missing or extra): a scan misread as often as the next
    invoice of the series."""
    a, b = doc_sets.normalise_key(a), doc_sets.normalise_key(b)
    if a == b or min(len(a), len(b)) < doc_sets.MIN_CONFUSABLE_LEN or abs(len(a) - len(b)) > 2:
        return False
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        left = row[:]
        row[0] = i
        for j, y in enumerate(b, 1):
            row[j] = min(left[j] + 1, row[j - 1] + 1, left[j - 1] + (x != y))
    return row[-1] <= 2


def _ask_about_doubts(numbers: dict[int, str], page_texts: dict[int, str], images: dict[int, Path],
                      again: Callable[[Path], str | None]) -> None:
    """Put the question once more, for the doubtful pages only, and correct `numbers`:

    - a page left without a number that does not print another page's number either. The AI names a
      number on one page and leaves the same form's next page empty (Flex MAA/AI/38809: six invoices,
      three numbers), and the pages were kept as one invoice. Once other pages have numbers, the
      second answer counts only when it is built like one of them: on a page with no invoice number
      the AI, asked twice, offers a part lot or a waybill;
    - two scanned pages in a row whose numbers are nearly the same: Betech's one invoice came back
      9062595 and 90625895. Merged only when the second look says so - the next invoice of a series
      reads the same again and stays apart."""
    key = doc_sets.normalise_key

    def blank(p: int) -> bool:
        return len((page_texts.get(p) or "").strip()) < _MIN_TEXT

    known = {key(n) for n in numbers.values()}
    shapes = {doc_sets._shape(n) for n in known}
    known = {n for n in known if len(n) >= doc_sets.MIN_CONFUSABLE_LEN}
    empty = [p for p in images if p not in numbers and not any(n in key(page_texts.get(p)) for n in known)]
    read_on = sorted(numbers)
    pairs = [(a, b) for a, b in zip(read_on, read_on[1:])
             if blank(a) and blank(b) and _misread(numbers[a], numbers[b])]
    asked = sorted(set(empty) | {p for pair in pairs for p in pair})
    if not asked:
        return
    with ThreadPoolExecutor(max_workers=6) as pool:
        second = dict(zip(asked, pool.map(again, [images[p] for p in asked])))
    for p in empty:
        value = _as_printed(second[p], page_texts.get(p))
        if value and (not shapes or doc_sets._shape(key(value)) in shapes):
            numbers[p] = value
    for a, b in pairs:
        if not second[a] or not second[b]:
            continue
        if key(second[b]) in (key(numbers[a]), key(second[a])):
            numbers[b] = numbers[a]
        elif key(second[a]) == key(numbers[b]):
            numbers[a] = numbers[b]


#: The last characters that count one invoice after the other: 00346898-001, -002, ...
_SERIES_TAIL = 3
_SERIES_STEM = 5


def _next_in_series(numbers: dict[int, str], page_texts: dict[int, str]) -> None:
    """A page the AI left empty that prints one number of the same series as another page's (the same
    but for its last characters), and not that page's own, has that number. Flex heads its invoice
    number "DN #": the AI gave 00346898-002 and -003 and left the pages of -001 and -004 empty."""
    key = doc_sets.normalise_key
    known = {key(n) for n in numbers.values()}
    stems = {(k[:-_SERIES_TAIL], len(k)) for k in known if len(k) >= _SERIES_STEM + _SERIES_TAIL}
    if not stems:
        return
    for p, text in page_texts.items():
        if p in numbers:
            continue
        words = {key(w) for w in doc_sets._WORD_ON_PAGE.findall(text or "")}
        found = {w for w in words if (w[:-_SERIES_TAIL], len(w)) in stems}
        if len(found) == 1 and not any(k in key(text) for k in known):
            numbers[p] = found.pop()


def _without_shared(numbers: dict[int, str], page_texts: dict[int, str]) -> dict[int, str]:
    """`numbers` without a value that every page of the file prints while another page has a number
    of a different build: that value names the whole shipment, not one document (Flex prints the
    shipment id FCS261211016 on each of six invoices)."""
    texts = [doc_sets.normalise_key(t) for t in page_texts.values()]
    keys = {doc_sets.normalise_key(n) for n in numbers.values()}
    shared = {k for k in keys if all(k in t for t in texts)
              and any(doc_sets._shape(k) != doc_sets._shape(other) for other in keys)}
    return {p: n for p, n in numbers.items() if doc_sets.normalise_key(n) not in shared}


def ai_page_numbers(doc_type: str | None, page_texts: dict[int, str],
                    page_images: dict[int, Path | str], tenant_id: str | None = None,
                    ask: bool = False,
                    reader: Callable[[Path], str | None] | None = None) -> dict[int, str] | None:
    """Page -> invoice number as the AI read it off the page's picture, or None: nothing was read,
    and the caller goes on as before (fill_scanned_page_texts, then the text and layout rules).

    The AI looks at the whole page and knows what each value means; the text rules only know where
    a value stands. WT Microelectronics prints "INVOICE NO: 95160507" with "PLANT: HB12" right under
    it: the rules took HB12 on all twelve pages, and twelve invoices went to the ERP as one
    (MAA/AI/40142/26-27, 2 Jan 2027). Classification had read every page's number already; its
    answer was asked for only when the text had none.

    The text still CHECKS it: on a page with text, a number that is not printed there is put right
    when it is one misread character away, else the AI is asked once more, and if that is not
    printed either the page counts as having none.

    `ask`: put the question to the AI for pages classification never saw (a PDF put straight into
    a slot). Without it only the answers already kept are used, at no cost."""
    if (doc_type not in doc_sets.GROUPABLE_DOC_TYPES
            or not 1 <= len(page_texts) <= MAX_PAGES):
        return None
    images = {p: Path(page_images[p]) for p in sorted(page_texts) if page_images.get(p)}

    def read_one(path: Path) -> str | None:
        return recall(path) or (_read_number(path, tenant_id) if ask and path.exists() else None)

    def again(path: Path) -> str | None:
        return _read_number(path, tenant_id) if reader is None and path.exists() else None

    from app.core.kept_answers import in_this_context

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            read = dict(zip(images, pool.map(in_this_context(reader or read_one), images.values())))
        numbers: dict[int, str | None] = {}
        for p, value in read.items():
            value = _as_printed(value, page_texts[p])
            if value is None and read[p]:
                value = _as_printed(again(images[p]), page_texts[p])
            if value:
                numbers[p] = value
        numbers = _without_shared(numbers, page_texts)
        _next_in_series(numbers, page_texts)
        if reader is None and len(page_texts) > 1:
            _ask_about_doubts(numbers, page_texts, images, in_this_context(again))
            numbers = _without_shared(numbers, page_texts)
            _next_in_series(numbers, page_texts)
    except Exception:  # noqa: BLE001 - never a reason to lose a document: the old way goes on
        logger.warning("could not use the AI's invoice numbers", exc_info=True)
        return None
    keys = _one_key_per_number(numbers)
    # A page the AI gave no number for is a page of the document before it - or of the one after,
    # when it prints that one's number (MAA/AI/38164: number read on page 8, printed from page 5 on).
    read_on = sorted(keys)
    for p in sorted(page_texts):
        if p in read_on:
            continue
        before = next((keys[q] for q in reversed(read_on) if q < p), None)
        after = next((keys[q] for q in read_on if q > p), None)
        if before == after:
            continue
        here = doc_sets.normalise_key(page_texts[p])
        printed = [k for k in (before, after) if k and len(k) >= doc_sets.MIN_CONFUSABLE_LEN and k in here]
        if len(printed) == 1:
            keys[p] = printed[0]
    if keys:
        logger.info("%s pages: invoice numbers as the AI read them %s", doc_type, dict(sorted(keys.items())))
    return keys or None


def fill_scanned_page_texts(doc_type: str | None, page_texts: dict[int, str],
                            page_images: dict[int, Path | str], tenant_id: str | None = None,
                            reader: Callable[[Path], str | None] | None = None) -> dict[int, str]:
    """`page_texts` with "Invoice No: <number>" for each page of a blank (scanned) multi-page
    Invoice / Packing List claim, read off `page_images` (page -> image). Returns `page_texts`
    itself - unchanged - whenever there is nothing to do or nothing to split by."""
    if (doc_type not in doc_sets.GROUPABLE_DOC_TYPES
            or not 2 <= len(page_texts) <= MAX_PAGES):
        return page_texts
    # The test is "can the TEXT tell these pages apart", not "is there any text".
    #
    # Until 12 Dec 2026 this ran only when every page was blank, which covered a scan and
    # missed the other half: pages with text whose invoice-number LABEL we do not know.
    # Flex and Altera head theirs "CI NO". MAA/AI/37725 held invoices 227300, 227301 and
    # 227302, one a page, each page carrying 2,158 characters of perfectly good text - and
    # because no label matched, no number was read, nothing was split, and the job reached
    # the ERP as invoice 227300 carrying all three invoices' goods: 31,760.64 against the
    # 6,984.00 that invoice prints. The customer found it.
    #
    # Measured on production the same day: of 904 multi-page Invoice / Packing List
    # documents, 245 have text that names a number and are left alone at no cost, 146 are
    # blank scans, and 512 have text that yields nothing. A document is asked about only
    # when the text yields NO number at all - one number found means the text has already
    # answered, and a genuine multi-page invoice that prints its number on page 1 only is
    # exactly that case.
    from_text = {doc_sets.page_invoice_number(doc_type, t or "")
                 for t in page_texts.values()}
    from_text.discard(None)
    if from_text:
        return page_texts
    images = {p: Path(page_images[p]) for p in sorted(page_texts)
              if page_images.get(p) and Path(page_images[p]).exists()}
    if len(images) < 2:
        return page_texts
    # What classification already read off this very picture, kept beside it. Only a page it
    # could not answer for costs a call here, so the ordinary job adds nothing at all.
    def read_one(path: Path) -> str | None:
        known = recall(path)
        if known and doc_sets.looks_like_invoice_number(known):
            return known
        return _read_number(path, tenant_id)

    from app.core.kept_answers import in_this_context

    read = reader or read_one
    if reader is None:
        kept = sum(1 for path in images.values() if recall(path))
        if kept:
            logger.info("invoice numbers for %d of %d page(s) came from classification - "
                        "no extra call", kept, len(images))
    try:
        with ThreadPoolExecutor(max_workers=min(6, len(images))) as pool:
            numbers = dict(zip(images, pool.map(in_this_context(read), images.values())))
    except Exception:  # noqa: BLE001 - never a reason to lose a document: it stays whole
        logger.warning("could not read invoice numbers off %d scanned page(s)", len(images), exc_info=True)
        return page_texts
    keys = _one_key_per_number(numbers)
    if len(set(keys.values())) < 2:
        return page_texts
    logger.info("%s pages the text could not tell apart: invoice numbers read off the page "
                "images %s", doc_type, {p: numbers[p] for p in sorted(numbers)})
    return {p: (f"Invoice No: {keys[p]}" if p in keys else page_texts[p]) for p in page_texts}
