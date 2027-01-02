"""Pair each invoice with its own packing list, by what is printed on them.

A job can carry three invoices and three packing lists. They are uploaded in whatever order
the operator has them, so position tells you nothing: the first invoice's packing list may
well be the third file in its slot.

Pairing by position would still produce a green tick — it would just be checking invoice 1
against packing list 3. A verification that confirms the wrong two documents is worse than no
verification at all, because it is believed. So the pairing is made on the invoice number the
documents themselves carry, and a document whose number matches nothing is left unpaired and
said to be unpaired, rather than being quietly attached to whatever was next in the list.

Nothing here names a customer or a template. The labels are matched by meaning, the same way
_CUSTOMER_LABELS does it, so this works for any template that captures an invoice number.
"""
from __future__ import annotations

import re

# The invoice number, in the words customs paperwork uses. Ordered best-evidence-first.
INVOICE_LABELS = (
    "commercial invoice no", "commercial invoice number",
    "invoice no", "invoice number", "invoice num", "invoice ref",
    "inv no", "inv number",
    # "CI NO" is how an Altera / Flex commercial invoice heads its number, and on those
    # pages it is the only thing saying which invoice this is. Without it a three-page
    # pack of invoices 227300 / 227301 / 227302 read as ONE: the header off page 1 and the
    # line items off all three, so MAA/AI/37725 reached the ERP as invoice 227300 carrying
    # 31,760.64 of goods against the 6,984.00 it prints for itself (raised by the
    # customer, 12 Dec 2026).
    "ci no", "ci number",
    "invoice",
)

#: Asked inside the per-page classification call, which already shows every page to the model
#: and already returns JSON - exactly how page_turn.TURN_QUESTION rides along. A few more
#: words in an answer we pay for anyway, instead of a second call per page.
#:
#: This is what makes splitting a pack independent of the LABEL a customer happens to print.
#: INVOICE_LABELS below only knows the spellings somebody has taught it: Flex and Altera head
#: theirs "CI NO", nobody had, and MAA/AI/37725's three invoices read as one and went to the
#: ERP carrying each other's goods (12 Dec 2026). The model is looking at the page, so it does
#: not need the list.
PAGE_INVOICE_NUMBER_QUESTION = (
    ' Also return "invoice_number": the number of THIS commercial invoice or packing list as '
    'printed on this page - whatever this page heads it with ("Invoice No", "Invoice Number", '
    '"Commercial Invoice No", "CI No", "Comm. Inv.", or anything else), and wherever it stands: '
    'beside, under or above its heading, in a corner, or with no heading at all when it is '
    'clearly the number that identifies this document. Judge by what each value means, not by '
    'which one is nearest to the heading. On a packing list, the '
    'invoice number it names, else the number that identifies this packing list or its shipment '
    '(packing list / packing slip / packing no, shipping ref, consignment, delivery '
    'number). On an invoice that heads no number as its invoice number, the number that '
    'identifies this document the same way. Never a purchase order, sales order, '
    'billing reference, shipment id, waybill, customer or tax number, never a plant, vendor, sales, order '
    'type or item code, and never a date. Copy it exactly as printed. Use "" when this '
    'page is not an invoice or packing list, or prints no such number of its own.'
)

# A number is only a usable key if there is enough of it to be distinctive. "1" appears on
# every document ever printed; "505" is worth matching on.
MIN_KEY_LEN = 3


def _norm_label(label: str | None) -> str:
    key = re.sub(r"[^a-z ]+", " ", (label or "").lower()).strip()
    return re.sub(r"\s+", " ", key)


def normalise_key(value: str | None) -> str:
    """'E26/000505 ' and 'e26-000505' are the same invoice. Punctuation and case are how a
    document was typeset, not part of the number."""
    return re.sub(r"[^A-Z0-9]+", "", (value or "").upper())


_WORD_ON_PAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9/\-]{3,29}")


def _is_the_same_number_misread(printed: str, read: str) -> bool:
    """Could `read` be `printed`, misread by one character?

    Two shapes, and no others:
      * the model LOST a character - 182957177 for 1182957177, 118295348 for 1182953348. This
        supplier's ten-digit numbers lose a digit again and again (MAA/AI/38011, 38066, 37710,
        37585).
      * the model SWAPPED a look-alike - S26110001 for S261L0001, SIPE for SJPE.

    A shorter candidate is never accepted. Checked against real documents, every candidate
    shorter than what the model read was the wrong value: MAA/AI/37538's CH20262287 "corrected"
    to CH2026228, and MAA/AI/37967's six real invoice numbers 121016524-121016530 to 1210/65xx,
    which are something else printed on the page. The model dropping a character is a mistake
    we can put right; the model reading MORE than a word on the page is not evidence of one.

    A same-length difference must be a pair a reader confuses, for the same reason same_number
    insists on it - EXP14-2627-00371 would otherwise have become EXPt4-2627-00371.
    """
    if printed == read or len(printed) < len(read):
        return False
    if len(printed) == len(read):
        return _one_confusable_apart(printed, read)
    if len(printed) - len(read) != 1:
        return False
    for i in range(len(printed)):                   # the character the model lost
        if printed[:i] + printed[i + 1:] == read:
            return True
    return False


def corrected_invoice_number(value: str | None, page_text: str | None) -> str | None:
    """The invoice number as the DOCUMENT prints it, when the model read it wrong.

    Returns `value` unchanged in every case but one: the value is not printed on the page as a
    word of its own, and exactly one word on the page is a single edit away from it. Then that
    word is what the document says - JOB-876A95 read `S26110001` off a page printing
    `S261L0001` (an L taken for a 1), MAA/AI/38066 read `182957177` off `1182957177` (the
    leading digit lost).

    Whole words, not substrings. A truncated number is always a substring of the full one, so
    a substring test can never notice a dropped character - and that is the commonest
    misreading this model makes on these invoices.

    This never goes looking for a number, so it cannot invent one where the model found none,
    and it cannot overrule a number that is genuinely printed. Two candidates a single edit
    away mean guessing, so the value is left alone. A scanned page has no text to check
    against and is untouched - which is why same_number forgives the same misreading when two
    numbers are compared.
    """
    key = normalise_key(value)
    if not page_text or len(key) < MIN_CONFUSABLE_LEN:
        return value
    words: dict[str, str] = {}
    for raw in _WORD_ON_PAGE.findall(page_text):
        other = normalise_key(raw)
        if other:
            words.setdefault(other, raw.strip(" /-"))
    if key in words:
        return value                      # printed as the model read it - nothing to correct
    found = {k: raw for k, raw in words.items()
             if _is_the_same_number_misread(k, key)
             and looks_like_invoice_number(k) and not _is_a_date_not_a_number(k)}
    if len(found) != 1:                   # nothing to go on, or a choice - leave it alone
        return value
    return next(iter(found.values()))


