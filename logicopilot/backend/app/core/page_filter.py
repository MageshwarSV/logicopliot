"""Drop carrier terms-and-conditions pages from a document's OCR before extraction.

A Blue Anchor sea waybill is 2 pages: page 1 carries every value we need (4,384 characters)
and page 2 is 39,572 characters of carrier terms — 90% of the document, none of it data. That
noise is not harmless: it crowded the Invoice out of the ruling's budget entirely, and its
letterhead and prose are where `vessel_name` picked up "Blue Anchor" (the carrier brand) and
the ruling latched onto "FREIGHT COLLECT".

The page position is NOT fixed — a BL may arrive with 4 pages and the terms sitting anywhere —
so every page is tested on its own content. Pure pattern matching, no AI: the decision must be
identical on every run and explainable from the text.

Four independent rules, any one of which drops a page:

1. SIGNATURE — distinctive clause headings and legal phrases from a carrier's terms. Measured
   across 17 real pages (3 bills of lading, 3 freight certificates, invoices, packing lists):
   a terms page hits 25 markers, every data page hits 0 or 1. The threshold of 6 sits in that
   gap with room to spare — a freight certificate legitimately mentioning "DANGEROUS GOODS",
   or a BL form printing "Port to Port Transport", scores 1 and is never touched.

2. SHAPE — for a carrier whose wording the signature does not know. Terms pages are long,
   almost digit-free, dense with legal phrasing and full of numbered clause headings, whereas
   data pages carry weights, dates, codes and container numbers. All four conditions must hold.

3. TITLE — the page's own heading says it is terms ("TERMS AND CONDITIONS OF SERVICE"), it is
   long, and it is almost digit-free. A freight FORWARDER's service terms are written in Title
   Case with headings inline, so rules 1 and 2 both miss them (JOB-5BD175).

4. AIR WAYBILL CONDITIONS - the back of a house air waybill ("NOTICE CONCERNING CARRIER'S
   LIMITATION OF LIABILITY"): the Warsaw / Montreal wording, which none of the rules above
   knows. Over 31 days (Dec 2026, 14,439 pages) 490 such pages were read as part of the Air
   Waybill or left in Unclassified; each scores 10 or 11 here, and no other page above 4.

Safety net: never drop every page. If a document looks entirely like boilerplate the filter
stands down and passes it through, because a wrongly dropped page silently loses real data.
"""

import hashlib
import logging
import re
from collections.abc import Callable

logger = logging.getLogger(__name__)

# Distinctive of a carrier's terms and conditions. Deliberately NOT included: "Non-Negotiable"
# (printed on the face of the waybill) and "Clause" alone (page 1 says "See Clause 7.3").
_SIGNATURE_PATTERNS = [
    r"trading as Blue Anchor Line",
    r"Hague-?Visby Rules",
    r"York-?Antwerp Rules",
    r"BOTH-TO-BLAME COLLISION",
    r"PARTIAL INVALIDITY",
    r"JURISDICTION AND LAW",
    r"SUB-CONTRACTING AND INDEMNITIES",
    r"TEMPERATURE CONTROLLED CARGO",
    r"DANGEROUS GOODS",
    r"NON-NEGOTIABILITY",
    r"DECK CARGO",
    r"METHODS AND ROUTE OF TRANSPORTATION",
    r"CONTRACTING PARTIES",
    r"CARRIER'S TARIFF",
    r"INSPECTION OF GOODS",
    r"VARIATION OF THE CONTRACT",
    r"COLLECTION AND DELIVERY OF THE GOODS",
    r"MERCHANT'S WARRANTIES",
    r"Indemnify the Carrier",
    r"Sub-?Contractor",
    r"howsoever caused",
    r"whatsoever nature",
    r"demurrage or detention",
    r"General Average",
    r"Port to Port Transport",
    r"burden of proof",
    r"limitation of liability",
    r"servant or agent of the Carrier",
]
_SIGNATURE = [re.compile(p, re.IGNORECASE) for p in _SIGNATURE_PATTERNS]
_SIGNATURE_MIN = 6