def pairing_key(values: dict[str, str | None]) -> str | None:
    """The invoice number this document carries, or None if it does not carry one.

    `values` is label -> extracted value for ONE uploaded file.
    """
    by_label: dict[str, str] = {}
    for label, val in values.items():
        if val and str(val).strip():
            by_label.setdefault(_norm_label(label), str(val).strip())

    for want in INVOICE_LABELS:
        if want in by_label:
            key = normalise_key(by_label[want])
            if len(key) >= MIN_KEY_LEN:
                return key
    # Looser pass: "supplier invoice no", "invoice no / date". Never a label naming something
    # ELSE about the invoice - its date, value, currency - unless it also says it holds the
    # number; and never a value that cannot be an invoice number at all. MAA/AI/37188/26-27
    # (production, 2026-12-09): neither invoice's "Invoice No" was read, so both were keyed on
    # "Invoice Date" = 03-Dec-2026, landed in ONE set, and the ERP got one invoice and the
    # second invoice's products folded onto the first's line numbers.
    for want in INVOICE_LABELS:
        for label, val in by_label.items():
            if want not in label:
                continue
            words = set(label.split())
            if words & _NOT_THE_NUMBER and not words & _NUMBER_WORDS:
                continue
            if not looks_like_invoice_number(val):
                continue
            key = normalise_key(val)
            if len(key) >= MIN_KEY_LEN:
                return key
    return None


# A label word saying the value IS the number ("Invoice No / Date" still names the number).
_NUMBER_WORDS = frozenset({"no", "nr", "num", "number", "ref"})


# Read straight off a page's raw OCR text with a regex, not an AI call or a label->value dict -
# this runs once per classified page during Smart Upload, before any real field extraction
# exists to read pairing_key() from. A Packing List is keyed on the SAME pattern as an Invoice
# (it names the invoice it belongs to, not a packing-list number of its own) - mirrors
# email_puller._document_name's own _REF_PATTERNS, kept separate since that one also covers BL
# and is used for cosmetic file-naming rather than grouping/splitting documents.
# The second pattern: a boxed caption whose value sits BETWEEN its words. Fabrinet (Thailand,
# MAA/AI/34955/26-27) prints "COMMERCIAL INVOICE" / "5200152" / "NUMBER" stacked in one box, so
# the OCR text reads "INVOICE\n5200152\nNUMBER" - neither the first pattern nor the layout read
# found a number, and a 6-page file of 6 invoices (one per page) stayed ONE invoice.
_VALUE_INSIDE_CAPTION = r"\bInvoice\s+([A-Z0-9][A-Z0-9\-/]{3,24})\s+(?:No\.?|Number)\b"
_INVOICE_NUMBER_PATTERNS = {
    "Invoice": [r"\bInvoice\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})",
                # "CI NO: 227300" - see INVOICE_LABELS. Tried AFTER the ordinary
                # label, so a page printing both still answers with its Invoice No.
                r"\bCI\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})",
                _VALUE_INSIDE_CAPTION],
    # A packing list is tried on its invoice number FIRST, and only then on its delivery
    # number - a second packing list for the same shipment is a different document and has
    # to be split from the first, but plenty of them never print an invoice number at all.
    # Live on JOB-1130B4: "[20261023] Packing List 271.PDF" holds two packing lists, one per
    # delivery, each headed "Delivery Number 8667395 / 8667396" and nothing else - so no
    # number was read, and the two landed as one 2-page document.
    #
    # Only ever used to decide whether two packing lists are the SAME document. Which set a
    # document belongs to is decided elsewhere, from the job's own extracted field values
    # (see pairing_key and its call sites), so this cannot move anything between sets.
    "PackingList": [
        r"\bInvoice\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})",
        r"\bCI\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})",
        _VALUE_INSIDE_CAPTION,
        r"\bDelivery\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})",
    ],
}

# The label a value is printed under, per doc_type, in the order they are tried - the
# geometry equivalent of the patterns above (see invoice_number_from_tokens).
#
# "FUTURE REF. NO." is what Future Electronics call their invoice number, and it is the only
# label their invoice gives it - the word "Invoice" appears on the page as a title and nothing
# else. JOB-A83200 carried 40 invoices and the ERP refused the WHOLE entry over two of them:
#
#     INVOICES Invoice_No Invoice No. #39 : This field is mandatory
#     INVOICES Invoice_No Invoice No. #40 : This field is mandatory
#
# Tried after "invoice", so a page carrying both is read exactly as it was. The head is
# "future" and the next word must be "ref", which is why the company's own name on the same
# page ("FUTURE ELECTRONICS INC.") cannot match it. Measured over 7,845 production documents:
# TWO change, and both were reading 'FUTAFS044500' - a different code entirely - where the
# page's own label says 497514 and 497515.
_NUMBER_LABELS: dict[str, list[tuple[str, frozenset]]] = {
    "Invoice": [("invoice", frozenset({"no", "number", "nr"})),
                ("future", frozenset({"ref"}))],
    "PackingList": [("invoice", frozenset({"no", "number", "nr"})),
                    ("future", frozenset({"ref"})),
                    ("delivery", frozenset({"no", "number", "nr"}))],
}

# The doc_types Smart Upload will group/split by invoice number at all - every other type (BL,
# Custom, Freight, ...) keeps its existing one-claim-one-document behavior untouched.
GROUPABLE_DOC_TYPES = frozenset(_INVOICE_NUMBER_PATTERNS)


_DATE_LIKE = (
    re.compile(r"\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4}"),       # 23-SEP-2026
    re.compile(r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"),           # 23/09/2026
    re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}"),             # 2026-09-23
)