# Shape rule: "12. DANGEROUS GOODS" style headings, and legal vocabulary.
_CLAUSE_HEADING = re.compile(r"(?:^|\n)\s{0,8}\d{1,2}[.)]\s+[A-Z][A-Z'’&/,()\- ]{3,45}\s*(?:\n|$)")
_LEGAL_PHRASE = re.compile(
    r"\b(the Merchant|the Carrier|Clause \d|liabilit\w*|howsoever|whatsoever|hereunder|herein"
    r"|thereof|indemnif\w*|jurisdiction|arbitrat\w*|notwithstanding|shall be deemed)\b",
    re.IGNORECASE,
)
_SHAPE_MIN_CHARS = 1500
_SHAPE_MAX_DIGIT_PCT = 2.0
_SHAPE_MIN_LEGAL_PER_1K = 4.0
_SHAPE_MIN_HEADINGS = 4

# A page whose own TITLE announces it as terms - see rule 3 in classify_page.
_TERMS_TITLE = re.compile(
    r"^\(?\s*(standard\s+|general\s+)?(terms\s+(and|&)\s+conditions"
    r"|conditions\s+of\s+(service|contract|carriage|trading|sale|purchase|supply)"
    r"|standard\s+trading\s+conditions|(?<=general )terms)\b",
    re.IGNORECASE,
)
# How far down to look for that title, and how long the page must be. 3,000 is twice the shape
# rule's floor on purpose: a SHORT page that merely prints a terms heading above real data
# (an invoice with a conditions footnote) keeps every character it has.
_TITLE_SCAN_LINES = 3
_TITLE_MIN_CHARS = 3000

# Rule 4: the conditions of contract on the back of an air waybill. The FACE of a waybill
# prints up to four of these ("subject to the conditions of contract on the reverse hereof ...
# notice concerning carrier's limitation of liability"), so the bar sits well above that.
_AWB_TERMS_PATTERNS = [
    r"Warsaw Convention",
    r"Montreal Convention",
    r"Special Drawing Rights?",
    r"limitations? of liabilit",
    r"agreed stopping places?",
    r"ultimate destination or (?:a )?stop",
    r"right to damages",
    r"complaints? (?:must|shall)|written (?:claim|complaint)",
    r"notice concerning carrier",
    r"conditions of contract",
    r"carriers?'?s? (?:liability|tariffs?|conditions of carriage)",
    r"reasonable dispatch",
    r"gross negligence|will?ful misconduct",
]
_AWB_TERMS = [re.compile(p, re.IGNORECASE) for p in _AWB_TERMS_PATTERNS]
_AWB_TERMS_MIN = 7
_AWB_TERMS_MIN_CHARS = 3000
_AWB_TERMS_MAX_DIGIT_PCT = 2.5


def _head_lines(body: str) -> list[str]:
    """The page's first few non-blank lines - where a document states what it is."""
    return [ln.strip() for ln in body.splitlines() if ln.strip()][:_TITLE_SCAN_LINES]


def _normalise(text: str) -> str:
    """Curly quotes to straight, so "Carrier’s Tariff" matches "Carrier's Tariff"."""
    return text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