def looks_like_invoice_number(text: str) -> bool:
    """Could this token actually BE an invoice number?

    The one rule that matters: it has to carry a digit. Without it a header word sitting
    where a value was expected gets taken as the number, and - far worse than returning
    nothing - the SAME wrong word is read off every page, so two different invoices look
    like one and are merged. Live on JOB-1130B4: this supplier prints its header row and
    value row as separate bands,

        Invoice No:   Invoice Date:   Customer No.:   Currency:
        8667395       23-SEP-2026     130385798       USD

    so the flat OCR stream reads "Invoice No: Invoice Date: ..." and the pattern below
    captured the word "Invoice" on BOTH pages of a two-invoice file.
    """
    t = (text or "").strip().strip(":,;.")
    if not (MIN_KEY_LEN <= len(t) <= 25):
        return False
    if not any(ch.isdigit() for ch in t):
        return False
    return not any(p.fullmatch(t) for p in _DATE_LIKE)


# A number printed straight after ANOTHER identifier's own label is that identifier - never the
# invoice number, however close it sits to an "Invoice" label or title. Found on JOB-639C32
# (Auto CNC export invoice, 2026-12-04): page 1's "Invoice No :" has its number to the right,
# and two rows under it "ACK No : 112633768760413" (the e-invoice acknowledgement) - looking
# under the label took that; pages 2-5 carry no invoice number, and under their title "EXPORT
# INVOICE" runs "... ARN No.AD2903260008246 ..." (the letter of undertaking) - the one-word rule
# took that. Two different "numbers", so one 5-page invoice was cut in two.
# Deliberately narrow: checked against 1,710 real invoice/packing-list pages, a broader rule
# (skipping titles, or reading right before below) changed 137 of them - Avnet, Masimo, Krayden
# and others print their real number right under "Tax Invoice" / "COMMERCIAL INVOICE".
_OTHER_ID_LABELS = frozenset({"ack", "arn", "irn", "lut", "gstin", "pan", "iec", "eori"})
_LABEL_FILLER = frozenset({"no", "nr", "num", "number", ""})


def _labelled_as_other_id(c: dict, words: list[dict]) -> bool:
    """Is this candidate printed right after one of _OTHER_ID_LABELS ("ACK No : 1126...",
    "ARN No.AD29...")? Looks left along its own line, past "No" / ":" / ".", at the first real
    word. Never raises - on any doubt it is NOT rejected, so a page reads as it always did."""
    try:
        left = [w for w in words if w is not c and abs(w["y0"] - c["y0"]) < 0.012
                and w["x1"] <= c["x0"] + 0.002 and c["x0"] - w["x1"] < 0.12]
        left.sort(key=lambda w: w["x1"], reverse=True)
        for w in left:
            word = _label_word(w.get("text"))
            if word in _LABEL_FILLER:
                continue
            return word in _OTHER_ID_LABELS
    except Exception:  # noqa: BLE001
        return False
    return False


_MONTHS = "JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC"
# A value the layout read that is really a date. Checked on the ASSEMBLED value, unlike
# looks_like_invoice_number which sees one token at a time - "DATE", "DEC", "11" and "2026"
# are each harmless alone and a date together.
_DATE_VALUE = re.compile(r"DATE|(?:^|[^A-Z])(?:%s)\d{1,2}\d{4}" % _MONTHS)


def _is_a_date_not_a_number(value: str | None) -> bool:
    """MAA/AI/37997 prints "180 DAYS NET FROM INVOICE RECEIPT DATE" in its payment terms. The
    layout reader found the word INVOICE in that sentence, took it for the label, and read the
    date after it - the SAME value on all three pages, so three invoices stayed one document."""
    return bool(value) and bool(_DATE_VALUE.search(value))


def invoice_number_from_tokens(doc_type: str, tokens: list[dict] | None,
                               under_title: bool = True) -> str | None:
    """The invoice number read off the page's LAYOUT: find the "Invoice No" label, then take
    the value printed directly under it (or immediately to its right).

    `tokens` is what docai.ocr_page_image returns - one dict per word with normalised
    coordinates: {"text", "x0", "y0", "x1", "y1"}. Returns None whenever there is nothing to
    be sure about, and the caller falls back to the flat-text pattern.

    This exists because the flat word stream cannot be trusted on a table. Document AI did
    not detect this supplier's header/value bands as a table at all, so neither the flat text
    nor the layout text keeps a label next to its own value - but the geometry still does:
    the label "Invoice" sits at x0=0.0236, y0=0.1671 and its number 8667395 at x0=0.0236,
    y0=0.1820. Directly underneath, to the pixel.
    """
    if doc_type not in GROUPABLE_DOC_TYPES or not tokens:
        return None
    try:
        words = [t for t in tokens if (t.get("text") or "").strip()]
        labels = _NUMBER_LABELS.get(doc_type) or _NUMBER_LABELS["Invoice"]
        for head, tails in labels:
            got = _value_under_label(words, head, tails)
            if got and not _is_a_date_not_a_number(got):
                return got
        # The same label written short ("Comm. Inv.", "Inv. No") - before the bare word
        # "Invoice" below, which on such a page can only find the title "COMMERCIAL INVOICE"
        # and the Purchase Order number under it (see _SHORT_INVOICE_LABELS).
        got = _value_under_short_invoice_label(words)
        if got and not _is_a_date_not_a_number(got):
            return got
        got = _value_beside_hash_label(words)
        if got and not _is_a_date_not_a_number(got):
            return got
        # Nothing carried a TWO-word label. Some suppliers label the number with the single
        # word "Invoice" and print it straight after: Allison Transmission's "COMMERCIAL
        # INVOICE AND PACKING LIST" reads "Invoice  94286287", so neither the two-word layout
        # rule nor the line-based text patterns could ever see it, the number came back None,
        # and the same invoice was filed as Invoice 1 AND Invoice 2 (production JOB-41EF33).
        # Tried LAST so a page that does carry "Invoice No" is read exactly as it was before.
        for head, _tails in labels:
            got = _value_beside_bare_label(words, head, under_title)
            if got and not _is_a_date_not_a_number(got):
                return got
    except Exception:  # noqa: BLE001 - geometry is a bonus, never a hard dependency: a token
        # dict missing a coordinate must cost the layout read, not the classification.
        pass
    return None


def _value_under_label(words: list[dict], head: str, tails: frozenset) -> str | None:
    """The value printed directly under (or just right of) a two-word label like
    "Invoice No" / "Delivery Number"."""
    try:
        for i, tok in enumerate(words):
            if (tok.get("text") or "").strip().lower().rstrip(":.") != head:
                continue
            nxt = words[i + 1] if i + 1 < len(words) else None
            if nxt is None:
                continue
            after = (nxt.get("text") or "").strip().lower().rstrip(":.")
            if after not in tails:
                continue
            # Words of a sentence that merely follow each other are not a label, and neither is
            # somebody else's number quoted in a remark (see _SOMEBODY_ELSES).
            if not _side_by_side_or_stacked(tok, nxt) or _after_a_possessive(words, i):
                continue
            # The label's own box - both words of it.
            lx0 = min(tok["x0"], nxt["x0"])
            lx1 = max(tok["x1"], nxt["x1"])
            ly1 = max(tok["y1"], nxt["y1"])
            ly0 = min(tok["y0"], nxt["y0"])

            def below(c: dict) -> bool:
                # Starts under the label's band, within about one table row of it, and shares
                # the label's column.
                return (ly1 - 0.004 <= c["y0"] <= ly1 + 0.06
                        and c["x0"] < lx1 + 0.02 and c["x1"] > lx0 - 0.02)

            def right(c: dict) -> bool:
                # Same band, just after the label - and CLOSE, or the next column's value
                # (three columns over) would answer for this one.
                return (abs(c["y0"] - ly0) < 0.012
                        and lx1 <= c["x0"] <= lx1 + 0.15)

            for pick in (below, right):
                hits = [c for c in words
                        if c is not tok and c is not nxt
                        and looks_like_invoice_number(c.get("text", "")) and pick(c)
                        and not _labelled_as_other_id(c, words)]
                if hits:
                    hits.sort(key=lambda c: (round(c["y0"], 3), c["x0"]))
                    key = normalise_key(hits[0]["text"].strip().strip(":,;."))
                    if len(key) >= MIN_KEY_LEN:
                        return key
    except Exception:  # noqa: BLE001 - geometry is a bonus, never a hard dependency: a token
        # dict missing a coordinate must cost the layout read, not the classification.
        pass
    return None


def _after_a_possessive(words: list[dict], i: int) -> bool:
    """Is word `i` introduced as somebody else's ("Sansera's Invoice")? See _SOMEBODY_ELSES."""
    return i > 0 and bool(_SOMEBODY_ELSES.search((words[i - 1].get("text") or "").strip()))


def _side_by_side_or_stacked(a: dict, b: dict) -> bool:
    """Are these two words one printed label: on one line next to each other ("Invoice No"), or
    one under the other in a narrow heading ("Invoice" / "No")? A remark that breaks after
    "Sansera's Invoice" and starts its next line with "No 491487995, ..." is neither - read as a
    label it gave the last page of a 3-page invoice a number of its own, and the page became a
    second invoice (JOB-2969BD and three more Richport invoices, Dec 2026)."""
    if abs(a["y0"] - b["y0"]) < 0.012:
        return True
    return (0 < b["y0"] - a["y0"] <= 0.03
            and b["x0"] < a["x1"] + 0.01 and b["x1"] > a["x0"] - 0.01)


def _value_beside_hash_label(words: list[dict]) -> str | None:
    """The number printed with "INVOICE#:" / "Invoice # ...", one word or two.

    No other rule knows the "#". Tokyo Electron Device prints "INVOICE#:  80221502" in the corner
    and the title "INVOICE" in the middle, so the one-word rule below read what stands under the
    TITLE: the buyer's code on page 1 (B9071900Z), the ship-to code on page 2 (1100105442). Two
    "numbers", so one 2-page invoice was entered as two (MAA/AI/39708/26-27, 29 Dec 2026)."""
    try:
        for i, tok in enumerate(words):
            text = (tok.get("text") or "").strip().lower().rstrip(":.")
            end = tok
            if text == "invoice" and i + 1 < len(words):
                nxt = words[i + 1]
                if ((nxt.get("text") or "").strip().rstrip(":.") != "#"
                        or abs(nxt["y0"] - tok["y0"]) >= 0.012):
                    continue
                end = nxt
            elif text != "invoice#":
                continue
            got = _value_right_of([w for w in words if w is not tok and w is not end],
                                  end["x1"], tok["y0"])
            if got:
                return got
    except Exception:  # noqa: BLE001 - geometry is a bonus, never a hard dependency.
        pass
    return None


# The invoice-number label written SHORT, and where its number sits:
#   "Comm. Inv."           a column heading, number UNDER it. Vishay (JOB-A0D519) prints three
#                          invoices in one PDF, one per page, each numbered under "Comm. Inv. /
#                          Delivery Note". No page carries "Invoice No", so the only label the
#                          layout read could see was the title "COMMERCIAL INVOICE" - and the
#                          value under THAT is the Purchase Order number. Read that way, two
#                          different invoices for the same PO would be one.
#   "Inv No:" / "Inv #"    an inline label, number to its RIGHT ("INV NO: IY26110509" - four of
#                          those in one PDF on MAA/AI/34368/26-27 were read as one invoice).
#                          Looking under it first found the address or payment terms below.
_SHORT_INVOICE_LABELS = (
    (frozenset({"comm", "commercial"}), frozenset({"inv"}), ("below", "right")),
    (frozenset({"inv"}), frozenset({"no", "number", "nr", "#"}), ("right", "below")),
)


def _label_word(text: str | None) -> str:
    """A label word compared on its letters only: the OCR splits "Comm. Inv. /" into
    "Comm" "." "Inv" "." "/" on one page and glues "Inv./Delivery" together on the next."""
    t = (text or "").strip().lower()
    if t == "#":
        return t
    m = re.search(r"[a-z0-9]+", t)
    return m.group(0) if m else ""