def classify_page(text: str) -> tuple[bool, str]:
    """(is_boilerplate, why). `why` names the rule and its evidence, for the audit trail."""
    if not text or not text.strip():
        return False, ""
    body = _normalise(text)
    length = len(body)

    hits = [pattern for pattern, rx in zip(_SIGNATURE_PATTERNS, _SIGNATURE) if rx.search(body)]
    if len(hits) >= _SIGNATURE_MIN:
        return True, f"signature: {len(hits)} carrier-terms markers ({', '.join(hits[:4])}…)"

    if length >= _SHAPE_MIN_CHARS:
        digit_pct = sum(c.isdigit() for c in body) * 100 / length
        legal_per_1k = len(_LEGAL_PHRASE.findall(body)) * 1000 / length
        headings = len(_CLAUSE_HEADING.findall(body))
        if (
            digit_pct <= _SHAPE_MAX_DIGIT_PCT
            and legal_per_1k >= _SHAPE_MIN_LEGAL_PER_1K
            and headings >= _SHAPE_MIN_HEADINGS
        ):
            return True, (
                f"shape: {length} chars, {digit_pct:.1f}% digits, "
                f"{legal_per_1k:.1f} legal phrases/1k, {headings} clause headings"
            )

        # 3. TITLE - the page says what it is in its own heading.
        #
        # A freight FORWARDER's service terms (Expeditors' "TERMS AND CONDITIONS OF SERVICE",
        # the NCBFAA standard wording) are not a carrier's bill-of-lading terms, and neither
        # rule above sees them: the clause headings are Title Case running INLINE with their
        # clause ("1. Definitions and Rules of Construction. \"Expeditors\" means...") where
        # _CLAUSE_HEADING wants an ALL-CAPS heading alone on its line, and the vocabulary is
        # "Customer" and "Company" rather than a carrier's "Merchant" and "Carrier", so the
        # legal density stays under the bar too.
        #
        # Found live on JOB-5BD175 (production, 30 Nov 2026): 26,358 characters of Expeditors
        # terms scored 1 signature marker, 0 clause headings and 1.4 legal phrases/1k, and so
        # rode into the Fright Certificate as page 2 instead of going to Not Required.
        #
        # A page that ANNOUNCES itself as terms, runs this long and carries almost no digits
        # is not a data page under any reading - a real one is dense with amounts, weights,
        # dates and codes. This is the page's own title, not another shape guess.
        head = _head_lines(body)
        if (
            length >= _TITLE_MIN_CHARS
            and digit_pct <= _SHAPE_MAX_DIGIT_PCT
            and any(_TERMS_TITLE.match(line) for line in head)
        ):
            return True, (
                f"title: page headed {head[0][:40]!r}, "
                f"{length} chars, {digit_pct:.1f}% digits"
            )

        # 4. AIR WAYBILL CONDITIONS - see _AWB_TERMS_PATTERNS.
        if length >= _AWB_TERMS_MIN_CHARS and digit_pct <= _AWB_TERMS_MAX_DIGIT_PCT:
            # OCR breaks a phrase over two lines ("the Montreal / Convention").
            flat = " ".join(body.split())
            found = sum(1 for rx in _AWB_TERMS if rx.search(flat))
            if found >= _AWB_TERMS_MIN:
                return True, (
                    f"air waybill conditions: {found} of {len(_AWB_TERMS)} markers, "
                    f"{length} chars, {digit_pct:.1f}% digits"
                )
    return False, ""


# --- An ANNEXURE that reprints an invoice already in the same file ------------------------
#
# Caterpillar India's sea-export invoices (4S - Sea Export, consignee PERKINS ENGINES) arrive
# as ONE pdf holding two documents: the Tax Invoice, then "Annexure to Invoice No. <number>" /
# "India Regulatory Information", which prints THE SAME line items over again - same serial
# numbers, same order, same HSN - with the amounts in INR instead of USD.
#
# Found on JOB-107320 (production, 15 Dec 2026). Invoice 770010324 is 23 pages: 17 of invoice
# and 6 of annexure, 132 real products. Reading both gave 263 products (132 + 131, one pair
# merged), and BOTH of the HSN faults the operator reported came out of that:
#
#   * the annexure copies carry a scrambled HSN - 92 of the 131 duplicates disagree with the
#     document. On the invoice each item is anchored by its own "Customer PO :PDxxxxx" line
#     and the description is one line; on the annexure there is no anchor and the description
#     WRAPS ("CUP-RLR" / "BRG"), so the row reader loses its place and the HSN column slides
#     onto the neighbouring row. 8T1580 reads 84829900 from the invoice (correct, printed on
#     both pages 7 and 20) and 73269099 from the annexure.
#   * rows 83-102 and 123-132 of the invoice copy lost their HSN altogether and fell back to
#     a uniform 87089900 - whole page-batches crowded out by a read twice the size it needed
#     to be. 4498810 is 73181500 in the document, 3053430 is 39235090.
#
# The annexure holds no field the invoice does not. Dropping it removes the duplicate rows
# outright and cuts a quarter of the reading.
#
# TWO guards keep this off every other document, because an annexure that is the ONLY copy of
# its items must still be read in full:
#
#   1. the invoice number named in the heading must ALREADY appear on an earlier page of the
#      same file. A standalone annexure, or one filed ahead of its invoice, is never touched.
#   2. only pages from the heading onwards that no longer show the file's own first-page
#      heading are taken with it - a second invoice appended after an annexure ends the block.
#
# Measured on all four invoices of JOB-107320 (770010323/4/5/6). Every invoice page repeats
# the same first three lines as page 1 ("PAN No" / "CIN No" / "GSTIN No"); no annexure page
# does ("Annexure to Invoice No. ...", "SI.No Material No", "HSN Code"). The separation is
# total - there is no page in between - and 770010323, which carries no annexure at all, is
# left entirely alone.
_ANNEXURE_TITLE = re.compile(
    r"annexure\s+(?:to|of)\s+(?:the\s+)?(?:tax\s+)?invoice"
    r"\s*(?:no\.?|number|#)?\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9/\-]{3,})",
    re.IGNORECASE,
)
#: How far into a page to look for that heading, and how many lines identify a page's face.
_ANNEXURE_SCAN_LINES = 4
_FACE_LINES = 3