def _value_right_of(words: list[dict], lx1: float, ly0: float) -> str | None:
    """The value printed after an inline label, put back together: the OCR hands
    "AFY26-D395" over as "AFY26" "-" "D395" and "SQT-2026111101" as "SQT" "-" "2026111101", and
    the first piece alone ("AFY26") would be the same for every invoice in that series. Pieces
    are joined while they touch; a real space starts the next candidate."""
    line = sorted((c for c in words if abs(c["y0"] - ly0) < 0.012 and c["x0"] >= lx1 - 0.002),
                  key=lambda c: c["x0"])
    segments: list[list[dict]] = []
    for c in line:
        if not re.search(r"[A-Za-z0-9]", c.get("text") or "") and not segments:
            continue                                     # the label's own ":" / ".:"
        if segments and c["x0"] - segments[-1][-1]["x1"] <= 0.004:
            segments[-1].append(c)
        else:
            segments.append([c])
    for seg in segments:
        if seg[0]["x0"] > lx1 + 0.15:                    # too far over: the next column
            break
        value = "".join((c.get("text") or "").strip() for c in seg).strip(":,;.-/")
        if looks_like_invoice_number(value):
            key = normalise_key(value)
            if len(key) >= MIN_KEY_LEN:
                return key
    return None


def _value_under_short_invoice_label(words: list[dict]) -> str | None:
    """The number printed with "Comm. Inv." / "Inv. No" / "Inv #" (see _SHORT_INVOICE_LABELS)."""
    try:
        keyed = [(w, _label_word(w.get("text"))) for w in words]
        keyed = [(w, k) for w, k in keyed if k]          # the lone "." and "/" tokens drop out
        for (a, ka), (b, kb) in zip(keyed, keyed[1:]):
            order = next((o for first, second, o in _SHORT_INVOICE_LABELS
                          if ka in first and kb in second), None)
            if order is None:
                continue
            # Both words on ONE line, side by side - not "Comm" ending one line and "Inv"
            # starting the next.
            if abs(a["y0"] - b["y0"]) >= 0.012 or not (a["x0"] <= b["x0"] <= a["x1"] + 0.05):
                continue
            lx0, lx1 = min(a["x0"], b["x0"]), max(a["x1"], b["x1"])
            ly0, ly1 = min(a["y0"], b["y0"]), max(a["y1"], b["y1"])

            def below(c: dict) -> bool:
                return (ly1 - 0.004 <= c["y0"] <= ly1 + 0.06
                        and c["x0"] < lx1 + 0.02 and c["x1"] > lx0 - 0.02)

            for where in order:
                if where == "right":
                    got = _value_right_of(words, lx1, ly0)
                    if got:
                        return got
                    continue
                hits = [c for c in words
                        if c is not a and c is not b
                        and looks_like_invoice_number(c.get("text", "")) and below(c)
                        and not _labelled_as_other_id(c, words)]
                if hits:
                    hits.sort(key=lambda c: (round(c["y0"], 3), c["x0"]))
                    key = normalise_key(hits[0]["text"].strip().strip(":,;."))
                    if len(key) >= MIN_KEY_LEN:
                        return key
    except Exception:  # noqa: BLE001 - geometry is a bonus, never a hard dependency.
        pass
    return None


# Words that turn a bare "Invoice" into a DIFFERENT label. "Invoice Date" sits in the same
# little header table as "Invoice", and the value beside IT is the date - reading that would
# hand every page of every supplier the same wrong key, which is worse than reading nothing.
_NOT_THE_NUMBER = frozenset({"date", "dt", "dated", "value", "total", "amount", "currency",
                             "to", "from", "address", "type"})


# "4,562,353.91INR" under a title is a line's amount (JOB-977138, page 2), never the number.
_AN_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?[A-Za-z]{0,3}")


def _value_beside_bare_label(words: list[dict], head: str, under: bool = True) -> str | None:
    """The number printed beside - or under - a ONE-word label, e.g. "Invoice  94286287".

    Only ever reached once every two-word label has failed (see invoice_number_from_tokens),
    so a page carrying "Invoice No" keeps reading exactly as it did. `right` is tried before
    `below` here, the opposite of the two-word rule: a one-word label is almost always a
    table cell with its value in the next cell across, not a heading with a column under it.

    looks_like_invoice_number does the rest of the work - it is what stops the date beside
    "Invoice Date", or the word after the title "COMMERCIAL INVOICE AND PACKING LIST", being
    taken for a number.

    `under=False` reads only beside the label (see _number_is_only_under_the_title).
    """
    try:
        for i, tok in enumerate(words):
            if (tok.get("text") or "").strip().lower().rstrip(":.") != head:
                continue
            if _after_a_possessive(words, i):
                continue
            nxt = words[i + 1] if i + 1 < len(words) else None
            if nxt is not None and (
                    (nxt.get("text") or "").strip().lower().rstrip(":.") in _NOT_THE_NUMBER):
                continue
            lx0, lx1 = tok["x0"], tok["x1"]
            ly0, ly1 = tok["y0"], tok["y1"]

            def right(c: dict) -> bool:
                # Same band, just after the label, and CLOSE - far enough away and it is the
                # next column's value answering for this one.
                return abs(c["y0"] - ly0) < 0.012 and lx1 <= c["x0"] <= lx1 + 0.15

            def below(c: dict) -> bool:
                return (ly1 - 0.004 <= c["y0"] <= ly1 + 0.06
                        and c["x0"] < lx1 + 0.02 and c["x1"] > lx0 - 0.02)

            for pick in (right, below) if under else (right,):
                hits = [c for c in words
                        if c is not tok
                        and looks_like_invoice_number(c.get("text", "")) and pick(c)
                        and not _AN_AMOUNT.fullmatch(c["text"].strip().strip(":;."))
                        and not _labelled_as_other_id(c, words)]
                if hits:
                    hits.sort(key=lambda c: (round(c["y0"], 3), c["x0"]))
                    key = normalise_key(hits[0]["text"].strip().strip(":,;."))
                    if len(key) >= MIN_KEY_LEN:
                        return key
    except Exception:  # noqa: BLE001 - geometry is a bonus, never a hard dependency.
        pass
    return None


# "<Somebody>'s Invoice No ..." names ANOTHER party's paperwork, never the number of the page
# it is printed on. JOB-2969BD's third page is the totals page of a 3-page invoice and ends
# with
#
#     Remarks :Sansera's Invoice
#     No 491487995, 4914225207, 4914177077, 4914160311, 4914789748, 4914248278, 4914872157.
#
# - the customer's own seven invoice numbers, quoted in a remark. The reader took the first of
# them as the page's number, split_claim_pages_by_invoice_number then saw a NEW number partway
# through the claim and cut the invoice in two, and the totals page arrived on the job as a
# second Invoice carrying the same document name and the same invoice.
#
# Only the possessive is refused, not a list. A caption CAN legitimately name several numbers:
# BLR/AE/1927's packing list prints 'INVOICE NO : 26U2-07082,26U2-07083,26U2-CN00160' and
# covers all three, and refusing that would leave it paired with no invoice at all. Measured
# over 5,449 production documents: this changes 4, every one of them the quoted remark above.
_SOMEBODY_ELSES = re.compile(r"[A-Za-z0-9][\u2019']s\s*$")


def _is_another_partys_invoice(text: str, start: int) -> bool:
    """True when the caption just matched is introduced as somebody else's - the possessive
    immediately before it ("Sansera's Invoice No")."""
    return bool(_SOMEBODY_ELSES.search(text[max(0, start - 40):start]))


def extract_invoice_number_from_text(doc_type: str, text: str) -> str | None:
    """The invoice number a claim's own pages carry, read directly off their raw OCR text -
    used to decide whether two claims (from the same file or different ones) belong in the
    SAME Invoice/PackingList document or different ones. Never written anywhere as the job's
    own real extracted value - that still comes from the ordinary field-extraction pipeline,
    same prompts and same accuracy as today, untouched by this. Returns None (never groups/
    splits) when nothing matches - a Smart Upload that cannot read a number off the page falls
    back to today's one-claim-one-document behavior rather than guessing."""
    for pattern in _INVOICE_NUMBER_PATTERNS.get(doc_type or "", []):
        # Every match, not just the first: where a header row runs into a value row the first
        # capture is the NEXT column's label ("Invoice No: Invoice Date: ..."), and taking it
        # is worse than finding nothing - the same wrong word comes off every page, so two
        # different invoices read as one. Skip anything that cannot be a number and keep
        # looking; still returns None when none of them can be, exactly as before.
        for m in re.finditer(pattern, text or "", re.IGNORECASE):
            if not looks_like_invoice_number(m.group(1)):
                continue
            # Somebody else's number, quoted in a remark - see above. Keep looking rather
            # than giving up: the page may print its own number elsewhere.
            if _is_another_partys_invoice(text or "", m.start()):
                continue
            key = normalise_key(m.group(1))
            if len(key) >= MIN_KEY_LEN:
                return key
    return None


# Characters a reader mixes up, and the length at which one such difference is safe to
# forgive. Digit-for-digit pairs are deliberately absent: 505 and 506, or 121016527 and
# 121016524, are DIFFERENT invoices, not a misreading, and merging them would fold one
# invoice's product lines onto the other's in the ERP.
_CONFUSABLE = (frozenset("IJ"), frozenset("I1"), frozenset("L1"), frozenset("O0"),
               frozenset("S5"), frozenset("B8"), frozenset("G6"), frozenset("Z2"),
               frozenset("UV"), frozenset("QO"), frozenset("DO"), frozenset("CG"))
MIN_CONFUSABLE_LEN = 6