def _face(body: str) -> list[str]:
    """The first few non-blank lines - what a page looks like at a glance."""
    return [ln.strip() for ln in body.splitlines() if ln.strip()][:_FACE_LINES]


def repeated_annexure_pages(pages: list[str]) -> dict[int, str]:
    """{1-based page: why} for annexure pages that reprint an invoice already in this file.

    Returns {} - touching nothing - unless both guards in the note above are satisfied.
    """
    if len(pages) < 2:
        return {}
    bodies = [_normalise(p or "") for p in pages]
    face = _face(bodies[0])
    if not face:
        return {}
    out: dict[int, str] = {}
    i = 0
    while i < len(bodies):
        match = None
        for line in [ln.strip() for ln in bodies[i].splitlines() if ln.strip()][:_ANNEXURE_SCAN_LINES]:
            match = _ANNEXURE_TITLE.search(line)
            if match:
                break
        if not match:
            i += 1
            continue
        number = match.group(1).strip().rstrip(".,;:")
        # GUARD 1 - only ever a REPEAT. The invoice it annexes must be in this file already.
        if not any(number in b for b in bodies[:i]):
            i += 1
            continue
        out[i + 1] = f"annexure: reprints invoice {number}, already on an earlier page"
        # GUARD 2 - the continuation pages carry no heading of their own, so they are taken by
        # position: onwards until the file shows its own first-page face again. An EMPTY page
        # ends the block too, since a page whose OCR came back blank cannot be judged and
        # reading an annexure twice is the lesser harm.
        j = i + 1
        while j < len(bodies) and bodies[j].strip() and _face(bodies[j]) != face:
            out[j + 1] = f"annexure: continues the annexure to invoice {number}"
            j += 1
        i = j
    # Safety net, same spirit as filter_pages' own: an annexure is a TAIL, never the bulk of
    # the file. The five real documents this was measured on drop 26-33% of their pages
    # (6 of 23, 4 of 14, 1 of 3 three times). Anything past half means the block ran away -
    # an annexure heading in the middle of a file whose later pages do not show its own first
    # page's face - and reading a duplicate is far cheaper than losing a real page.
    if len(out) * 2 > len(bodies):
        logger.warning(
            "annexure rule stood down: it wanted %d of %d pages, more than half", len(out), len(bodies))
        return {}
    return out


# Below this many characters a shared prefix is not worth acting on - too short to be
# confident it is really the same reprinted header rather than two pages starting the same
# way by coincidence ("Page 2 of 2").
_HEADER_DEDUPE_MIN_CHARS = 200
# ...and it must also be a substantial fraction of the page it is being stripped from, or a
# short page that is ENTIRELY header text (no table on it at all) would be emptied out -
# losing real content is worse than leaving one repeated header in place.
_HEADER_DEDUPE_MIN_FRACTION = 0.3