def _one_confusable_apart(a: str, b: str) -> bool:
    """Same length, differing in exactly one place, and that difference is a pair a reader
    confuses - 'SIPE2627136' against 'SJPE2627136'. Short keys are left alone: among three or
    four characters one difference is most of the number.

    NEVER the last character. Suppliers number a shipment's invoices as a series - MAA/AI/37997
    carries RAP-E-NOL26063-A, -B, -C and -D, one invoice per letter - and across 120 days of
    production 960 pairs of invoices on one job differ in nothing but that final character. A
    series that reached -C and -G, or -D and -O, would otherwise be read as one invoice and
    fold one's product lines onto the other's in the ERP. A misread lands anywhere; a series
    marker is on the end.
    """
    if len(a) != len(b) or len(a) < MIN_CONFUSABLE_LEN:
        return False
    diff = [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if len(diff) != 1 or frozenset(diff[0][1:]) not in _CONFUSABLE:
        return False
    return diff[0][0] != len(a) - 1


def same_number(a: str, b: str) -> bool:
    """Exact match, one number printed in full and the other abbreviated, or the two
    differing by a single confusable character.

    A packing list often prints 'INV NO: 505' where the invoice itself says 'E26000505'.
    Only a suffix counts, and only when the short form is long enough to be distinctive —
    a prefix match would make E26000505 and E26000507 the same document.

    The confusable case is JOB-16C78F (production, 14 Dec 2026): one invoice, read as
    SJPE/26-27/136 off one piece and SIPE/26-27/136 off another, became two invoices - the
    second carrying a page subtotal as its total. Reading the number off the page instead was
    measured and rejected: over 400 invoice documents the page disagrees with the AI 82 times
    and is usually the one that is wrong.
    """
    if a == b:
        return True
    if _one_confusable_apart(a, b):
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= MIN_KEY_LEN and len(short) < len(long) and long.endswith(short)


def page_invoice_number(doc_type: str, text: str, tokens: list[dict] | None = None) -> str | None:
    """One page's invoice number: off the layout when the page's tokens are to hand, else off
    the flat text. The layout is tried FIRST because it is the only one of the two that can
    tell a label from the value printed under it."""
    return (invoice_number_from_tokens(doc_type, tokens)
            or extract_invoice_number_from_text(doc_type, text))


def _continues(before: str, text: str) -> bool:
    """Does the page print "k of N" right after a page printing "k-1 of N"?"""
    from app.core.page_counter import parse

    a, b = parse(before), parse(text)
    return bool(a and b and b[1] == a[1] and b[0] == a[0] + 1)


def _number_is_only_under_the_title(doc_type: str, tokens: list[dict] | None) -> bool:
    """Was the page's number taken from what stands under the bare word "Invoice" - usually the
    title? The weakest reading there is: a supplier's own number on some papers, on others the
    seller's postal code ("D-76669", Terex, JOB-DBFE25)."""
    return bool(invoice_number_from_tokens(doc_type, tokens)
                and not invoice_number_from_tokens(doc_type, tokens, under_title=False))


def _shape(number: str | None) -> str:
    """How a number is built: "95160507" -> "99999999", "HB12" -> "AA99"."""
    return re.sub(r"[A-Z]", "A", re.sub(r"[0-9]", "9", normalise_key(number)))


def split_claim_pages_by_invoice_number(
    doc_type: str, page_texts: dict[int, str],
    page_tokens: dict[int, list[dict]] | None = None,
    numbers: dict[int, str] | None = None,
) -> list[list[int]]:
    """Split ONE classified claim's own pages into separate invoices, wherever the invoice
    number actually printed on them changes partway through.

    Found live on JOB-A58BCB: a single 40-page Invoice attachment held 20 separate two-page
    invoices back to back (a cover/address page, then a details page, repeating), each with
    its own distinct number. The page classifier has no reason to split this up front - every
    page equally looks like "an Invoice page" - so the whole 40 pages landed as ONE claim, and
    only the first invoice's number (and line items) ever made it onto the job; the other 19
    were silently never captured as documents of their own.

    This never GROUPS pages back together - that is assign_sets' own job, downstream, and it
    already does it correctly across however many claims (from this same file, or separate
    ones) end up sharing a number. This only ever draws a boundary where a NEW, genuinely
    different number is read directly off a page. A page with no number of its own (OCR noise,
    a blank-looking page, anything extract_invoice_number_from_text cannot read) stays
    attached to whichever invoice came immediately before it - it never starts a new group on
    its own, since that would turn one unreadable page into a phantom extra invoice. Nor does a
    page that prints "2 of 3" after "1 of 3" when its number has no label of its own: what stands
    under the title there is the seller's address as often as a number.

    `page_texts` is this claim's own pages only, keyed by their 1-based page number within the
    claim - never the whole file's text, which may hold several invoices at once (exactly the
    case this exists to split apart).

    `numbers` is what the AI read off each page's picture (scanned_invoice_numbers.ai_page_numbers),
    page -> number. Given, it comes first. For a page missing from it, what the text rules read
    counts only when it is built like the numbers the AI did read (JOB-28355D: seven invoices
    5502535312, 5502535325, ..., the AI answered for one page) - a plant code is not.
    """
    pages = sorted(page_texts)
    if len(pages) <= 1:
        return [pages] if pages else []
    groups: list[list[int]] = []
    current: list[int] = []
    current_number: str | None = None
    shapes = {_shape(n) for n in (numbers or {}).values()}
    for p in pages:
        tokens = (page_tokens or {}).get(p)
        number = page_invoice_number(doc_type, page_texts[p], tokens)
        if numbers and (p in numbers or _shape(number) not in shapes):
            number = numbers.get(p)
        if (not numbers and number and current and _continues(page_texts[current[-1]], page_texts[p])
                and _number_is_only_under_the_title(doc_type, tokens)):
            number = None
        # A continuation page that carries only the delivery number, already printed on the page
        # that began this document, is still that document (MAA/AI/39817's packing lists).
        if (numbers and number and current_number and len(number) >= MIN_CONFUSABLE_LEN
                and not same_number(number, current_number)
                and not page_invoice_number(doc_type, page_texts[p], tokens)
                and any(number in normalise_key(page_texts[q]) for q in current if q in numbers)):
            number = None
        if (
            number and current_number and current
            and not same_number(number, current_number)
        ):
            groups.append(current)
            current = []
        current.append(p)
        if number:
            current_number = number
    if current:
        groups.append(current)
    return groups


def assign_sets(files: list[dict]) -> dict[str, int | None]:
    """Work out which set each uploaded file belongs to.

    `files` is one dict per uploaded file, in upload order:
        {"id": ..., "template_document_id": ..., "file_index": int, "key": str | None}

    Returns file id -> set number (1-based), or None for a file that belongs to the job as a
    whole rather than to one invoice — a single bill of lading covering all three invoices is
    the ordinary case, and it must NOT be forced into set 1.

    Sets are numbered by the order the keyed files were uploaded, so set 1 is the first
    invoice the operator attached, and that ordering carries through to the workbook.
    """
    # One file per slot is one set, full stop - there is nothing here TO pair. This has to be
    # checked before anything about the invoice-number keys, not only when none of them exist:
    # a packing list's own "Invoice No"-captioned field sometimes reads a different reference
    # than the invoice's own (a packing-list number under a similar caption, an OCR slip, a
    # genuinely different internal reference), without the two documents being unrelated. Found
    # live: exactly that mismatch split a single-invoice job's own invoice and packing list into
    # two fake sets, so every "Invoice vs Packing List" cross-check compared a real value against
    # nothing on the other side and came back a wall of false "Missing" results.
    if all(_count(files, f) == 1 for f in files):
        return {f["id"]: 1 for f in files}

    keyed = [f for f in files if f.get("key")]

    # Sets are numbered in the order the INVOICES were attached — not the order files
    # happened to arrive across all slots, which would let a packing list uploaded first
    # decide that invoice 507 is set 2. The invoice slot is the one carrying the most
    # numbers; ties go to whichever slot the template lists first, which is the order
    # `files` arrives in. Falls back to the slot with the most FILES (keyed or not) when
    # nothing is keyed at all - still the best guess at "the invoice slot", and needed below
    # regardless of whether anything could be keyed.
    order: list[str] = []
    counts: dict[str, int] = {}
    for f in (keyed or files):
        tid = f.get("template_document_id")
        if tid not in counts:
            counts[tid] = 0
            order.append(tid)
        counts[tid] += 1
    primary = max(order, key=lambda t: (counts[t], -order.index(t)))

    if not keyed:
        out = {f["id"]: None for f in files}
        next_set = 0
        for f in sorted((x for x in files if x.get("template_document_id") == primary),
                        key=lambda f: (f.get("file_index") or 0)):
            next_set += 1
            out[f["id"]] = next_set
        # No pairing by split position here: on MAA/AI/37188's PDF the packing lists come in
        # the OPPOSITE order to their invoices (invoice 0 = -076, packing list 0 = -072's), so
        # "same position" would pair each with the wrong invoice. Unnumbered packing lists stay
        # whole-job, as they always have on this path.
        return out

    numbers: list[str] = []

    def _add(f):
        if not any(same_number(f["key"], n) for n in numbers):
            numbers.append(f["key"])

    for f in sorted((x for x in keyed if x.get("template_document_id") == primary),
                    key=lambda f: (f.get("file_index") or 0)):
        _add(f)
    # A number that appears only outside the primary slot still deserves a set of its own,
    # rather than being dropped — an extra packing list with no invoice is a real situation
    # and the operator needs to see it, not lose it.
    for f in sorted((x for x in keyed if x.get("template_document_id") != primary),
                    key=lambda f: (f.get("file_index") or 0)):
        _add(f)

    out: dict[str, int | None] = {}
    for f in files:
        key = f.get("key")
        if not key:
            out[f["id"]] = None
            continue
        hits = [i for i, n in enumerate(numbers, start=1) if same_number(key, n)]
        # Ambiguous is unpaired. Better to say "this one needs a look" than to guess.
        out[f["id"]] = hits[0] if len(hits) == 1 else None

    # A file in the PRIMARY (invoice-carrying) slot is never "the whole job" the way a lone
    # Bill of Lading can be - it is one specific invoice, uploaded as its own file, same as
    # every other file in that slot. If its own invoice number could not be read at all (or
    # read ambiguously), that is a reason to say so loudly elsewhere, never a reason to let it
    # share set=None with a genuinely-unrelated document and have its product lines silently
    # collide with another invoice's - row 1 of invoice 2 is not row 1 of invoice 1's packing
    # list, no matter whose number failed to read. Found live on a 3-invoice job where only
    # the first invoice's number read cleanly: the other two both landed on set=None, and
    # every per-row field (CTH, container type, ...) for one of them silently lost its slot to
    # the other, because both were asking for "row 1" under the same set key.
    #
    # Each gets its own, NEW set number, in upload order - after every number already assigned
    # above - so a genuinely-shared document (a BL with no key, not in this slot) is completely
    # unaffected and keeps meaning exactly what it always has: unpaired.
    next_set = len(numbers)
    for f in sorted((x for x in files if x.get("template_document_id") == primary),
                    key=lambda f: (f.get("file_index") or 0)):
        if out.get(f["id"]) is None:
            next_set += 1
            out[f["id"]] = next_set
    # LAST, so every invoice already has its final set number - including the ones just given
    # one above, which an unkeyed packing list beside them should still be able to join.
    _pair_orphans_by_source(files, out)
    return out


def _pair_orphans_by_source(files: list[dict], out: dict[str, int | None]) -> None:
    """Give a per-invoice document that could not be keyed the set of the invoice it was cut
    out beside.

    Sets are paired by invoice NUMBER. A packing list that prints no readable invoice number
    gets no key, so it lands on set=None - unpaired - even when it plainly belongs to one
    invoice. Its fields then land nowhere: the invoice's own set shows only the invoice's
    half, which on screen reads as "the second invoice shows fewer fields than the first".

    Live, BLR/AI/3993/26-27 (production). One PDF split into three invoices:

        fidx=0  Invoice  set=1   InvoiceNo 5001457558     Packing List set=1
        fidx=1  Invoice  set=2   InvoiceNo 5001457557     Packing List set=None  <- 4 pages, no number read
        fidx=2  Invoice  set=3   InvoiceNo 5001457556     Packing List set=3

    Set 2 came out with 9 filled fields where sets 1 and 3 had 17-18 - the missing ones (Net
    Weight, Net Weight Unit, package_count) are exactly the packing list's.

    Two things must both hold before anything is paired, and together they are what make this
    safe rather than a guess:

    * SAME SOURCE FILE AND SAME SPLIT POSITION. `name` is the uploaded file and `file_index`
      is the splitter's own ordering within a slot, so an Invoice and a Packing List sharing
      both came out of the same chunk of the same PDF. Where `name` falls back to a per-slot
      label ("Invoice #2" vs "Packing List #2") the names simply never match and nothing is
      paired - it fails closed.
    * BOTH SIDES ARE PER-INVOICE DOCUMENTS (GROUPABLE_DOC_TYPES). An Air Waybill, a Bill of
      Lading or a Freight Certificate covers the WHOLE job - forcing one into set 1 would
      stop its values applying to the other invoices, which is the very thing assign_sets'
      own docstring warns about. Measured on 14 days of production: without this restriction
      28 whole-job documents would have been wrongly pulled into a single set.

    Ambiguity is left alone: if the mates point at more than one set, nothing is decided.
    """
    for f in files:
        if out.get(f["id"]) is not None:
            continue
        if (f.get("doc_type") or "") not in GROUPABLE_DOC_TYPES:
            continue
        source = f.get("name")
        if not source:
            continue
        mates = {
            out[g["id"]]
            for g in files
            if g is not f
            and out.get(g["id"]) is not None
            and (g.get("doc_type") or "") in GROUPABLE_DOC_TYPES
            and g.get("template_document_id") != f.get("template_document_id")
            and g.get("name") == source
            and (g.get("file_index") or 0) == (f.get("file_index") or 0)
        }
        if len(mates) == 1:
            out[f["id"]] = mates.pop()


def _count(files: list[dict], f: dict) -> int:
    return sum(1 for x in files if x.get("template_document_id") == f.get("template_document_id"))


def describe_sets(files: list[dict], sets: dict[str, int | None]) -> list[str]:
    """Plain-English lines for the run log, so an operator can see what was paired with what
    without opening the database."""
    lines: list[str] = []
    numbered = sorted({v for v in sets.values() if v})
    for n in numbered:
        members = [f for f in files if sets.get(f["id"]) == n]
        names = ", ".join(str(f.get("name") or f["id"][:8]) for f in members)
        lines.append(f"set {n}: {names}")
    loose = [f for f in files if sets.get(f["id"]) is None]
    if loose:
        names = ", ".join(str(f.get("name") or f["id"][:8]) for f in loose)
        lines.append(f"whole job (not tied to one invoice): {names}")
    return lines