def strip_repeated_page_header(pages: list[str]) -> list[str]:
    """A multi-page document whose EVERY page reprints the same header block (shipper,
    consignee, invoice number, "Shipped Per:"...) before its own slice of a line-item table -
    found live on a 12-page invoice where this repetition is suspected of confusing row
    extraction into losing most of its real product lines. Pages after the first have
    whatever LEADING text they share with page 1 removed, keeping only what is actually new
    on that page: a net reduction in size (noise, not data) and one less reason for a row-
    reading model to mistake "the same header again" for "a new document starting over".

    Pure exact-prefix comparison, no fuzzy/AI matching - Document AI's OCR of the same
    printed header is deterministic page to page, so this stays explainable and identical on
    every run, same philosophy as classify_page above. Only page 1 is ever read in full;
    every later page is compared against IT specifically (not the page before it), since the
    header repeats from a fixed template, not by continuing from whatever came right before.
    """
    if len(pages) < 2 or not pages[0]:
        return pages
    anchor = pages[0]
    out = [anchor]
    for page in pages[1:]:
        if not page:
            out.append(page)
            continue
        prefix_len = 0
        limit = min(len(anchor), len(page))
        while prefix_len < limit and anchor[prefix_len] == page[prefix_len]:
            prefix_len += 1
        if prefix_len >= _HEADER_DEDUPE_MIN_CHARS and prefix_len >= len(page) * _HEADER_DEDUPE_MIN_FRACTION:
            # Trimmed back to the start of a line - never mid-word/mid-line.
            cut = anchor.rfind("\n", 0, prefix_len)
            cut = cut + 1 if cut != -1 else prefix_len
            out.append(page[cut:])
        else:
            out.append(page)
    return out


def filter_pages(
    pages: list[str],
    document_name: str = "document",
    extra_classifier: Callable[[str], tuple[bool, str]] | None = None,
    also_drop: set[int] | None = None,
) -> tuple[list[str], list[int]]:
    """Split a document's per-page OCR into (pages to use, 1-based page numbers dropped).

    `extra_classifier` is tried on any page the built-in carrier-terms rule doesn't already
    flag - e.g. the Super Admin's content-match custom filter pages (app/core/
    custom_page_filter.py). It shares this function's own safety net (never drop every
    page) instead of each caller reimplementing one.

    `also_drop` is 1-based page numbers the CALLER has already decided against, judged with
    knowledge this function does not have. repeated_annexure_pages below is the only user:
    whether a page is a reprint depends on the whole file, not on the page, so it cannot be
    an `extra_classifier`. Passed in rather than called from here on purpose - EXTRACTION
    withholds an annexure, classification still sees every page exactly as it did, so which
    slot a file lands in and how a multi-invoice file is split are untouched. Default None
    leaves every existing caller byte-for-byte as it was. Shares the safety net below.
    """
    if not pages:
        return pages, []

    verdicts = []
    for p in pages:
        v = classify_page(p)
        if not v[0] and extra_classifier is not None:
            v = extra_classifier(p)
        verdicts.append(v)
    drop = {i for i, (is_boiler, _) in enumerate(verdicts) if is_boiler}
    for page_no in also_drop or ():
        if 1 <= page_no <= len(pages):
            drop.add(page_no - 1)

    # Never strip a document down to nothing — better a noisy document than a missing one.
    if drop and len(drop) == len([p for p in pages if p and p.strip()]):
        logger.warning(
            "%s: the filter wanted every page — keeping all %d, it stood down",
            document_name, len(pages),
        )
        return pages, []

    for i in sorted(drop):
        # A page the CALLER asked to drop has no verdict of its own - saying "carrier terms"
        # about it would send the next person reading these logs after the wrong rule.
        why = verdicts[i][1] or "the caller asked for this page to be left out"
        logger.warning(
            "%s page %d: dropped %d chars — %s",
            document_name, i + 1, len(pages[i]), why,
        )
    return [p for i, p in enumerate(pages) if i not in drop], sorted(i + 1 for i in drop)


# There is NO page limit on classification: every page of every attachment is read and
# classified on its own, however long the file. It used to stop at page 6 - everything past
# it was never looked at (by mail simply lost; by upload given one rough pass over all the
# remaining pages as a single block), which is how a 45-page "Commercial Invoice + PL" file
# (JOB-00CC6D) had 36 real pages end up Unclassified.


def claim_covers_file(claim_pages, kept_pages: list[str]) -> bool:
    """Does this claim cover every page of its file that has anything on it? Only then may the
    file go into the slot as it is. Otherwise the claim's own pages are carved out of it: a
    file that is one invoice plus an air waybill plus a packing list, of which only the
    invoice was recognised, must not put the waybill and the packing list into the Invoice
    slot (JOB-FAE253, 13 pages filed whole as one invoice)."""
    with_text = {i for i, t in enumerate(kept_pages or [], start=1) if (t or "").strip()}
    return set(claim_pages or []) >= with_text


def kept_page_to_original(page_count: int, dropped_pages: list[int]) -> list[int]:
    """The original 1-based page number for each entry of filter_pages()'s kept list, in
    order. classify_document() reports pages by their position in that kept, renumbered
    text ("=== PAGE n ===") - this is what translates one of those numbers back to a real
    page of the source PDF, for actually splitting it.
    """
    drop = set(dropped_pages)
    return [p for p in range(1, page_count + 1) if p not in drop]


# The header filter_pages()' output is joined with, and the only thing separating one page's
# text from the next once a file has been flattened into a single string.
_PAGE_MARKER_RE = re.compile(r"^===\s*PAGE\s+(\d+)\s*===$")

# Below this many letters-and-digits a page is not distinctive enough to match on: "page 1 of
# 2" and a date are shared by half the paperwork in a shipment.
_MIN_FINGERPRINT_CHARS = 40


def claim_fingerprint(file_text: str, pages: list[int]) -> str:
    """What the pages of ONE claim actually say, reduced to a comparable fingerprint.

    Two different attachments can carry the same document. A supplier sends "Invoice.pdf"
    holding the invoice and the packing list, then sends "Packing List.pdf" holding the same
    two - and the classifier, correctly, says both files contain both types. The result was
    the Invoice slot holding two invoices and the Packing List slot holding two packing
    lists, all four being the same two pieces of paper (JOB-3DB0E9).

    Comparing the files on disk does not catch it: each slot's pages are split out of their
    own source, so the two Invoice PDFs came to 26,816 bytes each with DIFFERENT sha256s -
    identical content, different PDF timestamps. The text is what is actually the same.

    Normalised to survive the parts that differ without meaning anything: case, and the
    whitespace and line breaks that shift when the same page is OCR'd out of two files.
    Letters and digits are kept exactly, so two genuinely different invoices - which differ
    in their numbers, dates and amounts - never collide. Three real invoices for one shipment
    still produce three fingerprints and three rows, which is the behaviour this must not
    break.

    Returns "" when those pages carry no readable text at all, and a caller must treat that
    as "cannot tell" rather than as a match - otherwise every unreadable scan would dedupe
    itself against every other one.
    """
    if not file_text or not pages:
        return ""
    wanted = set(pages)
    collected: list[str] = []
    current: int | None = None
    for line in file_text.splitlines():
        marker = _PAGE_MARKER_RE.match(line.strip())
        if marker:
            current = int(marker.group(1))
            continue
        if current in wanted:
            collected.append(line)
    body = re.sub(r"[^a-z0-9]+", " ", "\n".join(collected).lower()).strip()
    if len(body) < _MIN_FINGERPRINT_CHARS:
        # Too little to be sure of. A handful of characters is shared by half the paperwork
        # in a shipment ("page 1 of 2", a date), so matching on it would merge real
        # documents.
        return ""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def extract_pdf_pages(blob: bytes, original_pages: list[int]) -> bytes:
    """A new, standalone PDF holding only the given 1-based ORIGINAL page numbers, in order.

    For a combined file - one PDF carrying both the Invoice and the Packing List - each slot
    must get only ITS pages, not the whole thing: writing the same unsplit file into both
    slots left every field-extraction reading from pages that were never meant for it.
    """
    import fitz  # PyMuPDF

    with fitz.open(stream=blob, filetype="pdf") as src, fitz.open() as out:
        for p in original_pages:
            if 1 <= p <= src.page_count:
                out.insert_pdf(src, from_page=p - 1, to_page=p - 1)
        return out.tobytes()


def merge_pdf_pages(sources: list[tuple[bytes, list[int]]]) -> bytes:
    """A new, standalone PDF combining pages pulled from SEVERAL different original PDFs, in
    the order given - each source's own 1-based ORIGINAL page numbers, same convention as
    extract_pdf_pages above. Built for Smart Upload: several separately-uploaded files that
    turn out to carry the same invoice number land as one multi-page document instead of one
    document per file (see app.core.doc_sets)."""
    import fitz  # PyMuPDF

    with fitz.open() as out:
        for blob, original_pages in sources:
            with fitz.open(stream=blob, filetype="pdf") as src:
                for p in original_pages:
                    if 1 <= p <= src.page_count:
                        out.insert_pdf(src, from_page=p - 1, to_page=p - 1)
        return out.tobytes()
