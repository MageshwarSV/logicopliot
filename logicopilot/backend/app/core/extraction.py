"""Extraction engine — pulls configured field values out of an UNSEEN document.

At configure-time (the wizard) each field got a both-mode profile: a list of caption
variations + a semantic description + an extraction prompt. At run-time (a Job) the
operator uploads a real document whose layout/captions may differ. We OCR it once, then
ask OpenAI to read the field values out of that OCR text using the per-field prompts —
so a value captioned "Waybill No" on the new doc is still found for a field the admin
marked next to "Seaway Bill of Lading No".

One OpenAI call per document (all its fields batched) keeps it cheap and coherent.
"""

import base64
import datetime as _dt
import functools
import json
import logging
import math
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core.config import get_settings
from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params
from app.core.tariff_codes import TARIFF_CODE_SYNONYMS, is_tariff_code_field

logger = logging.getLogger(__name__)

MAX_VISION_PAGES = 6
#: A longer document prints its totals on the last page: those are read with the first six.
#: JOB-827577 and JOB-277848 (30 Dec 2026): invoices of 8 and 7 pages whose total was never seen -
#: every invoice of 7 or more pages came without one, and the ERP refused the entry.
LAST_VISION_PAGES = 2
#: How many page pictures go into ONE line-item call.
#:
#: This was 1 for a few hours on 7 Dec 2026, on a measurement that a repeat run destroyed.
#: Reading a page at a time looked like it recovered a 4-page Allison invoice's lost rows
#: (15 -> 46). Run three times on the SAME four pages it gives 91, 15 and 93 rows - and one
#: call gives 30, 34 and 33. The model simply does not read that document the same way twice,
#: and splitting the pages makes the swing WIDER, not narrower. A reading that lands anywhere
#: between 15 and 93 rows is not a reading to build on, so this is back where it was until
#: something actually steadies it.
#: Tried at 1 on 7 Dec 2026 and withdrawn twice. Reading a page at a time DOES find lines the
#: single call never returns (92 of them against 15), but it does not find the same ones twice:
#: three runs on the same four pages gave 49, 95 and 32 rows, and that is with the turn retry
#: below helping. One call gives 15 complete rows nearly every time - short, but the same
#: every time, which is what an operator can actually check. Short and steady beats long and
#: different, until something makes the long read repeatable.
VISION_PAGES_PER_CALL = MAX_VISION_PAGES
#: The numeric columns a real line item carries. A page that returns rows which almost all
#: LACK these has not been read properly - the values are on the page, the reader just could
#: not line them up. Measured on a sideways Allison page: 32 rows, 21 quantities as it is;
#: turned upright, 28 rows and 28 quantities.
ROW_NUMERIC_LABELS = ("item_quantity", "product_quantity", "quantity", "item_unit_price")
#: Below this share of rows carrying a number, a page is read again turned.
ROW_NUMERIC_FLOOR = 0.5
#: Below this share, a SINGLE page is read again turned. Far stricter than the floor above,
#: and deliberately so: a correct read of an Allison page sits at 41%, because the invoice
#: genuinely prints case-breakdown lines that carry no price or quantity of their own. Judging
#: one page by the 50% floor would turn a page that was read perfectly well. What a sideways
#: page actually looks like is not 41% but ZERO - measured on JOB-2BE49C, page 2 came back
#: with 58 rows and not one number on any of them, page 5 with 10 rows and the same. A page
#: that returns rows and NO numbers at all has been read down the image instead of along the
#: table, and that is the only case worth paying a call to turn.
ROW_TURN_FLOOR = 0.05
#: A turned read must keep at least this share of the lines it replaces. Numbers alone used to
#: decide, and on JOB-845C0E that bought them at the price of the page: "12 row(s) with numbers
#: on 100% of them, instead of 31 row(s) on 0%". Nineteen real lines traded away to win on a
#: measure that only counts the ones still standing. A turn that genuinely reads the page keeps
#: its lines - page 2 of JOB-2BE49C goes from 58 rows to 53, not to 12.
ROW_TURN_KEEPS_LINES = 0.8
#: The quarter turns tried on such a page, in order. BOTH directions, because a scanned page
#: can lie either way and only one of them reads:
#:
#:     JOB-2BE49C invoice page 2      as-is   0 rows,   0% numbers
#:                                    270     0 rows,   0% numbers
#:                                    90     53 rows, 100% numbers, 238,349.85
#:
#: That page holds HALF that invoice - page 1 reads 182,569 and page 2 another 238,350
#: against the 421,119 the invoice prints. Trying only 270, as this did until 8 Dec 2026, left
#: every page that lies the other way unread, and the job filed about half its goods.
#:
#: The second turn costs a call only on a page that returned NO numbers at all and was not
#: rescued by the first, and each turn is kept only if it reads better than what it replaces.
ROW_RETRY_TURNS = (270, 90)
#: Kept as the name the older call sites use.
ROW_RETRY_TURN = ROW_RETRY_TURNS[0]


def _normalize(value: str | None) -> str:
    """Case/space/punctuation-insensitive form for comparison."""
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _tokens(value: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (value or "").lower()))


def _is_numeric_value(value: str | None) -> bool:
    """True when the value is dominated by digits — weights, prices, counts, IDs —
    as opposed to a name/address that merely contains a number.

    A run of three or more letters disqualifies it, however digit-heavy the rest looks.
    "1A000001550A - 38-6x24x3-7_shield-cover" is 55% digits and was being treated as a
    quantity, so it was compared number-list against number-list and reported as a mismatch
    of the very same part it describes. Codes ("1A000001550A", "CH20261122") and measurements
    ("654.320") have no such run and still take the strict numeric path.
    """
    alnum = _normalize(value)
    if not alnum:
        return False
    if re.search(r"[a-z]{3,}", alnum):
        return False
    digits = sum(c.isdigit() for c in alnum)
    return digits / len(alnum) >= 0.5


def _numbers(value: str | None) -> list[float | str]:
    # A leading "-" counts as a sign only when it is NOT itself preceded by a letter/digit/
    # underscore - the negative lookbehind is what keeps "INV-2026-001" reading as [2026,
    # 1], the same two positive numbers it always has, rather than [-2026, -1] the moment
    # minus-sign support was added: those hyphens are separators inside an identifier, not
    # a sign, and the one thing telling the two apart is what sits immediately before the
    # "-". A genuine negative ("-50.00", or one appearing after a space/colon/anything
    # else that isn't a word character, as in "Adjustment: -50.00") is unaffected. Found
    # live: compare_values("-50", "50") read as a match, and numeric_total(["-50", "50"])
    # came out 100.0 instead of 0.0 - any credit-note/adjustment figure with a minus sign
    # was silently losing it.
    raw = re.findall(r"(?<!\w)-?\d+(?:\.\d+)?", (value or "").replace(",", ""))
    out: list[float | str] = []
    for x in raw:
        try:
            out.append(float(x))
        except ValueError:
            out.append(x)
    return sorted(out, key=str)


# Tried in order; the first that parses the WHOLE string wins. "%d/%m/%Y" (day first) is
# tried before "%m/%d/%Y" - this app's documents are Indian/international customs
# paperwork, where day-first is the house convention, and a day-first reading is tried
# first so an ambiguous date like 08/09/2026 resolves the same way this tenant's own
# invoices and packing lists already agree on. "%m/%d/%Y" only ever gets used for a value
# day-first can't parse at all (e.g. 04/17/2026 - no 17th month).
_DATE_FORMATS = (
    "%d-%b-%Y", "%d-%B-%Y", "%d-%b-%y", "%d-%B-%y",
    "%Y-%m-%d",
    "%d/%m/%Y", "%d/%m/%y",
    "%d.%m.%Y", "%d.%m.%y",
    "%m/%d/%Y",
)


# Cached because this runs on every cross-document comparison, on every job, every time the
# Jobs list or a job's own page is viewed - not just once at extraction time. Found live
# (2026-11-03, via a production thread dump) piling up dozens of threads at once, all inside
# datetime.strptime(): CPython's own _strptime module serializes every call in the whole
# process through one shared lock to build its format cache, so many threads parsing dates
# at the same moment queue up behind each other instead of running in parallel - exactly the
# kind of site-wide stall this was causing. The SAME date string (an invoice date shared
# across several documents in one shipment, or across many jobs from the same customer) is
# common enough that caching cuts most of this at the source; the lock itself is unchanged,
# but calls that repeat a value seen before never reach it at all.
@functools.lru_cache(maxsize=8192)
def _parse_date(value: str | None) -> _dt.date | None:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            parsed = _dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.date()
    return None


# A field naming a COMPANY - Consignee, Exporter, Supplier Name/Address, and the like - as
# opposed to a description, dosage, or part code, where a changed word or number inside
# otherwise-similar text is exactly the disagreement compare_values must catch. Matched by
# what the label MEANS, the same way doc_sets.py's INVOICE_LABELS is, so this works for any
# template naming a party field this way - not just the ones seen so far.
_PARTY_LABEL_HINTS = (
    "consignee", "exporter", "importer", "shipper", "supplier", "buyer", "seller",
    "notify party", "party name", "company name", "manufacturer", "address",
)


def is_party_field(label: str | None) -> bool:
    key = (label or "").lower()
    return any(hint in key for hint in _PARTY_LABEL_HINTS)


def compare_values(a: str | None, b: str | None, *, party: bool = False) -> str:
    """Returns one of: 'missing' | 'match' | 'review' | 'mismatch'.
    - missing:  the field is absent on one/both documents (nothing to compare);
    - match:    identical (ignoring case/format) or numeric-equal or clearly the same text;
    - review:   text is *almost* the same — operator decides whether to accept;
    - mismatch: numeric values differ, or the text is clearly different.

    `party=True` (see is_party_field) is for a company-name/address field specifically: two
    documents rarely transcribe a company's full name-and-address block identically - one
    adds a plot number, a state, a suffix the other doesn't print - and scoring that the same
    way as a description would count the extra, legitimate detail AGAINST the match. The
    overlap is measured against the SHORTER side's own word count instead of the combined
    union, so a value that is genuinely CONTAINED within the other (plus extra detail) still
    counts as the same party. Never applied outside a party field: a changed dosage number
    inside otherwise-similar text ('35mg' vs '70mg') scores just as high by this same
    arithmetic, which is exactly the disagreement the ordinary Jaccard score exists to catch.
    """
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return "missing"
    # _normalize strips ALL punctuation, including a leading minus sign - "-50" and "50"
    # would otherwise reach the equality check right below as the identical "50" and
    # incorrectly report "match", losing a credit-note/adjustment figure's sign entirely.
    # Checked first, and narrowly: only when exactly one side actually starts with a minus
    # (so "-50" vs "-60", where the shortcut below was never going to fire wrongly in the
    # first place, is untouched, and an ordinary hyphenated identifier like "INV-2026-001"
    # or a date is unaffected either way, since this only ever returns early when both
    # sides are ALSO classified as numeric).
    if ((a or "").strip().startswith("-") != (b or "").strip().startswith("-")
            and _is_numeric_value(a) and _is_numeric_value(b)):
        return "match" if _numbers(a) == _numbers(b) else "mismatch"
    if na == nb:
        return "match"

    # A date written two different ways is not a disagreement about WHAT it is, only about
    # how it is typeset - '12-Aug-2026' and '2026-08-12' are the same date. Tried before the
    # numeric/text paths below: a normalised date is mostly digits and would otherwise be
    # compared digit-list against digit-list (or word against word) and reported as a
    # mismatch for no real reason. Only fires when BOTH sides parse as a real date - a value
    # that merely contains slashes or dashes without being a valid calendar date falls
    # through unaffected.
    da, db = _parse_date(a), _parse_date(b)
    if da is not None and db is not None:
        return "match" if da == db else "mismatch"

    # Numeric fields → strict: any differing digit is a mismatch.
    if _is_numeric_value(a) and _is_numeric_value(b):
        return "match" if _numbers(a) == _numbers(b) else "mismatch"

    # Text fields → graded by word overlap.
    if na in nb or nb in na:
        return "match"
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return "mismatch"
    shared = len(ta & tb)
    overlap = shared / min(len(ta), len(tb)) if party else shared / len(ta | tb)
    if overlap >= 0.8:
        return "match"
    if overlap >= 0.5:
        return "review"  # almost similar — let the operator accept or not
    return "mismatch"


def values_match(a: str | None, b: str | None) -> bool:
    return compare_values(a, b) == "match"


def numeric_total(values: list) -> float | None:
    """The sum of a column of plain numbers - a weight, a piece count, a quantity - or
    None if ANY value in it isn't one (a description, a part code - text has no sensible
    total).

    Two documents can legitimately itemize the same shipment at a different granularity:
    a bill of lading states one aggregate gross weight for the whole shipment; a weight
    list breaks the same shipment down per carton. The row COUNT is expected to differ
    there - it is not a disagreement - but the total each side implies should still
    agree, and that is what this is for.
    """
    total = 0.0
    found_any = False
    for v in values:
        if not _is_numeric_value(v):
            return None
        nums = _numbers(v)
        if not nums or not isinstance(nums[0], float):
            return None
        total += nums[0]
        found_any = True
    return total if found_any else None


# A packing list has no prices on it. Asked for a Rate and an Amount anyway - because the same
# field list was configured for both documents - the reader answered "$5.63" and "USD 63.00",
# neither of which appears anywhere on the page. It had produced a plausible number rather than
# admit the field was absent, and a plausible number is the worst possible answer: it goes into
# a customs declaration looking exactly like a real one.
ABSENT_MEANS_NULL = (
    "RETURN null WHEN THE FIELD IS NOT ON THIS DOCUMENT. This is not a failure - documents of "
    "different kinds carry different fields, and a packing list genuinely has no prices, no "
    "totals and often no HS code. Do not fill a field from a value that merely looks like the "
    "right shape. Do not compute one, do not add up a column, do not carry a value across from "
    "a field of a different meaning, and do not invent a plausible one. If you cannot point at "
    "the value printed on THIS page, the answer is null. A wrong value is far worse than none: "
    "it is read as fact and filed. "
    # TRIED AND REVERTED: a rule saying "a printed caption with an empty box beside it is
    # also null". It was aimed at an empty 'Marks and No.of Container' box on the export
    # invoice, which was being filled with 10 - the customer's line serial from the table
    # underneath. It did not fix that, and it broke a field that worked: 'marks and no',
    # whose LABEL resembles that same empty caption, started returning null on a document
    # where its value was plainly printed.
    #
    # The lesson is about where a fix belongs. These rules are shared by every field of every
    # template, so one that leans on how a label reads will misfire somewhere it was never
    # aimed. A document that genuinely does not carry a field should not have that field
    # marked on it - that is a template question, not a prompting one.
)

# 'CHENNAI Port', '( USD )', 'USD 5.54' - the value with a neighbouring caption stuck to it.
# The OCR text runs labels and values together in a two-column layout, so what sits beside a
# value on the page is not part of it.
ONLY_THE_VALUE = (
    "RETURN ONLY THE VALUE ITSELF. This document's OCR runs captions and values together, so "
    "strip any caption that has come along with it - its own or a neighbouring field's. "
    "'CHENNAI Port of Discharge' is 'CHENNAI'. '( USD )' is 'USD'. 'Invoice No E26000505' is "
    "'E26000505'. Keep a unit only when it is genuinely part of the value, as in a weight. "
    "Never return the surrounding sentence when a single value was asked for. "
    # A container line printed '1x 20GP CONTAINER   1020 KG   SNBU2369717' came back as
    # '2SNBU2369717' - the leading digit of the NEARBY count/size phrase ('1x20GP') got glued
    # onto the front of the real container number, which is always exactly 4 letters then 7
    # digits. Generalized: whenever a field's format is stated (a fixed length, a fixed
    # pattern), a candidate that runs longer or shorter than that shape almost always means a
    # neighbouring word or number was captured along with it, not that this value is an
    # exception to its own format.
    "WHEN A FORMAT IS GIVEN, MATCH IT EXACTLY. A container number is always 4 letters then 7 "
    "digits - never more, never fewer. Any other field with a stated length or pattern works "
    "the same way: an extra character stuck to either end is evidence it was fused with "
    "unrelated adjacent text (a count, a size, a neighbouring code), not a value that merely "
    "runs a little long. Trim a candidate back to its own stated shape rather than return it "
    "exactly as it happened to print. "
    # Asked for a Port of Loading's 5-character UN/LOCODE - the prompt's own worked examples
    # list included 'Hong Kong HKHKG' - the reader still answered 'HK', the port's 2-letter
    # COUNTRY code, one that happens to be the first two letters of its own longer UN/LOCODE.
    # This is the SAME shape of error as the container number above (an answer shorter than
    # its stated length), just in the other direction: not an extra character glued on, but a
    # more specific code truncated down to a shorter, more general one that merely starts the
    # same way.
    "THIS CUTS BOTH WAYS: an answer SHORTER than its stated length is just as wrong as one "
    "too long, and often means a more general code (a country code, a prefix) was returned in "
    "place of the specific one asked for. A field asking for a 5-character UN/LOCODE is never "
    "satisfied by a 2-character country code, even when the two happen to share their first "
    "letters - Hong Kong's UN/LOCODE is HKHKG, not HK; HK is only its country code. Always "
    "count the characters in what you are about to return against the stated length before "
    "answering."
)

# A voyage number printed 'O45E' (the LETTER O) came back as '045E' (the DIGIT 0) - one mark's
# own prompt already warned about exactly this ('keep it a letter, never rewrite it as the
# digit 0'), and it still happened. The same confusion recurs on any alphanumeric code, not
# only a voyage number, and repeating the warning inside one field's own prompt text was not
# enough to make it reliable - it needed to be said once, with authority, for every field.
# Said to the readers that look at a PICTURE of the page. A scanned invoice often lies on its
# side, and the failure that causes is specific and measurable: the reader follows the IMAGE
# down instead of the table across, so one "row" ends up holding values from several different
# rows. On JOB-F48C5F page 4 it put the PO number 86182453 into the material column where
# 29566063 belonged and lost most of the quantities - 14 of 32 rows had a material, 21 a
# quantity; the same page turned upright gave 28 of 28 with both.
#
# A few words in a call that is made anyway, so it costs nothing - tried before spending a
# second call on turning the page.
SIDEWAYS_PAGES = (
    "A PAGE MAY BE LYING ON ITS SIDE. A scanned page is often turned a quarter, so its "
    "printing runs from the bottom of the image to the top, or from the top to the bottom, "
    "instead of left to right. Read such a page as if you had turned it upright first. Its "
    "table still has rows, and a row's values still sit beside each other ALONG that row - "
    "they are simply drawn down the image instead of across it. Never take a line of the "
    "IMAGE for a row of the table: on a page lying on its side that collects one value from "
    "each of several different rows and returns them as though they belonged together. "
    "Follow the table's own rows, whichever way up the page is, and keep each row's values "
    "with each other. "
)

SUMMARY_PAGES_ARE_NOT_LINE_ITEMS = (
    "A SUMMARY PAGE IS NOT A TABLE OF PRODUCTS. A shipping document often ends with pages "
    "that TOTAL the goods rather than list them - a commodity summary adding each tariff code "
    "up, a weight summary, a list of purchase order numbers, a grand total. Their lines look "
    "like table rows and carry codes, weights and prices, but each one is the SUM of many "
    "products, not a product. Return NO rows at all from such a page. Tell them apart by what "
    "a line stands for: a product line names ONE article - a part number with its description "
    "- while a summary line names a CATEGORY (a tariff or commodity code, 'Foreign'/'Domestic', "
    "a weight class) and gives its total. "
    # The first wording of this rule also said "or if its lines add up to the whole
    # document's value". That silenced a page of REAL line items: JOB-2BE49C page 2 lists 53
    # products AND prints the invoice's grand total underneath them, and it went from 58 rows
    # to none at all. Nearly every line-item page of these invoices ends with a total.
    "A PAGE OF PRODUCTS IS STILL A PAGE OF PRODUCTS WHEN IT ENDS WITH A TOTAL. Most line-item "
    "pages print a running or grand total under the last row. Return that page's product rows "
    "as usual and leave only the total line out. A page is a summary ONLY when it has no "
    "product rows on it at all - when every line on it is a category and its total. "
)

LETTERS_ARE_NOT_DIGITS = (
    "IN ANY CODE OR REFERENCE NUMBER, NEVER SWAP A LETTER FOR A DIGIT THAT LOOKS SIMILAR, OR "
    "BACK. The letter O is not the digit 0, the letter I is not the digit 1, the letter S is "
    "not the digit 5, the letter B is not the digit 8, the letter Z is not the digit 2, and the "
    "letter G is not the digit 6 - in either direction. A voyage number, a reference code, a "
    "waybill number or any other identifier keeps exactly the letters and digits it was printed "
    "with. TECHNIQUE ONLY, not real data: a voyage number printed 'O45E' stays O45E, never "
    "045E - the first character is the LETTER O because it sits among other letters in a code, "
    "not the number zero, however similar the two look printed."
)

# The exact worked example inside one field's own prompt ('a date written 6/12/2026 means 6
# December 2026, NOT 12 June') was still answered backwards, AND in the wrong output format
# entirely - a per-field instruction repeated on several different date marks word-for-word
# was not enough on its own. Promoted to a shared, authoritative rule every date field gets,
# rather than depending on each mark's own prompt text carrying the same warning reliably.
DATE_DAY_FIRST_ISO = (
    "ANY DATE FIELD IS READ DAY FIRST, THEN MONTH, THEN YEAR, AND RETURNED AS YYYY-MM-DD. This "
    "applies whether the printed date uses a slash, a dash or a dot as its separator. TECHNIQUE "
    "ONLY, not real data: a date printed 6/12/2026 is the 6th of December 2026 - day 6, month "
    "12 - and is returned as 2026-12-06, never as 2026-06-06. When the first number is greater "
    "than 12 the order is unambiguous either way - use it as printed. Return the ISO form "
    "YYYY-MM-DD, not the original punctuation."
)

# The shared rules above are DEFAULTS - how GPT-5-mini effectively treated them: where a field
# carried its own instruction (Invoice Date "Write the date as DD-Mmm-YYYY"), it followed the
# field. gpt-6-luna does exactly what the shared text says, and the date rule used to say
# "whatever format the question's own wording uses" - so it returned 2026-11-18 for a field set
# to 18-Nov-2026 (JOB-5B0B6D). Said once, for every rule, in every extraction prompt.
FIELD_INSTRUCTIONS_WIN = (
    "\n\nTHE RULES ABOVE ARE GENERAL DEFAULTS FOR EVERY FIELD - THEY ARE NOT THE LAST WORD. "
    "Each field below can carry its own instruction: what to return, where on the document to "
    "look, which of several candidates to pick, and how to write the answer. Follow BOTH the "
    "general rules and the field's own instruction. Whenever the two say different things - "
    "about ANY of these, not only formats - the FIELD'S OWN INSTRUCTION WINS for that field, "
    "because it was written for that exact field and the general rule was not. TECHNIQUE ONLY, "
    "not real data: a field told 'write the date as DD-Mmm-YYYY' returns 25-Jun-2026, not the "
    "default YYYY-MM-DD; a field told 'return the name in uppercase' returns ACME LTD; a field "
    "told 'return the code only, without the country prefix' returns SHA, not CNSHA; a field "
    "told 'keep the thousands separators as printed' keeps them; a field told 'return N/A when "
    "it is not shown' returns N/A rather than null. A general rule applies to a field only where "
    "that field's own instruction says nothing about the same point."
)

# JOB-5B0B6D, a Danish invoice printing '1.450 PC   2,83 USD   4.103,50' (1450 pieces at 2.83 =
# 4103.50): read three times by the same model it came back '2,83' / '4.103,50' / '1.450' in
# one run and '2.83' / '4103.50' / '1450' in the next - nothing said which convention to
# return, and '2,83' was later read as 283. A shared rule, like the date one above; the
# arithmetic check after the rows are read (reconcile_row_numbers) settles what is still ambiguous.
NUMBERS_IN_STANDARD_FORM = (
    " EVERY QUANTITY, PRICE, AMOUNT, VALUE OR WEIGHT IS RETURNED IN STANDARD FORM: DIGITS, A DOT "
    "AS THE DECIMAL POINT, NO THOUSANDS SEPARATORS, NO COMMA ANYWHERE IN THE NUMBER. Many "
    "European documents print numbers the other way round - a dot (or a space) between the "
    "thousands and a COMMA as the decimal point. Work out the document's own convention from "
    "the document as a whole (amounts ending ',00' or ',50' use the comma as the decimal point) "
    "and convert. TECHNIQUE ONLY, not real data: on such a document '4.103,50' is returned "
    "4103.50, '2,83' is 2.83, '89,00' is 89.00, and a quantity printed '1.450' is 1450 - one "
    "thousand four hundred and fifty, never 1.45. On a document using the usual convention "
    "'1,450.00' is 1450.00. This is ONLY for quantities and money/weight values: a code, a part "
    "number, an HS/tariff code or a reference number keeps exactly the dots and digits printed."
)


_STD_NUMBER = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_EU_NUMBER = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?")


def number_readings(raw) -> list[str]:
    """Every standard-form reading ('4103.50') of one printed number. Usually one: '2,83' can
    only be European (a thousands comma is followed by three digits), '2.83' only standard,
    '4.103,50' only European. Two for '1.450' / '1,450' - 1450 or 1.45 - which only the
    arithmetic around it can settle. [] for anything that is not a plain number (a code, text)."""
    s = re.sub(r"[\s ]", "", str(raw or ""))
    out: list[str] = []
    if _STD_NUMBER.fullmatch(s):
        out.append(s.replace(",", ""))
    if _EU_NUMBER.fullmatch(s):
        eu = s.replace(".", "").replace(",", ".")
        if eu not in out:
            out.append(eu)
    return out


def _close(a: float, b: float) -> bool:
    # Line amounts are rounded to the cent and unit prices often to fewer places than the true
    # quotient - 1% (and two cents) absorbs that, never a factor-of-10/1000 misreading.
    return math.isclose(a, b, rel_tol=0.01, abs_tol=0.02)


# A quantity column printed in THOUSANDS. "10.000 KPC" is ten thousand pieces, and the price
# printed beside it is the price of a thousand of them - so the line reads 10,000 pieces at
# 0.00023 each, not 10 at 0.23. Both readings multiply out to the same amount, which is why
# nothing downstream can catch it: the line adds up perfectly either way, and only the printed
# unit says which it is.
#
# Found on JOB-74472F8C (Air Import, four Kamaya Electric PDF invoices plus the customer's own
# DSR sheet). The reader is CONSISTENT and consistently literal: all four PDFs came back
# exactly as printed - 10 @ 0.380000, 75.000 @ 0.300000, 60.0 @ 1.8, 156.000 @ 103.000000 -
# and not one of the 131 lines was converted. The already-converted figures on that job
# (10000 @ 0.00023) are not the reader's work at all: they come from
# "Kamaya Electric (M) Sdn Bhd DSR.xlsx", an Excel sheet read from its cells, where the
# customer had already listed pieces rather than KPC.
#
# So this is not a case of asking the model more firmly. The model reports the page faithfully,
# which is what it should do; turning a printed unit into a number is arithmetic, and
# arithmetic belongs here, where it happens the same way every time.
_KPC_QUANTITY = re.compile(r"(?<![\w.])([\d,]+(?:\.\d+)?)\s*KPC\b", re.IGNORECASE)
_PLAIN_NUMBER = re.compile(r"^[\d,]+(?:\.\d+)?$")
KPC_MULTIPLIER = Decimal(1000)


def _dec(raw) -> Decimal | None:
    try:
        return Decimal(str(raw).replace(",", "").strip())
    except (InvalidOperation, AttributeError, ValueError):
        return None


def _plain(d: Decimal) -> str:
    """A Decimal as digits, never as 1E-4 - these go straight into a text column and onto the
    screen, and an exponent there reads as a broken value."""
    s = format(d.normalize(), "f")
    return s if s != "-0" else "0"


def kpc_printed_lines(doc_text: str) -> tuple[set[Decimal], set[tuple[Decimal, Decimal, Decimal]]]:
    """What this document prints in KPC: the quantities, and (where the layout allows it) the
    whole quantity / price / amount triple.

    The triple comes from the two numbers printed after the KPC quantity, which is how every
    KPC invoice seen so far lays the row out:

        '     255.000 KPC'
        '0.300000'
        '76.50'

    A document whose layout does not do that still yields the quantities, which is the weaker
    of the two matches below."""
    quantities: set[Decimal] = set()
    triples: set[tuple[Decimal, Decimal, Decimal]] = set()
    lines = [ln.strip() for ln in (doc_text or "").splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        m = _KPC_QUANTITY.search(line)
        if not m:
            continue
        q = _dec(m.group(1))
        if q is None or q <= 0:
            continue
        quantities.add(q)
        nxt = [v for v in lines[i + 1:i + 3] if _PLAIN_NUMBER.match(v)]
        if len(nxt) == 2:
            p, a = _dec(nxt[0]), _dec(nxt[1])
            if p is not None and a is not None:
                triples.add((q, p, a))
    return quantities, triples


# What a page prints when the quantity column is in thousands. KPC is kilo-PIECES, so a
# converted line is counted in pieces - and `PIECES_CODE` is what the row's unit becomes, which
# is also what stops the conversion running twice: a row already converted no longer says KPC.
#
# KPC is deliberately NOT in a unit field's `fixed_options`: it is a reading of the page, not a
# code the ERP accepts, and it never survives this function. A customer whose ERP wants its own
# code (Flextronics asked for NOS on 15 Dec 2026) still gets it - the fixed-value skills run
# later, and now have a piece count to put their code against instead of a thousands count.
KPC_UNIT_CODES = frozenset({"KPC", "KPCS", "KPCE", "KPCT", "K PCS", "KPC.", "KILOPCS", "KILO PCS"})
PIECES_CODE = "PCS"
# The per-row unit, by the name templates give it. First one present on the row wins.
UNIT_LABELS = ("product quantity type", "item_quantity_unit", "product_quantity_unit",
               "quantity unit", "unit of measure", "uom")


def _row_unit(row: dict, labels: tuple[str, ...]) -> tuple[str | None, str]:
    """The row's printed unit: the key it is under (so it can be rewritten), and the value
    upper-cased with spaces and dots kept, since 'K PCS' and 'KPC.' both appear."""
    lower = {str(k).strip().casefold(): k for k in row}
    for want in labels:
        key = lower.get(want.casefold())
        if key is not None:
            return key, str(row.get(key) or "").strip().upper()
    return None, ""


def kilo_piece_total(raw, doc_text: str) -> str | None:
    """A document's own printed TOTAL quantity, when the page prints that total in KPC.

    A PACKING LIST carries a 'Total 7,275.000 KPC' line but no priced product rows of its own,
    so `_sums` has nothing to offer and `reconcile_total` cannot settle it: '7275' reads only
    one way and is returned untouched, a thousandfold below the invoice beside it. JOB-95A457
    showed the two documents of one set disagreeing by exactly that, and which of them was
    wrong changed from run to run.

    The page itself is the evidence: the number is converted only when the document PRINTS it
    followed by KPC, which is the same test `kilo_piece_rows` makes of its rows and the same
    thing that makes running twice safe - 7275000 is not a number this page prints, so a
    second pass finds no match and does nothing.

    None = leave the value exactly as it is."""
    q = _dec(raw)
    if q is None or q <= 0 or not doc_text:
        return None
    quantities, _ = kpc_printed_lines(doc_text)
    if q not in quantities:
        return None
    return _plain(q * KPC_MULTIPLIER)


def _kpc_step(q, p, a) -> str | None:
    """How much of the KPC conversion this row still needs, settled by the amount PRINTED
    beside it on the page.

    'whole' - the row holds the page's own three numbers (150 KPC @ 0.300000 = 45.00): the
    quantity goes up a thousandfold and the price comes down one.

    'quantity' - the reader already priced per PIECE and left the quantity in thousands
    (150 @ 0.0003 against a printed 45.00, which multiplies out to 0.045 and reconciles with
    nothing). The Unit Price field's OWN prompt is what produces this: it tells the reader to
    divide a price quoted for a BLOCK of units ('100PC', '1000 PCS', 'per 100') down to a
    single unit - and KPC is such a block, so the reader applies it on some runs and not on
    others. JOB-95A457 read the same page twice and got 0.300000 one time and 0.0003 the
    next, which is exactly the 'some lines convert and some do not' that was reported. Only
    the quantity moves here; the price is already right.

    None - neither reading multiplies out to the printed amount, so the line is left exactly
    as it was. A line that is wrong for some other reason must never be 'corrected' into a
    confidently wrong one."""
    if q is None or p is None or a is None:
        return None
    if _close(float(q * p), float(a)):
        return "whole"
    if _close(float(q * KPC_MULTIPLIER * p), float(a)):
        return "quantity"
    return None


def kilo_piece_rows(rows: list[dict], doc_text: str, qty: str = "item_quantity",
                    price: str = "item_unit_price", amount: str = "product_amount",
                    unit_labels: tuple[str, ...] = UNIT_LABELS) -> list[str]:
    """Put every line this document prints in KPC onto a per-PIECE footing, in place.

    quantity x 1000, unit price / 1000, amount untouched - which is the same amount, so the
    line still reconciles afterwards.

    A row is converted only when its quantity is one this document ACTUALLY PRINTS followed by
    KPC. That is what makes it safe to run on every document and to run twice:

      * a line the reader already converted holds 10000, and the page prints 10.000 - no
        match, nothing happens, so there is no way to multiply by a million;
      * a document with no KPC on it anywhere yields no quantities at all and returns
        immediately;
      * a line that does not add up is left alone - quantity x price = amount has to hold
        first, because a line that is wrong for some other reason must not be "corrected"
        into a confidently wrong one. Same reasoning as the pricing-unit rule.

    Where the page prints the price and amount beside the quantity, all three must match. The
    quantity alone is accepted only when the layout did not give us the other two.

    BEFORE any of that, the row's own unit is taken when the reader gave one: a row that says
    KPC is converted on its own say-so, and its unit becomes PCS. That path needs no text at
    all, which is the point - a SCANNED invoice has no text layer, so `doc_text` is empty and
    everything below it is dead. MAA/AI/39219 read '30.000 KPC @ 0.510000 = 15.30' correctly
    off the page image and still stored 30 @ 0.51 for exactly that reason."""
    quantities, triples = kpc_printed_lines(doc_text)
    notes: list[str] = []
    for i, row in enumerate(rows, start=1):
        q, p, a = _dec(row.get(qty)), _dec(row.get(price)), _dec(row.get(amount))
        if q is None or p is None or q <= 0:
            continue
        # The row's OWN unit, when the reader gave us one. This is the path that works on a
        # scanned invoice, where there is no text layer to search and `doc_text` is empty -
        # JOB-MAA/AI/39219 read '30.000 KPC @ 0.510000 = 15.30' perfectly off the page image
        # and still stored 30 @ 0.51, because the rule below had nothing to read.
        unit_key, printed = _row_unit(row, unit_labels)
        if unit_key is not None and printed in KPC_UNIT_CODES:
            # The same arithmetic check the text path makes: a line that does not already add
            # up must not be "corrected" into a confidently wrong one. The unit is left saying
            # KPC on purpose when that happens: a quantity a thousand times too small under a
            # plausible unit is invisible, whereas KPC on the screen is not. It cannot reach
            # the ERP either way - dropdown_snap puts it back on the field's own option list,
            # and KPC is not on it.
            step = _kpc_step(q, p, a)
            if step is None:
                notes.append(f"line {i}: unit says {printed} but {_plain(q)} x {_plain(p)} is "
                             f"not {row.get(amount)!r} - NOT converted, read this line")
                continue
            new_q = q * KPC_MULTIPLIER
            new_p = p / KPC_MULTIPLIER if step == "whole" else p
            row[qty], row[price] = _plain(new_q), _plain(new_p)
            row[unit_key] = PIECES_CODE
            if step == "whole":
                notes.append(f"line {i}: unit says {printed} - {_plain(q)} is {_plain(new_q)} "
                             f"pieces, so {_plain(p)} each thousand is {row[price]} each")
            else:
                notes.append(f"line {i}: unit says {printed} and the price was already read "
                             f"per piece ({_plain(p)}), so only the quantity moves - "
                             f"{_plain(q)} is {_plain(new_q)} pieces")
            continue
        if not quantities:
            continue
        if triples:
            if a is None:
                continue
            if (q, p, a) in triples:
                step = "whole"
            elif (q, p * KPC_MULTIPLIER, a) in triples:
                # The page prints this row's own price, and the reader handed back a
                # thousandth of it - the same half-done reading described in _kpc_step.
                step = "quantity"
            else:
                continue
        else:
            if q not in quantities:
                continue
            step = _kpc_step(q, p, a)
            if step is None:
                continue
        new_q = q * KPC_MULTIPLIER
        new_p = p / KPC_MULTIPLIER if step == "whole" else p
        row[qty], row[price] = _plain(new_q), _plain(new_p)
        if step == "whole":
            notes.append(f"line {i}: {_plain(q)} KPC is {_plain(new_q)} pieces, "
                         f"so {_plain(p)} each thousand is {row[price]} each")
        else:
            notes.append(f"line {i}: {_plain(q)} KPC is {_plain(new_q)} pieces; the price was "
                         f"already read per piece ({_plain(p)}), so only the quantity moves")
    return notes


def reconcile_row_numbers(rows: list[dict], qty: str = "item_quantity",
                          price: str = "item_unit_price", amount: str = "product_amount") -> list[str]:
    """Settle each line's quantity / unit price / amount so that quantity x price = amount, in
    place. Every value is put in standard form when it can only be read one way ('2,83' ->
    2.83); a value that can be read two ways ('1.450') takes the reading whose arithmetic adds
    up. A line whose numbers fit no reading, or more than one, keeps its ambiguous values as
    read. Returns one note per line changed (for the log)."""
    import itertools

    notes: list[str] = []
    for i, row in enumerate(rows, start=1):
        labels = [lab for lab in (qty, price, amount) if row.get(lab) not in (None, "")]
        readings = {lab: number_readings(row.get(lab)) for lab in labels}
        new = {lab: r[0] for lab, r in readings.items() if len(r) == 1}
        if len(labels) == 3 and all(readings[lab] for lab in labels):
            fits = {(q, p, a) for q, p, a in itertools.product(*(readings[lab] for lab in labels))
                    if _close(float(q) * float(p), float(a))}
            if len(fits) == 1:
                new.update(zip(labels, next(iter(fits))))
        changed = {lab: v for lab, v in new.items() if v != str(row.get(lab)).strip()}
        if changed:
            notes.append(f"line {i}: " + ", ".join(f"{lab} {row.get(lab)!r} -> {v}"
                                                   for lab, v in changed.items()))
            row.update(changed)
    return notes


def reconcile_total(raw, target: float | None, kilo_pieces: bool = False) -> str | None:
    """The standard-form reading of one total (a total quantity, an invoice value) - the only
    one, or the one equal to `target` (the lines' own sum) when it can be read two ways. None
    = leave the value as it is (not a plain number, or nothing settles it).

    `kilo_pieces` says this document's QUANTITY column was just put on a per-piece footing by
    `kilo_piece_rows`. Its printed total is in the same KPC unit as the rows were, so it has
    to follow them or it contradicts its own lines by a factor of a thousand. The real job
    that showed this prints '7,275.000 KPC': the comma makes that a one-way reading (7275.000),
    so nothing here was ambiguous and the total sat at 7275 beside 34 rows adding to 7,275,000.
    The thousand-fold reading is only ever TAKEN when the lines' own sum picks it out, never on
    the strength of the unit alone - so a document whose rows are themselves wrong cannot drag
    its total along with them. Quantity only: KPC leaves the amount alone (quantity x 1000,
    price / 1000), so an invoice VALUE must never be passed through here with this set."""
    readings = number_readings(raw)
    if kilo_pieces:
        seen = list(readings)
        for r in readings:
            try:
                scaled = _plain(Decimal(r) * KPC_MULTIPLIER)
            except (InvalidOperation, ValueError, TypeError):
                continue
            if scaled not in seen:
                seen.append(scaled)
        readings = seen
    if len(readings) == 1:
        return readings[0]
    if target is not None:
        hits = [r for r in readings if _close(float(r), target)]
        if len(hits) == 1:
            return hits[0]
    return None

# An invoice printed 'SELLER  Cisco Systems, Inc. / 170 W Tasman Dr / San Jose CA 95134 /
# United States' beside 'SHIP FROM  Schenker Singapore Pte Ltd / 20 Alps Avenue, Level 4 /
# Singapore 498747' - two side-by-side address blocks. The FIRST fix for this (treat the two
# blocks as sealed, non-overlapping units) still failed on the REAL document, because OCR did
# not print one block then the other - it printed the page row-band by row-band ACROSS both
# columns, and a THIRD, unrelated caption pair ('PAYMENT TERMS' / 'ORDER TYPE') shared a
# row-band with these two addresses, landing its own values physically BETWEEN the street
# line and the city line of both addresses, before the two addresses' own country line ('UNITED
# STATES' / 'SINGAPORE') finally appeared at the very end of the whole cluster. Confirmed
# against this exact document's own real OCR text before writing this version.
TWIN_BLOCKS_STAY_WHOLE = (
    "A CLUSTER OF SEVERAL CAPTION/VALUE PAIRS CAN BE STACKED TOGETHER AND READ ROW-BAND BY "
    "ROW-BAND ACROSS TWO COLUMNS AT ONCE - not one caption's whole block, then the next "
    "caption's whole block, but a LEFT value, a RIGHT value, a LEFT value, a RIGHT value, and "
    "so on, row by row down the page. When this happens, a caption's own later lines (a city, "
    "a postal code, a country) can be separated from its earlier lines (its name, its street) "
    "by one or more ENTIRELY UNRELATED caption/value pairs that merely happen to share a "
    "row-band with it - those unrelated pairs' values must be skipped, never stitched into the "
    "address you are assembling.\n"
    "THE FIX: identify which column (left or right) belongs to the caption you were asked "
    "about, then follow that SAME column down through the WHOLE cluster, collecting only ITS "
    "OWN lines in the order they appear and skipping every line that belongs to the other "
    "column or to a different, unrelated caption pair in between - even when that means "
    "reaching several lines further down the page than where the caption itself was printed, "
    "and even past an unrelated pair's own values sitting in the middle. A cluster like this "
    "only ends where a genuinely NEW section heading begins (e.g. 'BILL TO' / 'SHIP TO' "
    "starting the NEXT cluster) - not at the first unrelated pair encountered inside it.\n"
    "TECHNIQUE ONLY, not real data: a cluster printed as 'SELLER   SHIP FROM / Acme Corp   "
    "Global Freight Ltd / 100 Main St   5 Dock Rd / PAYMENT TERMS   ORDER TYPE / Boston MA   "
    "Rotterdam / NET 30   DOMESTIC / UNITED STATES   NETHERLANDS' has the Seller's COMPLETE "
    "address as '100 Main St, Boston MA, United States' - built from the LEFT column's three "
    "address lines only, skipping straight over the 'PAYMENT TERMS' / 'NET 30' pair in the "
    "middle, which belongs to a completely different field. Never '100 Main St, 5 Dock Rd, "
    "Boston MA, United States' or any other blend that borrows so much as one line from the "
    "right column or from the unrelated pair between them."
)

# A run of Air Import jobs kept returning null for Importer/Supplier/MAWB/HAWB/weight/HS-code
# fields even though the job plainly had a document attached - because that document was not
# the carrier's air waybill or the supplier's own invoice, but the clearing agent's OWN
# internally-generated customs-filing summary ('CheckList - BILL OF ENTRY'), restating the same
# facts as plain Label / Value lines in a completely different layout. Every field's prompt
# above is written for the ORIGINAL document (a real air waybill's Shipper/Consignee boxes, a
# real invoice's header and item table) and found nothing on this substitute, even though the
# same information was sitting right there under a different heading. This document type
# recurs constantly - any clearing agent's own back-office system can generate one - so it
# needs the same standing recognition as a real waybill or invoice, not a fix on one job.
CHECKLIST_SUBSTITUTE_DOCUMENT = (
    "SOME DOCUMENTS ARE A CLEARING/CUSTOMS AGENT'S OWN SUMMARY, NOT THE ORIGINAL PAPERWORK. A "
    "page headed 'CheckList - BILL OF ENTRY' (or similarly titled) is the clearing agent's own "
    "internally-generated customs-filing summary standing in for the carrier's waybill and the "
    "supplier's invoice - it is not itself a waybill or an invoice, but it restates the SAME "
    "facts as plain 'Label   Value' lines, and is just as valid a source for every field below "
    "as the original document it stands in for. On a page shaped like this, match these labels "
    "to their equivalent field, and do not apply a rule written for a REAL waybill's own boxes "
    "or a REAL invoice's own header - this page already states everything plainly under its own "
    "labels instead: 'Importer Detail' (the company named under it) is the importer/consignee; "
    "'Supplier Name' and 'Supplier Addr' are the supplier's name and address exactly as "
    "labelled, with no shipper/consignee box to tell apart; 'Supplier Country' is the "
    "supplier's country; 'MAWB No.' and 'HAWB No.' are the master and house air waybill "
    "numbers, each followed by its own 'dt. <date>' issue date; 'Port Of Loading' is the port/"
    "airport of loading; 'Gross Weight' is the shipment's gross weight; 'No Of Pkgs' is the "
    "package count; 'Cntry Of Origin' is the country of origin of the goods; 'Invoice Detail' / "
    "'Inv No & Date' is the invoice number and date; 'Invoice Value' is the invoice/total "
    "amount; 'TOI' is the incoterm. Its own 'ITEM DETAILS' table lists one product per row "
    "under columns headed 'SI No', 'RITC' (the HS/tariff code), 'Description', 'Qty', 'Unit', "
    "'Product Value', 'Unit Price' and 'Assessable Value' - read a line-item field from there "
    "exactly as you would from a commercial invoice's own item table."
)

# A Bill of Lading printed 'BOOKING NUMBER' then 'SEA WAYBILL NUMBER' as two captions in a row
# with no value between them, followed later by their two values in a row - the OCR text had
# lost the table's column lines, so neither value sits directly beside its own caption. Asked
# for the Sea Waybill Number, the reader returned the FIRST of the two values every time: the
# Booking Number, a wrong customs reference filed as the right one. This can strand ANY
# field's label away from its value on a document like this, not only this one pair.
SEPARATED_LABELS_AND_VALUES = (
    "WHEN LABELS AND VALUES HAVE BEEN SEPARATED BY OCR, PAIR THEM BY POSITION. A table whose "
    "column lines were lost often prints as several CAPTION lines in a row, with nothing "
    "between them, followed later by the SAME NUMBER of VALUE lines in a row - a value is "
    "never directly beside its own caption in this shape. Count the captions, count the "
    "values, and pair them by position: the 1st caption's value is the 1st of the values that "
    "follow, the 2nd caption's value is the 2nd, and so on - never just the first or the most "
    "plausible-looking value in the group, and never one borrowed from a DIFFERENT caption "
    "group elsewhere on the page. TECHNIQUE ONLY, not real data: text reading 'BOOKING NUMBER "
    "  SEA WAYBILL NUMBER   ABCD1234567   WXYZ7654321' has two captions then two values in the "
    "same order - Booking Number pairs with ABCD1234567 (the 1st value), Sea Waybill Number "
    "pairs with WXYZ7654321 (the 2nd value). Asked for the Sea Waybill Number here, the answer "
    "is WXYZ7654321, never ABCD1234567, however similar the two codes look."
)

# A Bill of Lading's table printed 'GROSS WEIGHT (KGS)' then 'MEASUREMENT (CBM)' as two column
# captions, then '3244   39.6' as their two values, then 'KGS   CBM' as the units - OCR had
# split each number from its own unit and printed the units together, afterward, in the same
# order. Asked for the Gross Weight, the reader returned 39.6 - the Measurement/CBM figure -
# because nothing told it a number's OWN unit is the one printed at its shared position in that
# separated unit list, not the field whose caption merely sounds similar or sits nearby.
UNIT_LABELS_PAIR_BY_POSITION = (
    "WHEN A FIELD'S LABEL NAMES A UNIT (Gross Weight in KGS, Measurement/Volume in CBM, a "
    "quantity in PCS, and so on), CONFIRM THE NUMBER YOU RETURN CARRIES THAT SAME UNIT. A table "
    "can print several numbers together and their units together, separately, in the same "
    "order - 'KGS' is always a weight, never a volume; 'CBM'/'M3' is always a volume, never a "
    "weight - so pair the Nth number with the Nth unit abbreviation and use THAT to decide "
    "which field it answers, not proximity on the page or which caption it happens to sit "
    "nearest. TECHNIQUE ONLY, not real data: a table printing 'GROSS WEIGHT (KGS)  "
    "MEASUREMENT (CBM)' as captions, then '3244   39.6' as values, then 'KGS   CBM' as units, "
    "has the 1st number (3244) paired with the 1st unit (KGS) and the 2nd number (39.6) paired "
    "with the 2nd unit (CBM) - Gross Weight is 3244, never 39.6, because 39.6 carries CBM, a "
    "volume unit, and a weight field can never be answered with a volume figure."
)


# How much OCR text goes into ONE request. Not a cap on the document - a document longer than
# this is read in several passes and the answers merged, so nothing is dropped.
#
# It used to be a hard truncation: ocr_text[:12000] for fields, [:14000] for rows. Seven of this
# customer's invoices merged into one PDF come to 17,125 characters, so the reader saw about
# five of them and never knew the last two existed. No error, no warning - the line items simply
# were not there.
CHUNK_CHARS = 11000
# Enough that a field's caption and its value, or a whole table row, cannot be split by a
# boundary and lost between two passes.
CHUNK_OVERLAP = 900


def _chunks(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split long OCR text into overlapping pieces, always on a line boundary.

    Never mid-line: a value cut in half is a value read wrong, which is worse than one read
    twice. The overlap means anything sitting on a boundary appears whole in one of the two
    pieces; duplicates are dealt with by the callers.
    """
    text = text or ""
    if len(text) <= size:
        return [text]
    out: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind("\n", start + size // 2, end)
            if cut > start:
                end = cut
        out.append(text[start:end])
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return out


def _correct_invoice_numbers(
    values: dict[str, str | None], ocr_text: str,
) -> dict[str, str | None]:
    """Put right an invoice number the model misread one character of.

    The model reads the number off the OCR text and sometimes gets one character wrong -
    JOB-876A95 (production, 14 Dec 2026) answered `S26110001` for a page printing `S261L0001`,
    an L taken for a 1; JOB-16C78F answered `SIPE/26-27/136` for `SJPE/26-27/136`. The job then
    carries a number the document does not have, and two pieces of one invoice stop
    recognising each other.

    doc_sets.corrected_invoice_number only acts when the answer is nowhere in this document's
    own text AND exactly one word in it is a single character away - so a value that really is
    printed is never touched, and nothing is invented. A scanned page has no text to check
    against and is left alone, which is why same_number forgives the same misreading too.
    """
    from app.core.doc_sets import INVOICE_LABELS, _norm_label, corrected_invoice_number

    if not ocr_text:
        return values
    for label, value in values.items():
        if not value or _norm_label(label) not in INVOICE_LABELS:
            continue
        fixed = corrected_invoice_number(value, ocr_text)
        if fixed and fixed != value:
            logger.info("Extraction: invoice number %r is not printed on this document - it "
                        "prints %r, taking that", value, fixed)
            values[label] = fixed
    return values


def extract_document_fields(
    ocr_text: str, fields: list[dict], model: str | None = None, tenant_id: str | None = None,
) -> dict[str, str | None]:
    """fields: [{"label": str, "prompt": str, "variations": [str], "description": str}]
    Returns {label: value_or_None}. Falls back to all-None if OpenAI is unavailable.

    A document longer than one request's worth is read in SEVERAL passes and the answers
    merged, rather than cut off at 12,000 characters and silently half-read.

    `model` overrides the configured `settings.openai_model` for this call only - every
    existing caller omits it and is therefore completely unaffected by passing it; it exists
    so a caller can route a specific document through a different model (e.g. the
    vision-engine toggle) without changing the default for everyone else.

    `tenant_id` routes this call through that tenant's own OpenAI key/pool instead of the
    global one (see app/core/openai_pool.py) - same omit-to-stay-unaffected convention, and
    the Template Wizard's own demo/test-extract calls must never pass it.
    """
    settings = get_settings()
    effective_model = model or settings.openai_model
    labels = [f["label"] for f in fields]
    if not settings.openai_api_key or not fields:
        return {label: None for label in labels}

    pieces = _chunks(ocr_text)
    if len(pieces) > 1:
        # First answer wins per field. These documents print their header fields once, near the
        # top, so the earliest pass that finds one has read it where it belongs; a later pass
        # over a second invoice in the same PDF must not overwrite it.
        logger.info("Extraction: reading %d chars in %d passes", len(ocr_text or ""), len(pieces))
        merged: dict[str, str | None] = {label: None for label in labels}
        for piece in pieces:
            part = extract_document_fields(piece, fields, model=model, tenant_id=tenant_id)
            for label in labels:
                if merged[label] in (None, "") and part.get(label) not in (None, ""):
                    merged[label] = part[label]
            if all(merged[label] not in (None, "") for label in labels):
                break            # everything found - the remaining passes cost money for nothing
        return merged

    # The SAME description of a field that every other reader gets. This one built its own,
    # shorter version - label, prompt, caption variations - and silently dropped the anchor
    # text, the example value and the format hint. Those three are the evidence captured when
    # the Super Admin drew the box, and this is the reader that runs whenever OCR succeeds,
    # which is nearly always. So the crop only ever informed the VISION fallback: drawing a box
    # carefully changed nothing for a normal job, and a field that reads correctly in the
    # wizard could read something else entirely in production.
    field_lines = _field_lines(fields)

    try:
        resp = create_chat_completion_with_retry(
            timeout=45,
            tenant_id=tenant_id,
            model=effective_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input. (On a
            # reasoning-family model this pin is translated/dropped - see
            # reasoning_safe_chat_params - since those models reject a non-default value
            # outright rather than merely behaving less deterministically.)
            **reasoning_safe_chat_params(effective_model, temperature=0, max_tokens=800),
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You extract structured fields from a document's raw OCR text. "
                        "Different documents caption the same field differently — match by "
                        "meaning and by the listed caption variations. Return a JSON object "
                        "mapping each requested field name to the raw value found (string).\n"
                        + ABSENT_MEANS_NULL
                        + ONLY_THE_VALUE
                        + LETTERS_ARE_NOT_DIGITS
                        + DATE_DAY_FIRST_ISO
                        + NUMBERS_IN_STANDARD_FORM
                        + TWIN_BLOCKS_STAY_WHOLE
                        + SEPARATED_LABELS_AND_VALUES
                        + UNIT_LABELS_PAIR_BY_POSITION
                        + CHECKLIST_SUBSTITUTE_DOCUMENT
                        + FIELD_INSTRUCTIONS_WIN
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Fields to extract:\n"
                        + "\n".join(field_lines)
                        + "\n\nReturn a JSON object keyed by exactly these field names: "
                        + ", ".join(labels)
                        + "\n\n--- OCR TEXT ---\n"
                        + ocr_text
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        out: dict[str, str | None] = {}
        for label in labels:
            val = data.get(label)
            out[label] = None if val in (None, "", "null") else str(val)
        return _correct_invoice_numbers(out, ocr_text)
    except Exception as exc:  # noqa: BLE001 — degrade to all-None on any failure
        logger.warning("Extraction failed: %s", exc)
        return {label: None for label in labels}


# The one rule both row readers share. A packing list printed ONE product row -
# "H-EY330  835791A" in the item cell and "51678625" in the PO column - and came back as THREE
# line items, one per code, because nothing said that a row is a PRODUCT rather than a value.
# The invoice read the same shipment correctly as one row with nine fields, so the job showed
# three products where there was one, two of them carrying a part number and nothing else.
ROW_IS_A_PRODUCT = (
    "COUNT THE PRODUCT ROWS FIRST, then return exactly that many objects - no more. "
    "A row of the table is one PRODUCT; it is not one value. A single product row often "
    "carries several identifiers in different columns - a part number, a customer part "
    "number, a PO number, an internal code - and two of them may sit in the SAME cell "
    "separated by spaces or a line break. They all belong to that ONE row. If more than one "
    "column or value could answer a requested field, choose the single most appropriate "
    "column and use that same column for every row. NEVER return an extra object because a "
    "value appeared in another column, or elsewhere in the same cell. A table with one "
    "product row returns exactly ONE object, however many codes are printed across it. "
    # A packing list row read '40 451512000 1 INDIA/MIP/CAMR/01 LCS-702003- 15-42 ...' and the
    # quantity came back as 1 - the tail of a PO number the printer had broken across two
    # lines. The same shape produced 74 out of a material code ending '- 74', and 7 out of
    # '451510518 7'. Every one of them sits BEFORE the goods description; none of them after.
    "IDENTIFIERS ARE OFTEN SPLIT ACROSS LINES by the printer: a purchase order number can "
    "appear as '451512000 1' and a material code as 'LCS-702003- 15-42'. Every fragment "
    "belongs to that identifier - a loose digit left at the end of one is NOT a quantity, a "
    "weight or a price. So find the goods description in the row first: the numeric columns "
    "are the values printed AFTER it, in their printed order, and everything before it belongs "
    "to the identifiers. "
    # A real export invoice's item table had two DIFFERENT products sharing one PO number
    # printed together, plus its amount printed before its description on every row instead of
    # after. An anchor built on the PO number merged those two products' rows into one and
    # dropped a product entirely; the fix is to anchor on the one column that cannot repeat -
    # the plain row count (SI.No 1, 2, 3...) - never on an identifier that can legitimately
    # appear on more than one line. The illustration below is invented data, not a real
    # shipment - it exists only to show the TECHNIQUE, never copy any of its numbers or codes
    # into an answer.
    "THE BEFORE/AFTER RULE ABOVE DOES NOT ALWAYS HOLD, AND NOT EVERY IDENTIFIER IS A SAFE ROW "
    "ANCHOR. Some tables print a row's entire cluster of values - price, quantity, rate, codes "
    "- in an order that does not follow the header's own left-to-right column order at all, "
    "with some values landing before the description and some after, in no fixed pattern. When "
    "you notice this, STOP relying on position relative to the description, and anchor on the "
    "table's SERIAL/ITEM NUMBER COLUMN instead (SI.No, Sl.No, Item No - the plain count 1, 2, "
    "3... printed once per row). This is the ONLY field safe to use as a row boundary. A PO "
    "number or a part number is NOT safe for this: either can legitimately repeat across two or "
    "more separate rows (several line items sharing one purchase order, or the same part billed "
    "under two different lines) - anchoring on one of those will wrongly merge distinct rows "
    "together or make you drop one. TECHNIQUE ONLY, not real data - never reuse these numbers: "
    "text reading '...9.5 / 1 ZZ-100 / 40.00 / ... / 2 QQ-200 / WIDGET-B / 65.00 / 9.5 / 3.0 / "
    "... / 3 QQ-200 / 12.5 / 90' is THREE rows (SI.No 1, 2, 3) even though QQ-200 appears twice "
    "(rows 2 and 3 happen to share that PO) - the trailing '12.5 / 90' is the table's own TOTAL "
    "line, not a fourth row. Segment by SI.No occurrence and count that many row-objects exactly "
    "- this is the row count from COUNT THE PRODUCT ROWS FIRST above - and never let a repeated "
    "PO number or part number convince you two rows are actually one, or let one row's value "
    "drift into a neighbouring row's object just because it printed nearer to that neighbour's "
    "description. Every value you actually RETURN must come from the document in front of you, "
    "never from this illustration."
    # A real export invoice had NO serial-number column at all - only SHIP MARKS / PACKAGES /
    # DESCRIPTION / QUANTITY / UNIT PRICE / TOTAL, one part number buried inside the
    # description cell. Two of its rows happened to share the SAME description text, the SAME
    # quantity AND the SAME unit price, differing only in that buried part number - and one
    # row's quantity was dropped as an apparent duplicate. Needing one more value to still
    # return the expected row count, the table's own grand TOTAL (USD) figure at the bottom of
    # the page was used in its place - a dollar amount, printed once for the whole table, badly
    # mistaken for a missing per-row quantity.
    "WHEN THE TABLE HAS NO SERIAL/ITEM-NUMBER COLUMN AT ALL, anchor on the goods-description "
    "block instead: each new occurrence of the row's OWN identifying code (a 'PT NO.', 'Part "
    "No.', 'Item Code' or similar line printed inside or under the description) starts a new "
    "row, even when the description text above it reads identically to the row before. TWO "
    "ROWS ARE NEVER THE SAME ROW JUST BECAUSE SEVERAL COLUMNS MATCH - a description, a "
    "quantity and a unit price can all legitimately repeat across two genuinely different "
    "products (the same component supplied under two purchase orders, say). Check the row's "
    "OWN identifying code specifically before concluding two rows are duplicates; if that code "
    "differs, they are two separate rows and BOTH quantities must be returned, however similar "
    "everything else printed on them looks. TECHNIQUE ONLY, not real data: rows printed as "
    "'Widget A / PT NO.:AA-001 / 200 PCS / 4.50' then 'Widget A / PT NO.:AA-002 / 200 PCS / "
    "4.50' are TWO rows (200 PCS each, 400 PCS total) even though the description, quantity "
    "and price are all identical - AA-001 and AA-002 are different parts. "
    "A TABLE'S OWN GRAND TOTAL - the dollar amount printed once, usually in a 'Total (USD)' or "
    "'Total (INR)' style column at the very bottom of the table - IS NEVER A PER-ROW VALUE FOR "
    "ANY COLUMN. Never substitute it for a quantity, a weight, a unit price or anything else "
    "you could not otherwise find for a row - not even when you are one value short of the row "
    "count you expected. A row whose value genuinely cannot be found on the document returns "
    "null for that row instead; a plausible-looking wrong number (the table's own total, a "
    "neighbouring row's value) is worse than admitting the value is missing, because it looks "
    "exactly like a real answer and nothing downstream can tell the difference. "
    # A Vietnamese supplier's invoice printed Descriptions | PO No | Quantity | Unit Price |
    # Amount - one product shipped under three different PO numbers, one row per PO, all
    # three sharing the SAME description and material code. The PO No column sits AFTER the
    # description, so it read like a chain of per-row identifiers worth counting one row per
    # distinct value the same way a serial number would be - a fourth, phantom row got
    # invented from what was really that column's own entry, and quantities and PO numbers
    # were shuffled between the genuine rows in the process. The table had a plain "No."
    # column the whole time (1, 2, 3) that named the true row count exactly.
    "A COLUMN OF DISTINCT-LOOKING ALPHANUMERIC CODES AFTER THE DESCRIPTION - a PO Number, an "
    "order reference, a batch number - IS NOT A SAFE ROW ANCHOR EITHER, for the same reason a "
    "part number is not (see above): the SAME product can legitimately ship under several "
    "different PO numbers, one row per PO, all sharing one description and one material code. "
    "Never count one row per distinct value in a column like this. When the table ALSO prints "
    "a genuine SERIAL/ITEM NUMBER column (SI.No, Sl.No, No., Item No), that count is "
    "authoritative - use it, however many different PO/order values appear alongside it, and "
    "never invent an extra row just because one more distinct code showed up than rows you had "
    "already counted. TECHNIQUE ONLY, not real data: rows printed as '1 / Widget A / PO-100 / "
    "300 PCS / 4.50' then '2 / Widget A / PO-200 / 500 PCS / 4.50' are TWO rows (No. 1 and No. "
    "2) - never a third, and never let the PO column's own value bleed into the quantity or "
    "material-code field of a neighbouring row just because both are alphanumeric codes. "
    # The SAME Vietnamese supplier's invoice, confirmed against the actual page image: its
    # Net Weight, Gross Weight, Carton count, a packing remark ("6pcs/sheet") and a Layer
    # count were each printed ONCE for the three PO rows of that one product, visually
    # centred next to the MIDDLE row rather than repeated on every row - real merged cells,
    # because those packing details are per-PRODUCT, not per-PO/line. Rows 1 and 3 print
    # nothing at all in those columns of their own. That lone "4" and that "6" each turned
    # up as a DIFFERENT row's quantity - the model, finding rows 1 and 3 "missing" a value
    # in what it expected to be a filled-in column, borrowed the nearest number on the page
    # instead of returning null.
    "A COLUMN CAN BE MERGED ACROSS SEVERAL ROWS AND PRINTED ONLY ONCE - typically a packing "
    "detail (net/gross weight, carton count, a packing remark, a layer count) that applies to "
    "the whole PRODUCT rather than to one specific PO/line, shown visually centred next to the "
    "middle of the rows it covers rather than repeated on each one. A row with no printed "
    "value of its own for a column like this returns null for that column - it does NOT borrow "
    "the merged value that was printed next to a DIFFERENT row, and that merged value must "
    "NEVER be used to fill a gap in a totally different field (a missing quantity, a missing PO "
    "number) on ANY row just because it is the nearest number on the page. Each row's own "
    "quantity, unit price, PO number and amount are printed once PER ROW, right there on that "
    "row - a merged cell that really belongs to a neighbouring row, or to the product as a "
    "whole, is never a substitute for one of those. "
    # A packing list with 20 real line items came back with 22: the last two "rows" were its
    # own SUBTOTAL and GRAND TOTAL lines, printed as one more ruled line each at the bottom of
    # the exact same table, with numbers sitting in the same columns quantity/amount do on a
    # real row - nothing marked them as different at a glance, only their own wording did.
    "A ROW THAT SUMS THE ROWS ABOVE IT IS NEVER A PRODUCT ROW, however table-shaped it looks. "
    "Recognise one by EITHER of two signs: (1) its first non-empty cell reads TOTAL, SUBTOTAL, "
    "GRAND TOTAL, NET AMOUNT, or AMOUNT IN WORDS (in any case, with or without a colon) - this "
    "is true even when every other cell on that line is filled with numbers that look exactly "
    "like a row's own quantity/price/amount; or (2) every cell on the line is empty except one, "
    "which holds a number - a total figure sitting alone in the table's rightmost/amount column "
    "with no description, no code, no quantity beside it. TECHNIQUE ONLY, not real data: a "
    "table with SI.No rows 1 through 18, the last one reading '18 / WIDGET-R / 40 PCS / 9.00 / "
    "360.00', followed by one more line reading 'GRAND TOTAL / / / / 4,820.00' with no SI.No of "
    "its own, is EIGHTEEN product rows - not nineteen. The GRAND TOTAL line is never a 19th "
    "row, however many digits it has, and COUNT THE PRODUCT ROWS FIRST above must never include "
    "it in that count. "
)


# Allison's "COMMERCIAL INVOICE AND PACKING LIST" prints a SECOND table on its own page,
# "DETAILS OF RETURNABLE PACKAGING", listing the crates the goods travel in: the invoice item's
# own MATERIAL number, a CONTAINER marking (GM5350H), how many containers, a price each and an
# extended price. They are declarable goods - the page itself says the value "is given for
# custom purposes only" - but the row reader took only the four real product rows, so the job
# was short 25 containers and USD 3,057 (JOB-579625, SIT, 2 Dec 2026).
#
# This paragraph is deliberately NOT part of ROW_IS_A_PRODUCT. Carried in that shared constant
# it reached every invoice of every template, and a rule that names a MATERIAL column and a
# CONTAINER column generalises: measured on SIT (2 Dec 2026) the live prompt read a Flex
# invoice identically on 9 runs out of 9, while the same prompt plus this paragraph swapped
# item_material_code and Customer Part code on 4 of 9 runs of that same document. Wording alone
# could not be trusted to stay inside its own table, so the paragraph is added only to the
# prompt for a document whose own text actually prints such a table - see _returnable_rows_rule.
# What a returnable-packaging row is described as. The row reader is told to use exactly this
# wording, and app/core/returnable_defaults.py recognises a crate row by it - one spelling, in
# one place, or the two would drift and a customer's crate defaults would silently stop firing.
RETURNABLE_ROW_DESCRIPTION = "RETURNABLE PACKAGING"

RETURNABLE_PACKAGING_ROWS = (
    "RETURNABLE PACKAGING IS ALSO PRODUCT ROWS. This document prints a SECOND, SEPARATE table "
    "headed \"DETAILS OF RETURNABLE PACKAGING\" (or similar) listing the crates, containers, "
    "pallets or racks the goods travel in. Those crates are declarable goods, so each row of "
    "THAT table is a product row too: return them as EXTRA row-objects AFTER the main table's "
    "rows, never merged into them and never replacing them. EVERYTHING IN THE REST OF THIS "
    "PARAGRAPH APPLIES ONLY TO ROWS OF THAT ONE RETURNABLE-PACKAGING TABLE AND TO NOTHING ELSE "
    "IN THIS DOCUMENT. Inside that table only, fill each row from the column whose own heading "
    "names it: (a) its MATERIAL / PART NO column - the invoice item's own material number, e.g. "
    "29535697 - is that row's material/part code, never the crate marking; (b) its CONTAINER "
    "column - the crate's marking, e.g. GM5350H - is that row's own specific part/variant "
    "identifier, not its material code and not its description; (c) its \"# CONTAINERS\" column "
    "- how many crates - is that row's quantity, because that count is what multiplies that "
    "table's own PRICE into its EXTENDED PRICE; a \"QUANTITY\" column in that table merely "
    "restates the invoice item's GOODS quantity, is printed on only some rows, and is never the "
    "crate row's quantity; (d) its PRICE is the unit price and its EXTENDED PRICE is the "
    "amount. Describe such a row by what it generically IS - \"" + RETURNABLE_ROW_DESCRIPTION
    + "\". Wording "
    "such as \"free of cost\", \"on returnable basis\" or \"value given for customs purposes "
    "only\" does NOT exclude these rows. Never return that table's TOTAL line as a row. The "
    "document's own MAIN item table is never read using this paragraph: its rows must come back "
    "exactly as they would have if this paragraph were not here - the same count, the same "
    "values, the same codes in the same fields, the same number formatting. "
)

RETURNABLE_PACKAGING_SKIP = (
    "LEAVE THE RETURNABLE-PACKAGING TABLE ALONE. This document also prints a SECOND, SEPARATE "
    "table headed \"DETAILS OF RETURNABLE PACKAGING\" (or similar), listing the crates, "
    "containers, pallets or racks the goods travel in - its columns are typically MATERIAL, "
    "QUANTITY, CONTAINER, # CONTAINERS, PRICE, EXTENDED PRICE. That table is read separately, "
    "by a call of its own, so its rows must NOT come back from this one. Return ONLY the rows "
    "of the document's MAIN item table - the one whose rows carry a goods DESCRIPTION. If a "
    "page holds nothing but the returnable-packaging table, return no rows for that page. "
)

# The heading that introduces such a table, matched against the document's own text. A document
# that never mentions returnable packaging is read with exactly the prompt it has always been
# read with.
_RETURNABLE_TABLE = re.compile(r"returnable\s+(?:packaging|packing|crates?|containers?)", re.I)


def extract_returnable_rows_from_images(
    image_paths: list[Path], fields: list[dict], model: str | None = None,
    tenant_id: str | None = None,
) -> list[dict[str, str | None]]:
    """The returnable-packaging crate lines ONLY, read in a call of their own.

    WHY A SEPARATE CALL. The crate paragraph cannot go into the product prompt. It names a
    MATERIAL column and a CONTAINER column and does not stay inside its own table: carried
    into the ordinary line-item read it swapped material codes on 4 runs of 9 when it was
    first written, and on 7 Dec 2026 it took an Allison page from 31 products to 0. Asking
    for the crates on their own removes that risk completely - whatever this call returns,
    the product rows are already read and cannot be touched by it.

    Used only for a customer whose Tenant Admin rules say they ship crates, so it is one
    extra call on that customer's documents and none at all on anybody else's. That gating
    also means it does not depend on the document carrying any TEXT, which matters since
    OCR_ENGINE=pdftext leaves a scanned invoice with none.

    Returns [] on anything unexpected - a document with no such table, a model that answers
    with nothing. The crate rows are an addition to the job; failing to find them leaves the
    job exactly as the product read left it.
    """
    settings = get_settings()
    effective_model = model or settings.openai_model
    if not settings.openai_api_key or not fields or not image_paths:
        return []
    lines = "\n".join("- %s: %s" % (f["label"], f.get("description") or f["label"])
                      for f in fields)
    instruction = (
        "These are the pages of one shipping document. SOME of them may carry a RETURNABLE "
        "PACKAGING table - the crates, pallets or containers the goods travel in, which are "
        "sent on a returnable basis and are usually printed under a heading such as \"DETAILS "
        "OF RETURNABLE PACKAGING\". "
        + RETURNABLE_PACKAGING_ROWS +
        "Return ONLY that table's rows, as a JSON object: "
        '{"rows": [ {field: value}, ... ]}. One object per PHYSICAL ROW of that table. '
        "If no page carries such a table, return an empty list. Do NOT return rows from the "
        "document's ordinary item table - those are read separately and must not appear here."
        + SIDEWAYS_PAGES
        + LETTERS_ARE_NOT_DIGITS
        + "\n\nFields:\n" + lines
    )
    content: list[dict] = [{"type": "text", "text": instruction}]
    for path in image_paths[:MAX_VISION_PAGES]:
        try:
            content.append({"type": "image_url", "image_url": {
                "url": "data:image/png;base64,%s"
                       % base64.b64encode(Path(path).read_bytes()).decode()}})
        except Exception:  # noqa: BLE001
            logger.exception("crate read: could not attach %s", path)
    if len(content) == 1:
        return []
    try:
        from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

        resp = create_chat_completion_with_retry(
            timeout=180, model=effective_model, response_format={"type": "json_object"},
            messages=[{"role": "user", "content": content}], tenant_id=tenant_id,
            **reasoning_safe_chat_params(effective_model, temperature=0, max_tokens=12000))
        data = json.loads(resp.choices[0].message.content or "{}")
    except Exception:  # noqa: BLE001 - the crates are an addition; never fail the job for them
        logger.exception("crate read: could not read the returnable table")
        return []
    rows = [r for r in (data.get("rows") or []) if isinstance(r, dict)]
    labels = {f["label"] for f in fields}
    out: list[dict[str, str | None]] = []
    for row in rows:
        kept = {k: (str(v).strip() if v is not None else None)
                for k, v in row.items() if k in labels}
        if any((v or "").strip() for v in kept.values()):
            out.append(kept)
    logger.info("crate read: %d returnable row(s)", len(out))
    return out


def rows_from_turned_pages(
    image_paths: list[Path], fields: list[dict], expected_row_count: int | None = None,
    model: str | None = None, tenant_id: str | None = None,
) -> list[dict[str, str | None]]:
    """Read the line items again with every page turned a quarter.

    The last resort for a page lying on its side, and it costs a call - so it is only ever
    reached after a read that came back without its numbers, which is what that failure looks
    like. Telling the reader about sideways pages (SIDEWAYS_PAGES) is tried first and is free.

    Measured on JOB-F48C5F page 4: 32 rows with 21 quantities as it is, 28 rows with 28
    quantities turned. ROW_RETRY_TURN is the one turn tried; a page lying the other way simply
    does not read better, and the caller keeps what it already had.
    """
    turned = [t for t in (_turned_copy(p, ROW_RETRY_TURN) for p in image_paths) if t]
    if not turned:
        return []
    return extract_document_rows_from_images(
        turned, fields, expected_row_count, model=model, tenant_id=tenant_id)


def rows_page_by_page(
    image_paths: list[Path], fields: list[dict], model: str | None = None,
    tenant_id: str | None = None, doc_text: str | None = None, printed_total: float = 0.0,
    skip_crate_table: bool = False,
) -> list[dict[str, str | None]]:
    """Read every page on its own and add the lines up.

    This finds lines a single call never returns. On JOB-2BE49C's 7-page invoice, the same
    pages, minutes apart: 49 rows sent as one call, 22 as the 6+1 batches the pipeline sends,
    and 103 read a page at a time - against the 11 the live job actually filed.

    It is NOT the default, and was twice withdrawn as one, because it does not find the same
    lines twice. It is reached only when the lines do not add up to the total the document
    prints, and what it returns is kept only if it lands nearer that total - so it never has
    to be repeatable, only better than what it is replacing.

    A page that gives nothing is simply a page with no table on it; its own read already
    turns it and asks again if its rows came back without their numbers.
    """
    per_page: list[tuple[Path, list[dict[str, str | None]]]] = []
    for path in image_paths:
        # turn_empty: this is only ever reached because the document's lines did NOT add up to
        # the total it prints, so a page that returned nothing is a page worth turning. On
        # JOB-835CE0 the rescue changed nothing at all - 17 rows before and 17 after - because
        # its sideways page comes back EMPTY rather than numberless, and an empty page was
        # never turned. Outside the rescue an empty page is just a page with no table on it,
        # and is left alone.
        per_page.append((path, extract_document_rows_from_images(
            [path], fields, model=model, tenant_id=tenant_id, doc_text=doc_text,
            returnable=False, turn_empty=True)))

    # A PAGE WHOSE ROWS CARRY NO DESCRIPTION, WHOSE VALUE THE DOCUMENT CAN SPARE.
    #
    # Allison prints the returnable crates on a page of their own, and that table has no
    # description column - only INV ITEM, MATERIAL, QUANTITY, CONTAINER, PRICE. The crate
    # call has ALREADY read that page properly and given every row its DURABLE CONTAINERS
    # wording. Read here a second time as products it returns a material and a price and
    # nothing else, so the job carries two half-rows where it should carry one. JOB-2BE49C
    # in production: 43 such rows, 24 sharing a material code with a crate row, each reading
    # "not found" in every box on the job screen and each one a line on a declaration.
    #
    # BUT A SIDEWAYS PAGE READ BADLY ALSO HAS NO DESCRIPTIONS. Dropping every description-less
    # page outright was tried on 8 Dec 2026 and took JOB-2BE49C from 100.4% of its invoice to
    # 38%, because it threw away a real page of goods along with the crates. What tells them
    # apart is not how the page looks but whether the document still adds up without it: the
    # crate page's value is already carried by the crate rows, a sideways page's value is
    # carried nowhere else.
    if printed_total > 0 and len(per_page) > 1:
        describing: list[tuple[Path, list[dict[str, str | None]]]] = []
        for path, rows in per_page:
            if rows and not any(
                any(str(row.get(label) or "").strip() for label in ROW_DESCRIPTION_LABELS)
                for row in rows
            ):
                without = [r for other, kept in per_page if other is not path for r in kept]
                if rows_value(without) >= printed_total * ROWS_VALUE_FLOOR:
                    logger.warning(
                        "row read: %s left out - its %d row(s) carry no goods description, "
                        "and without them the document still comes to %.2f of the %.2f it "
                        "prints", path.name, len(rows), rows_value(without), printed_total)
                    continue
            describing.append((path, rows))
        per_page = describing

    # ONE PAGE MAY BE A SUMMARY OF THE OTHERS, AND IT IS FOUND BY ARITHMETIC, NOT BY READING.
    #
    # Turning empty pages rescued the line-item pages and resurrected the summary page with
    # them: a commodity summary correctly returns nothing as it lies, and turned it reads
    # perfectly well - JOB-D8E802 came to 138% of its invoice that way. The prompt rule alone
    # cannot be relied on, because a page is only recognisable as a summary once you can see
    # what the rest of the document adds up to.
    #
    # So: if the pages together overshoot the total the document prints, try leaving each one
    # out in turn and keep whichever leaves the sum nearest that total. On JOB-2BE49C the
    # pages come to 825,000 against a printed 421,119, and dropping page 4 - the commodity
    # summary, 401,119 of it - lands on 424,000. Costs nothing: no call, no second read.
    everything = [r for _, rows in per_page for r in rows]
    if printed_total > 0 and len(per_page) > 1 and rows_value(everything) > printed_total:
        best_without = None
        best_gap = abs(printed_total - rows_value(everything))
        for i, (path, rows) in enumerate(per_page):
            if not rows:
                continue
            without = [r for j, (_, other) in enumerate(per_page) if j != i for r in other]
            gap = abs(printed_total - rows_value(without))
            if gap < best_gap:
                best_gap, best_without = gap, (i, path, without)
        if best_without is not None:
            i, path, without = best_without
            logger.warning(
                "row read: %s left out as a summary of the others - its %d line(s) come to "
                "%.2f, and without them the document's lines come to %.2f against the %.2f "
                "it prints", path.name, len(per_page[i][1]),
                rows_value(per_page[i][1]), rows_value(without), printed_total)
            return without
    return everything


def rows_look_thin(rows: list[dict], labels: list[str]) -> bool:
    """Did this read come back too poor to trust?

    The model does not read a dense, sideways, multi-page table the same way twice. On ONE
    Allison invoice, same pages, same code, runs minutes apart returned 0, 15, 31, 32, 33, 48,
    67, 75, 92 and 95 rows. A read that comes back with nothing, or with rows carrying no
    numbers, is the bad end of that spread - and asking again is the only thing that has
    actually helped, because the next answer is drawn fresh.
    """
    real = [r for r in rows if any(str(v or "").strip() for v in r.values())]
    if not real:
        return True
    return _numeric_share(real, labels) < ROW_NUMERIC_FLOOR


def better_rows(a: list[dict], b: list[dict], labels: list[str]) -> list[dict]:
    """Whichever of two reads of the same pages carries more COMPLETE rows.

    Complete, not merely more: a longer read full of half-filled lines is worse than a short
    one that is right, because every half-filled line is a line an operator must chase.

    A TIE IS NOT A WIN FOR THE NEWCOMER. Both reads of a sideways table can come back with
    no numbers on any row - that is the very state the turned-pages retry exists to rescue -
    and then both score zero COMPLETE rows. Handing the tie to `a` threw a real read away:
    on JOB-D8E802 (7 Dec 2026) a turned read that returned nothing replaced 57 product
    lines, and the job finished with no products at all, only its crates. So a tie is
    settled on the number of lines each read carries, and a read that came back SHORTER
    never wins one - an empty read least of all.
    """
    def filled(rows):
        return [r for r in rows if any(str(v or "").strip() for v in r.values())]

    def complete(rows):
        wanted = [l for l in labels if l.lower() in ROW_NUMERIC_LABELS]
        return len([r for r in filled(rows)
                    if not wanted or any(str(r.get(l) or "").strip() for l in wanted)])

    whole_a, whole_b = complete(a), complete(b)
    if whole_a != whole_b:
        return a if whole_a > whole_b else b
    return a if len(filled(a)) >= len(filled(b)) else b


#: The column a line carries its money in, and the document's own total for that column.
#:
#: These let a row read be checked against the page it came from, which nothing has done
#: since Document AI's table row count went away. An invoice prints what its lines add up to
#: and extraction already pulls that out as an ordinary scalar field, so the check costs
#: nothing at all - no call, no OCR, no setting.
#:
#: It is not an Allison thing. On production, 7 Dec 2026: of the 755 jobs that have line
#: items, 754 carry this total, 622 of them already add up to within 3% of it, and 13 fall
#: short of it - and those 13 are exactly the jobs operators have complained about, JOB-F48C5F
#: (64% of its invoice) and JOB-2BE49C (1%) among them.
#: BOTH the import and the export spellings. The IMPORT templates call them product_amount
#: and Product Value; the EXPORT templates call the same two things Product Amount and
#: total_amount. Naming only the import pair left the check blind on every export job - 109
#: of them - and JOB-34236C filed 23 lines worth 78,643.48 against the 276,680.76 its own
#: invoice prints, which is PAGE 1 TOTAL exactly: the reader stopped after page one and
#: nothing said so. Matched without regard to case, so a template that spells one of them
#: differently again still lands.
ROW_AMOUNT_LABELS = ("product_amount", "Product Amount")
ROW_TOTAL_LABELS = ("Product Value", "total_amount")
#: How close the lines must come to the document's own total before the read is believed.
#: Deliberately loose: rounding, a freight line and the returnable crates all move the sum a
#: little, and a read that is 3% out is not the failure this guards against - the failures
#: measured run from 64% down to 1%.
ROWS_VALUE_FLOOR = 0.97
#: Whether a read that falls short of the document's printed total is rescued by reading the
#: pages one at a time. ON, and it is the page-at-a-time read that carries the two fixes
#: below, because both of them work on ONE page at a time:
#:
#:   * a page that comes back with rows and NO numbers is turned and asked again
#:     (ROW_TURN_FLOOR). Inside a six-page call nothing can be attributed to a page, so
#:     nothing can be turned; read on its own, a page proves it needs turning.
#:   * a summary page returns nothing (SUMMARY_PAGES_ARE_NOT_LINE_ITEMS).
#:
#: It was off for part of 7 Dec 2026 because it came to 128% of JOB-2BE49C's invoice, and I
#: read that as the same lines returned twice. It was not. Page 4 of that invoice is a
#: COMMODITY SUMMARY - totals by tariff code - and its 16 lines were being read as 16
#: products worth 401,119, very nearly the whole invoice. Meanwhile pages 2 and 5, which hold
#: the real line items, came back with 68 rows between them and not one number on any of
#: them. One page invented most of the value and two pages lost theirs.
#:
#: Reached only when the lines do not add up to the total the document prints, so an invoice
#: that reads correctly the first time never pays for it.
ROWS_RESCUE_PAGE_BY_PAGE = True


#: Fields that do NOT, on their own, make a row a line item.
#:
#: The reader pads a table it could not read with rows that carry nothing but a tag. On
#: JOB-2BE49C's invoice, 44 of the 126 rows held only "Product Description Language: ENGLISH"
#: - no description, no material code, no quantity, no price - and the empty-row drop let
#: every one through, because it asked only "is ANYTHING set?" and a language tag is
#: something. Each of them would have been a line on a customs declaration.
#:
#: Anything not named here still counts, so a row with a real value in any other column is
#: kept however sparse it looks.
#: What a line item's goods description is called. A page of PRODUCTS has one: it is the
#: column a customs declaration is written from.
ROW_DESCRIPTION_LABELS = ("product_description", "description", "goods_description",
                          "item_description")

ROW_TAG_ONLY_LABELS = ("product description language",)

#: What a line item's own material / part number is called.
ROW_MATERIAL_LABELS = ("item_material_code", "material_code", "item_material_number",
                       "part_no", "part_number")


def row_has_content(row: dict) -> bool:
    """Is this a line item, or the reader padding out a table it could not read?"""
    return any(
        str(value or "").strip()
        for label, value in (row or {}).items()
        if str(label).strip().lower() not in ROW_TAG_ONLY_LABELS
    )


#: What a line carries its UNIT PRICE in. Imports call it item_unit_price, exports call it
#: Rate.
ROW_PRICE_LABELS = ("item_unit_price", "Rate", "unit_price")


def row_has_money(row: dict) -> bool:
    """Is this a line a declaration can be written from, or a case-breakdown line beneath one?

    An Allison invoice prints one priced line per product and then CONTINUATION lines under it
    carrying only the case and the case quantity - the same part number, no price, no amount,
    no description. They are not products, and on the job screen each reads "not found" in
    every box an operator has to fill. JOB-F48C5F carried 118 rows of which 44 were these.

    Only asked of a table that HAS a price or amount column. A Bill of Lading's container rows
    are numbered like line items and carry neither; dropping those would take the containers
    off the job, which is the fault delete_job_document_row's comment describes from the other
    side. Measured on production: 257 rows go, 0 of them crates, and the 59 rows that have an
    amount but no price all stay - a line with real value is never thrown away for want of a
    unit price.
    """
    priced_table = any(
        str(k).strip().lower() in {l.lower() for l in ROW_PRICE_LABELS + ROW_AMOUNT_LABELS}
        for k in (row or {})
    )
    if not priced_table:
        return True
    return bool(_by_label(row, ROW_PRICE_LABELS) or _by_label(row, ROW_AMOUNT_LABELS))


def _money(value) -> float:
    """A printed amount as a number. Anything unreadable is worth nothing, never an error."""
    try:
        return float(re.sub(r"[^0-9.]", "", str(value or "")) or 0) or 0.0
    except (TypeError, ValueError):
        return 0.0


def _crate_repeat_key(row: dict) -> tuple[str, str, str] | None:
    """What identifies the SAME crate line read twice: its material number, its unit price and
    its amount. Deliberately NOT the quantity - the repeat's quantity is the one thing that
    differs, because the two reads take it from different columns (see
    drop_crate_table_repeats)."""
    material = _by_label(row, ROW_MATERIAL_LABELS).strip()
    price = _by_label(row, ROW_PRICE_LABELS).strip()
    amount = _by_label(row, ROW_AMOUNT_LABELS).strip()
    if not material or not (price or amount):
        return None

    def _n(text: str) -> str:
        try:
            return "%.4f" % float(text.replace(",", ""))
        except (TypeError, ValueError):
            return text.casefold()

    return (material.casefold(), _n(price), _n(amount))


def drop_crate_table_repeats(rows: list[dict]) -> tuple[list[dict], int]:
    """Drop the returnable-packaging table where the MAIN row read has read it a second time.

    The crates are read by a call of their own (extract_returnable_rows_from_images), which
    is the only read that knows that table's columns. The main line-item read has no idea the
    table is special: it is a table of numbered rows on a page, so the reader returns it as
    products, and the job ends up carrying every crate twice.

    The two copies are not identical, which is why a plain duplicate check never caught this.
    They differ in exactly one column - the quantity:

        read by the crate call   material 29536522, qty 6   (its "# CONTAINERS" column)
        read as a product        material 29536522, qty 252 (its "QUANTITY" column, which is
                                                             the GOODS quantity restated)

    Everything else is the same, so the material, the unit price and the amount identify the
    pair. Measured on JOB-F48C5F (production, 10 Dec 2026): 46 of 46 bare rows matched a crate
    row exactly on those three, and the 15 genuine product rows matched none of them - a real
    product sharing a material number with its crate still prints its own price (31.79 against
    the crate's 161.58).

    Two guards keep a genuine product safe:
      - only a row with NO description at all is ever dropped. The crate copy has none, since
        that table prints no description column; every real line item does, and is the column
        a declaration is written from;
      - only where a crate row with the same material, price and amount is actually present,
        so a document whose crate read came back empty loses nothing.
    """
    from app.core.returnable_defaults import is_returnable_row

    crate_keys = {k for k in (_crate_repeat_key(r) for r in rows if is_returnable_row(r)) if k}
    if not crate_keys:
        return list(rows), 0
    kept, dropped = [], 0
    for row in rows:
        if (not is_returnable_row(row)
                and not _by_label(row, ROW_DESCRIPTION_LABELS).strip()
                and _crate_repeat_key(row) in crate_keys):
            dropped += 1
            continue
        kept.append(row)
    return kept, dropped


def _by_label(values: dict, wanted: tuple[str, ...]) -> str:
    """The first of `wanted` this dict carries, matched without regard to case."""
    if not values:
        return ""
    lowered = {str(k).strip().lower(): v for k, v in values.items()}
    for label in wanted:
        got = lowered.get(label.strip().lower())
        if str(got or "").strip():
            return str(got)
    return ""


def rows_value(rows: list[dict]) -> float:
    """What these line items add up to, in whichever column carries a row's money."""
    return sum(_money(_by_label(row, ROW_AMOUNT_LABELS)) for row in (rows or []))


def document_total(values: dict) -> float:
    """The total this document prints for its own line items, 0.0 if it prints none."""
    return _money(_by_label(values, ROW_TOTAL_LABELS))


def rows_fall_short(rows: list[dict], values: dict) -> bool:
    """Do these rows add up to materially less than the document says they should?

    A document that prints no total of its own can never be short - there is nothing to be
    short OF, and guessing one would condemn good reads.
    """
    printed = document_total(values)
    if printed <= 0:
        return False
    return rows_value(rows) < printed * ROWS_VALUE_FLOOR


def rows_overshoot(rows: list[dict], values: dict) -> bool:
    """Do these rows add up to materially MORE than the document says they should?

    Past the printed total means lines have been read twice - a page-by-page rescue can
    return the same table from two pages, and a combined invoice/packing list can have its
    lines claimed by both slots. A declaration carrying doubled lines is as wrong as one
    missing them, so this is reported, not quietly accepted.
    """
    printed = document_total(values)
    if printed <= 0:
        return False
    return rows_value(rows) > printed * (2 - ROWS_VALUE_FLOOR)


def closer_to_total(a: list[dict], b: list[dict], values: dict) -> list[dict]:
    """Of two reads of one document, whichever lands nearer the total it prints.

    Neither read has to be repeatable for this to work, which is the whole point. Reading a
    page at a time finds lines a single call never returns - 103 against 11 on JOB-2BE49C's
    invoice - but it does not find the SAME ones twice, and that is what sank it as a default
    (7 Dec 2026). Judged against the document's own total it no longer has to be repeatable,
    only checkable.

    Overshooting is not rewarded: a read that runs past the printed total has started
    inventing or double-counting lines, and is scored by how far past it went.
    """
    printed = document_total(values)
    if printed <= 0:
        return a if rows_value(a) >= rows_value(b) else b
    return a if abs(printed - rows_value(a)) <= abs(printed - rows_value(b)) else b


def _numeric_share(rows: list[dict], labels: list[str]) -> float:
    """What share of these rows carry one of their numeric columns."""
    wanted = [l for l in labels if l.lower() in ROW_NUMERIC_LABELS]
    real = [r for r in rows if any(str(v or "").strip() for v in r.values())]
    if not wanted or not real:
        return 1.0        # nothing to judge by - never call such a page badly read
    got = [r for r in real
           if any(str(r.get(l) or "").strip() for l in wanted)]
    return len(got) / len(real)


def _turned_copy(path: Path, degrees: int):
    """The same page turned, written beside the originals. None if it cannot be made."""
    try:
        import tempfile

        from PIL import Image

        out = Path(tempfile.gettempdir()) / "row_turn"
        out.mkdir(exist_ok=True)
        target = out / ("%s_t%d.png" % (path.stem, degrees))
        with Image.open(path) as im:
            im.rotate(-degrees, expand=True).save(target)   # negative = clockwise
        return target
    except Exception:  # noqa: BLE001 - a turn that cannot be made simply is not tried
        logger.exception("row read: could not turn %s", path)
        return None


def _crates_expected(doc_text: str | None, configured: bool = False) -> bool:
    """Whether a returnable-packaging table is expected on this document at all."""
    return bool(configured or (doc_text and _RETURNABLE_TABLE.search(doc_text)))


def _returnable_rows_rule(doc_text: str | None, configured: bool = False) -> str:
    """RETURNABLE_PACKAGING_ROWS, but only where such a table is actually expected.

    TWO ways to know, and either is enough:

    `configured` - this job's customer has returnable-packaging rules set up for them in
    Tenant Admin. That is a deliberate statement by a human that this customer ships crates,
    and it needs nothing read off the page at all.

    `doc_text` - the document's own text prints "returnable packaging". This was the only
    test until 7 Dec 2026, and on that day it silently stopped working everywhere: Document AI
    was switched off (OCR_ENGINE=pdftext), and a scanned invoice has no text layer, so 92% of
    documents now arrive with no text whatsoever. The rule could never fire again, and the
    crate lines quietly stopped being read.

    Still deliberately NOT unconditional. This is one shared row prompt, and adding a rule
    about a table that is not there costs real accuracy on ordinary line items - measured when
    it was first written: the live prompt read 9 of 9 product rows stably, the always-on
    candidate swapped material codes on 4 of 9.
    """
    return RETURNABLE_PACKAGING_ROWS if _crates_expected(doc_text, configured) else ""


def _row_count_hint(expected_row_count: int | None) -> str:
    """The one extra sentence expected_row_count adds to a row-extraction prompt - empty
    string (no change at all to the prompt) when it's None, which is every call site that
    doesn't have Document AI's own detected table geometry to offer."""
    if not expected_row_count:
        return ""
    return (
        f"\n\nThis document's table layout was independently detected to contain exactly "
        f"{expected_row_count} data row(s) (not counting any total/summary row). Return "
        f"exactly {expected_row_count} row-object(s)."
    )


def extract_document_rows(
    ocr_text: str, fields: list[dict], expected_row_count: int | None = None,
    model: str | None = None, tenant_id: str | None = None, returnable: bool = False,
    skip_crate_table: bool = False,
) -> list[dict[str, str | None]]:
    """Pull a REPEATING table out of a document: one dict per row, aligned across fields.

    Used for fields the admin ticked as "multiple values in this document" — a packing list
    or invoice line-item table. Alignment matters more than any single cell: row 3's
    description, quantity and price must come from the same physical row, so every field is
    requested in ONE call and the model is told to keep the arrays the same length.

    expected_row_count: the row count Document AI's own table geometry independently detected
    for this document (see app/core/docai.py's _table_row_count) — passed through by
    run_extraction when known, so the model reads with the same anchor a human proofreader
    would have (the actual printed row count), rather than guessing it purely from context.
    None (the default, and always the case for a chunked pass below — see _chunks) reproduces
    the exact prompt this function has always sent.

    Returns [] when OpenAI is unavailable or the document has no such table.
    """
    settings = get_settings()
    effective_model = model or settings.openai_model
    labels = [f["label"] for f in fields]
    if not settings.openai_api_key or not fields or not ocr_text.strip():
        return []

    pieces = _chunks(ocr_text)
    if len(pieces) > 1:
        # Rows ACCUMULATE - every pass contributes its own line items and they are kept in
        # document order. Seven invoices in one PDF have seven tables, and cutting the text at
        # 14,000 characters simply lost the last two along with every product on them.
        #
        # The overlap between passes can show one row twice, so a row identical to one already
        # collected is dropped. Two genuinely identical lines on the same invoice are rare, and
        # losing one of those is far better than inventing a duplicate line item on a customs
        # entry - a repeat is a quantity error, a gap is a missing product somebody notices.
        #
        # expected_row_count is deliberately NOT passed through to these per-chunk calls: it
        # names the WHOLE document's row count, and no single chunk knows how many of those
        # rows are its own - passing it down would tell every chunk to return the full count.
        logger.info("Row extraction: reading %d chars in %d passes",
                    len(ocr_text or ""), len(pieces))
        collected: list[dict[str, str | None]] = []
        seen: set[tuple] = set()
        for piece in pieces:
            for row in extract_document_rows(piece, fields, model=model, tenant_id=tenant_id):
                key = tuple((label, (row.get(label) or "").strip()) for label in labels)
                if key in seen:
                    continue
                seen.add(key)
                collected.append(row)
        return collected

    try:
        resp = create_chat_completion_with_retry(
            timeout=90,
            tenant_id=tenant_id,
            model=effective_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input. (On a
            # reasoning-family model this pin is translated/dropped - see
            # reasoning_safe_chat_params.)
            #
            # max_tokens caps the RESPONSE, not the input - found live on JOB-C9A21E: a
            # 12-page, 144-line invoice chunked into ~55-row pieces, each needing well over
            # 3000 tokens of JSON just to hold its own rows. The response got cut off
            # mid-JSON, json.loads() below threw, and the except clause silently returned []
            # for every chunk - a deterministic zero-products result that re-running could
            # never fix, since the same truncation happened every time on the same input.
            # 12000 comfortably covers a chunk many times denser than that one, still well
            # under gpt-4o-mini's 16,384-token output ceiling.
            **reasoning_safe_chat_params(effective_model, temperature=0, max_tokens=12000),
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You read the LINE-ITEM TABLE out of a document's OCR text. The document "
                        "lists products, one per row. Return EVERY row, in the order they "
                        "appear, as a JSON object: {\"rows\": [ {field: value}, ... ]}. "
                        "Each row object uses exactly the requested field names. "
                        "CRITICAL: one object per PHYSICAL ROW of the table — values in the same "
                        "object must come from the same row. " + ROW_IS_A_PRODUCT
                        + (RETURNABLE_PACKAGING_SKIP if skip_crate_table
                           else _returnable_rows_rule(ocr_text, returnable))
                        + "Use null for a field a row does not "
                        "have. Do NOT include the TOTAL/summary row. Do NOT merge rows. Do NOT "
                        "invent rows. If the document has no repeating table, return an empty list."
                        + LETTERS_ARE_NOT_DIGITS
                        + DATE_DAY_FIRST_ISO
                        + NUMBERS_IN_STANDARD_FORM
                        + TWIN_BLOCKS_STAY_WHOLE
                        + CHECKLIST_SUBSTITUTE_DOCUMENT
                        + FIELD_INSTRUCTIONS_WIN
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Fields to read from each row:\n"
                        + "\n".join(_field_lines(fields))
                        + "\n\nReturn {\"rows\": [...]} where each object has exactly these keys: "
                        + ", ".join(labels)
                        + _row_count_hint(expected_row_count)
                        + "\n\n--- OCR TEXT ---\n"
                        + ocr_text
                    ),
                },
            ],
        )
        if resp.choices[0].finish_reason == "length":
            # Even 12000 wasn't enough for this chunk - say so plainly rather than letting a
            # downstream JSON parse error (if any) read as a generic, unexplained failure.
            logger.warning(
                "Row extraction: response hit the token cap and was cut off mid-answer - "
                "some or all rows in this chunk may be missing."
            )
        data = json.loads(resp.choices[0].message.content or "{}")
        rows = data.get("rows") or []
        if not isinstance(rows, list):
            rows = []
        if not rows:
            # The model sometimes answers column-wise — {"item_quantity": [...], ...} — instead
            # of row-wise, which silently cost us every row. Transpose it back: element i of
            # each array belongs to row i, which is the same alignment guarantee.
            columns = {
                label: data[label] for label in labels
                if isinstance(data.get(label), list)
            }
            if columns:
                depth = max(len(v) for v in columns.values())
                rows = [
                    {label: (vals[i] if i < len(vals) else None) for label, vals in columns.items()}
                    for i in range(depth)
                ]
                logger.info("Row extraction: transposed %d column-wise result(s)", depth)
        out: list[dict[str, str | None]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            clean = {}
            for label in labels:
                v = row.get(label)
                clean[label] = None if v in (None, "", "null") else str(v)
            # Skip rows where nothing at all was found.
            if any(v for v in clean.values()):
                out.append(clean)
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("Row extraction failed: %s", exc)
        return []


def _field_lines(fields: list[dict]) -> list[str]:
    lines = []
    for f in fields:
        variations = ", ".join(f.get("variations") or []) or "(none)"
        line = (
            f'- "{f["label"]}": {f.get("prompt") or f.get("description") or ""} '
            f"(may be captioned as: {variations})"
        )
        # The tariff code is the one field whose caption genuinely differs from document to
        # document - CTH, HS Code, HSN, HTS, RITC, ITC-HS are all the same column (see
        # tariff_codes). Attached to the FIELD rather than to the whole prompt, so a job
        # carrying no tariff field pays nothing for it.
        if is_tariff_code_field(f.get("label")):
            line += "\n    " + TARIFF_CODE_SYNONYMS
        # What the Super Admin's CROP actually saw on the reference document. This is the
        # whole point of drawing a box: it is evidence about which part of the page this
        # field lives in and what its value looks like. Without it the model reads the
        # document blind and, where two candidates fit the wording, picks arbitrarily —
        # which is how a Port of Loading came back as the inland Place of Receipt.
        if f.get("anchor_text"):
            line += f"\n    On the reference document the text around this box read: \"{f['anchor_text']}\""
        if f.get("example"):
            line += (
                f"\n    On the reference document this field read: \"{f['example']}\" — use this"
                " only to recognise WHICH field is meant and the SHAPE of its value."
                " NEVER copy it as the answer: this job is a different shipment and the real"
                " value will differ."
            )
        if f.get("format_hint"):
            line += f"\n    Expected shape: {f['format_hint']}"
        # A tenant's formatting note applies to THIS column's value only. Kept on its own
        # line so it cannot be mistaken for an instruction about the reply's overall shape.
        if f.get("format"):
            line += f'\n    Format this column\'s value as: {f["format"]}'
        lines.append(line)
    return lines


# ---------------------------------------------------------------- copy from the PDF text
# FieldMark.copy_from_pdf_text (24 Dec 2026). Documents are read from their page pictures, and a
# picture read can drop or swap a digit of a long number - "1182969060" came out as "118296060"
# and "1182960960" on MAA/AI/39114, and its 21.12.2026 invoice dates as 12-Dec-2026. A typed PDF
# carries the exact characters in its own text layer, so a field ticked "copy exactly from the
# PDF text" is read once more, on its own, with the page pictures AND that text: the pictures
# say WHICH value it is, the text gives its exact characters. Tested on 88 real invoices and
# packing lists (production, 23 Dec): misread invoice numbers 83/151 right as read today,
# 150/150 with the text; numbers already right stayed right (24/24).

#: A page with fewer non-space characters than this is a scan with a stray line of text (a
#: parcel ID, a page number) - it has no text layer worth copying from, and is left alone.
MIN_TEXT_LAYER_CHARS = 150
#: How much of the document's text goes with the pictures.
EXACT_TEXT_MAX_CHARS = 15000

COPY_FROM_PDF_TEXT = (
    "\n\nPAGE TEXT. Below is the text this PDF itself carries (its own text layer). It is exact: "
    "every number and date in it is printed character for character. Use the page images to see "
    "WHICH value each field is, then copy that value's characters from this text, not from the "
    "picture - the picture can blur or drop a digit, the text cannot. When a date is printed "
    "with numbers only, it keeps the same day and month as in this text. A value the images "
    "show that this text does not contain: read it from the images.\n"
)


def header_pages(image_paths: list[Path]) -> list[Path]:
    """The pages a document's header values are read from: the first ones, and the last ones of a long document."""
    first = image_paths[:MAX_VISION_PAGES]
    return first + image_paths[MAX_VISION_PAGES:][-LAST_VISION_PAGES:]


def _start_and_end(text: str) -> str:
    """The text of a long document cut in the middle, not at the end: the totals are there."""
    if len(text) <= EXACT_TEXT_MAX_CHARS:
        return text
    end = EXACT_TEXT_MAX_CHARS // 4
    return text[:EXACT_TEXT_MAX_CHARS - end] + "\n...\n" + text[-end:]


def has_text_layer(text: str | None) -> bool:
    """Does this document carry a real text layer (a typed PDF, not a scan)?"""
    return len(re.sub(r"\s+", "", text or "")) >= MIN_TEXT_LAYER_CHARS


def extract_exact_from_pdf_text(
    image_paths: list[Path], fields: list[dict], page_text: str, model: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, str | None]:
    """Read `fields` from the page pictures together with the document's own text, copying
    each value's characters from the text (see COPY_FROM_PDF_TEXT). Same contract as
    extract_document_fields_from_images: label -> value or None, every label present, None
    for all of them when the call fails - the caller then keeps what the ordinary read found.
    Only for fields ticked copy_from_pdf_text, on a document with a text layer."""
    settings = get_settings()
    effective_model = model or settings.openai_model
    labels = [f["label"] for f in fields]
    if not settings.openai_api_key or not fields or not image_paths or not has_text_layer(page_text):
        return {label: None for label in labels}
    try:
        content: list[dict] = [
            {
                "type": "text",
                "text": (
                    "Read this document's page image(s) and extract these fields. Different "
                    "documents caption the same field differently — match by meaning and the "
                    "listed caption variations. The word JSON must appear here: return a JSON "
                    "object.\n"
                    + ABSENT_MEANS_NULL
                    + ONLY_THE_VALUE
                    + SIDEWAYS_PAGES
                    + LETTERS_ARE_NOT_DIGITS
                    + DATE_DAY_FIRST_ISO
                    + NUMBERS_IN_STANDARD_FORM
                    + TWIN_BLOCKS_STAY_WHOLE
                    + CHECKLIST_SUBSTITUTE_DOCUMENT
                    + FIELD_INSTRUCTIONS_WIN
                    + "\n\nFields:\n"
                    + "\n".join(_field_lines(fields))
                    + "\n\nReturn a JSON object keyed by exactly these field names: "
                    + ", ".join(labels)
                    + COPY_FROM_PDF_TEXT
                    + "--- PAGE TEXT START ---\n"
                    + _start_and_end(page_text or "")
                    + "\n--- PAGE TEXT END ---"
                ),
            }
        ]
        for path in header_pages(image_paths):
            b64 = base64.b64encode(path.read_bytes()).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        resp = create_chat_completion_with_retry(
            timeout=90,
            tenant_id=tenant_id,
            model=effective_model,
            **reasoning_safe_chat_params(effective_model, temperature=0, max_tokens=300),
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": content}],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        return {label: (None if data.get(label) in (None, "", "null") else str(data.get(label)))
                for label in labels}
    except Exception as exc:  # noqa: BLE001 - the ordinary read's value is kept
        logger.warning("Copy-from-PDF-text read failed: %s", exc)
        return {label: None for label in labels}


def extract_document_fields_from_images(
    image_paths: list[Path], fields: list[dict], model: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, str | None]:
    """Vision fallback — read the field values straight from the page images with OpenAI
    when OCR (Document AI) is unavailable, or the vision engine was chosen deliberately.
    Same contract as extract_document_fields. `model` overrides the configured
    `settings.openai_model` for this call only - see extract_document_fields's docstring."""
    settings = get_settings()
    effective_model = model or settings.openai_model
    labels = [f["label"] for f in fields]
    if not settings.openai_api_key or not fields or not image_paths:
        return {label: None for label in labels}

    try:
        content: list[dict] = [
            {
                "type": "text",
                "text": (
                    "Read this document's page image(s) and extract these fields. Different "
                    "documents caption the same field differently — match by meaning and the "
                    "listed caption variations. The word JSON must appear here: return a JSON "
                    "object.\n"
                    # The same two rules the OCR reader gets. This is the fallback for the very
                    # documents OCR could not read, so it is the LAST place that should be
                    # guessing - and it had the weaker wording of the two.
                    + ABSENT_MEANS_NULL
                    + ONLY_THE_VALUE
                    + SIDEWAYS_PAGES
                    + LETTERS_ARE_NOT_DIGITS
                    + DATE_DAY_FIRST_ISO
                    + NUMBERS_IN_STANDARD_FORM
                    + TWIN_BLOCKS_STAY_WHOLE
                    + CHECKLIST_SUBSTITUTE_DOCUMENT
                    + FIELD_INSTRUCTIONS_WIN
                    + "\n\nFields:\n"
                    + "\n".join(_field_lines(fields))
                    + "\n\nReturn a JSON object keyed by exactly these field names: "
                    + ", ".join(labels)
                ),
            }
        ]
        for path in header_pages(image_paths):
            b64 = base64.b64encode(path.read_bytes()).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

        resp = create_chat_completion_with_retry(
            timeout=90,
            tenant_id=tenant_id,
            cache_instruction=True,
            model=effective_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input. (On a
            # reasoning-family model this pin is translated/dropped - see
            # reasoning_safe_chat_params.)
            **reasoning_safe_chat_params(effective_model, temperature=0, max_tokens=900),
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": content}],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        out: dict[str, str | None] = {}
        for label in labels:
            val = data.get(label)
            out[label] = None if val in (None, "", "null") else str(val)
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("Vision extraction failed: %s", exc)
        return {label: None for label in labels}


def extract_document_rows_from_images(
    image_paths: list[Path], fields: list[dict], expected_row_count: int | None = None,
    model: str | None = None, tenant_id: str | None = None, doc_text: str | None = None,
    returnable: bool = False, turn_empty: bool = False, _turned_once: bool = False,
    skip_crate_table: bool = False,
) -> list[dict[str, str | None]]:
    """Vision fallback for a LINE-ITEM TABLE. Same contract as extract_document_rows, including
    expected_row_count (see its docstring there) - None reproduces the exact prompt this
    function has always sent. `model` overrides the configured `settings.openai_model` for
    this call only - see extract_document_fields's docstring.

    Single fields have had an image fallback since the beginning, but rows did not: when OCR
    returned nothing, every line item was dropped with no error anywhere, while the single
    fields on the same document still came back. A partly-filled job looked like a complete one.

    image_paths beyond MAX_VISION_PAGES used to be dropped - found live on JOB-C9A21E under
    the page_images engine (every document read by image regardless of OCR text): a
    12-page invoice and an 18-page packing list each silently lost every page past the 6th, no
    matter how many times the job was rerun, since this function used to just slice
    image_paths[:MAX_VISION_PAGES] and never look at the rest.

    A MULTI-PAGE DOCUMENT IS READ A PAGE AT A TIME (7 Dec 2026). Several pages in one call look
    like they should be cheaper, and they are - but the model reads the first item table it
    finds and stops, and the continuation pages come back as nothing at all. Measured on
    JOB-F48C5F's 4-page Allison invoice, production, with no Document AI involved:

        all 4 pages in one call   15 rows   <- exactly what the job had
        page 3 on its own         15 rows
        page 4 on its own         31 rows   <- never returned by the one-call read
        a page at a time          46 rows

    Page 4 is the continuation of page 3's table, and on its own it reads perfectly. It is not
    an orientation problem: page 4 is scanned sideways and still gives those 31 rows as it is
    (turned, it gives 35 and starts misreading SAE#3N as SAF#3N).

    The same page images are sent either way, and the images are what the call is charged for;
    only the instruction is repeated per page. A one-page document is unchanged.

    Rows ACCUMULATE across pages (same reasoning as extract_document_rows' own text chunking) -
    no overlap/dedup, since a page is either sent whole or not at all, never split mid-row the
    way text can be, and two pages of one table hold different rows of it.
    """
    settings = get_settings()
    effective_model = model or settings.openai_model
    labels = [f["label"] for f in fields]
    if not settings.openai_api_key or not fields or not image_paths:
        return []

    if len(image_paths) > VISION_PAGES_PER_CALL:
        collected: list[dict[str, str | None]] = []
        for i in range(0, len(image_paths), VISION_PAGES_PER_CALL):
            batch = image_paths[i: i + VISION_PAGES_PER_CALL]
            # expected_row_count names the WHOLE document's count - no single page knows how
            # many of those rows are its own, so (like the text path) it is not passed down.
            #
            # The crate rule is kept OUT of this first read, whatever the caller asked for.
            # It names a MATERIAL column and a CONTAINER column and does not stay inside its
            # own table: carried into an ordinary product page it does real damage. Measured
            # on SIT, 7 Dec 2026, on JOB-F48C5F's invoice - page 4 read 31 products without
            # it and 0 with it, and page 2 turned into 42 crate rows with nothing in them.
            rows = extract_document_rows_from_images(
                batch, fields, model=model, tenant_id=tenant_id, doc_text=None,
                returnable=False, skip_crate_table=skip_crate_table)
            # A page that gave rows but almost no NUMBERS has not been read properly: on a
            # sideways scan the reader lines the columns up wrongly - it put a PO number in
            # the material column and lost the quantities (JOB-F48C5F page 4: 32 rows, 21
            # quantities as it is; 28 rows and 28 quantities turned upright). page_turn.py
            # cannot help here - its pixel check reads this page at 1.137, inside its unsure
            # band - so the page itself is asked again, turned. ONE extra read, only for a
            # page that already came back unusable, and only kept if it reads better.
            if rows and _numeric_share(rows, labels) < ROW_NUMERIC_FLOOR:
                turned = _turned_copy(batch[0], ROW_RETRY_TURN) if len(batch) == 1 else None
                if turned is not None:
                    other = extract_document_rows_from_images(
                        [turned], fields, model=model, tenant_id=tenant_id, doc_text=None,
                        returnable=False)
                    if _numeric_share(other, labels) > _numeric_share(rows, labels):
                        logger.info("row read: %s read again turned %d - numbers on %.0f%% of "
                                    "rows instead of %.0f%%", batch[0].name, ROW_RETRY_TURN,
                                    100 * _numeric_share(other, labels),
                                    100 * _numeric_share(rows, labels))
                        rows = other
            # A page that holds no ordinary product line is where a crate table can be -
            # Allison prints theirs on a page of its own. Only such a page is read again with
            # the rule, so a page that did find products is never put at risk, and the extra
            # call only ever happens on a page that returned nothing at all.
            if not rows and not skip_crate_table and _crates_expected(doc_text, returnable):
                rows = extract_document_rows_from_images(
                    batch, fields, model=model, tenant_id=tenant_id, doc_text=doc_text,
                    returnable=True)
            collected.extend(rows)
        return collected

    try:
        content: list[dict] = [
            {
                "type": "text",
                "text": (
                    "Read the LINE-ITEM TABLE from this document's page image(s). The document "
                    "lists products, one per row. Return EVERY row, in the order they "
                    # The word "JSON" must appear here: the API rejects response_format
                    # json_object outright if no message mentions it.
                    'appear, as a JSON object: {"rows": [ {field: value}, ... ]}. CRITICAL: one object per '
                    "PHYSICAL ROW — values in the same object must come from the same row. "
                    + ROW_IS_A_PRODUCT
                    + (RETURNABLE_PACKAGING_SKIP if skip_crate_table
                       else _returnable_rows_rule(doc_text, returnable))
                    + "Use null for a field a row does not have. Do NOT include the TOTAL/summary "
                    "row. Do NOT merge rows. Do NOT invent rows."
                    + SUMMARY_PAGES_ARE_NOT_LINE_ITEMS
                    + SIDEWAYS_PAGES
                    + LETTERS_ARE_NOT_DIGITS
                    + DATE_DAY_FIRST_ISO
                    + NUMBERS_IN_STANDARD_FORM
                    + TWIN_BLOCKS_STAY_WHOLE
                    + CHECKLIST_SUBSTITUTE_DOCUMENT
                    + FIELD_INSTRUCTIONS_WIN
                    + "\n\nFields to read from each row:\n"
                    + "\n".join(_field_lines(fields))
                    + "\n\nEach row object uses exactly these keys: "
                    + ", ".join(labels)
                    + _row_count_hint(expected_row_count)
                ),
            }
        ]
        for path in image_paths:
            b64 = base64.b64encode(path.read_bytes()).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

        resp = create_chat_completion_with_retry(
            # A batch of up to MAX_VISION_PAGES full page images is a slow round trip - 120s
            # was already timing out on a single 12-image request before batching existed;
            # kept generous even now that a batch is capped at 6 pages.
            timeout=180,
            tenant_id=tenant_id,
            cache_instruction=True,
            model=effective_model,
            # On a reasoning-family model this pin is translated/dropped - see
            # reasoning_safe_chat_params.
            #
            # max_tokens caps the RESPONSE, not the images - same failure mode as
            # extract_document_rows' own token cap (see its comment): a batch of 6 dense pages
            # can hold 70+ rows, which needs well over 3000 tokens of JSON to return whole.
            **reasoning_safe_chat_params(effective_model, temperature=0, max_tokens=12000),
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": content}],
        )
        if resp.choices[0].finish_reason == "length":
            logger.warning(
                "Vision row extraction: response hit the token cap and was cut off mid-answer "
                "- some or all rows in this batch may be missing."
            )
        data = json.loads(resp.choices[0].message.content or "{}")
        rows = data.get("rows")
        if not isinstance(rows, list):
            return []
        out: list[dict[str, str | None]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            clean = {label: (None if row.get(label) in (None, "", "null") else str(row.get(label))) for label in labels}
            if any(v for v in clean.values()):
                out.append(clean)
        # ONE PAGE THAT CAME BACK WITH NO NUMBERS AT ALL IS A PAGE READ DOWN THE IMAGE INSTEAD
        # OF ALONG THE TABLE. Turn it and ask once more.
        #
        # This used to live only inside the batching loop above, which runs only for documents
        # with MORE than VISION_PAGES_PER_CALL pages - so on a 5-page invoice it never ran at
        # all, and on a 7-page one it reached only the leftover last page. The pages that
        # actually needed turning never got turned. Measured on JOB-2BE49C's invoice: page 2
        # returned 58 rows with not one number on any of them and page 5 another 10, which is
        # the half of that invoice that never reached the declaration.
        #
        # ROW_TURN_FLOOR, not ROW_NUMERIC_FLOOR: a CORRECT read of page 1 of the same invoice
        # sits at 41%, because Allison prints case-breakdown lines that carry no price of
        # their own. Judging a single page by the 50% floor would pay to turn a page that was
        # read perfectly well.
        # An empty page has to be asked by NAME, not by its score: _numeric_share([]) is 1.0,
        # so "did this page come back without its numbers" answers no for a page that came
        # back without anything at all. Fixing only which turned read to KEEP left this test
        # still refusing to start, and JOB-835CE0 stayed on 17 rows and 50% of its invoice in
        # every single run.
        if (not _turned_once and len(image_paths) == 1
                and ((turn_empty and not out)
                     or (out and _numeric_share(out, labels) < ROW_TURN_FLOOR))):
            for degrees in ROW_RETRY_TURNS:
                turned = _turned_copy(image_paths[0], degrees)
                if turned is None:
                    continue
                other = extract_document_rows_from_images(
                    [turned], fields, expected_row_count, model=model, tenant_id=tenant_id,
                    doc_text=doc_text, returnable=returnable, _turned_once=True,
                    skip_crate_table=skip_crate_table)
                # A TURN MUST NOT BUY ITS NUMBERS BY LOSING LINES. Numbers alone decided this
                # until 8 Dec 2026 and it made a bad trade on JOB-845C0E: "12 row(s) with
                # numbers on 100% of them, instead of 31 row(s) on 0%" - nineteen lines gone
                # to win on a measure that counts only the ones left. A turn that reads the
                # page properly keeps its lines: page 2 of JOB-2BE49C went 58 rows to 53.
                # An EMPTY read is not a good read, it is no read. _numeric_share returns
                # 1.0 for it - "nothing here to judge, never call this badly read" - which is
                # right everywhere else and exactly wrong here: it scores an empty page as
                # perfect, so no turned read could ever beat it and the turn could never fire.
                # Anything at all beats nothing.
                if other and (not out or (
                        len(other) >= len(out) * ROW_TURN_KEEPS_LINES
                        and _numeric_share(other, labels) > _numeric_share(out, labels))):
                    # Note it beside the page so the job's own copy can be turned to match.
                    # Until now the turn lived in a temp file and was thrown away, so the
                    # VALUES came out right while the operator still saw the page on its
                    # side - which is what everyone actually looks at.
                    try:
                        from app.core.page_turn import set_turn
                        set_turn(image_paths[0], degrees)
                    except Exception:  # noqa: BLE001 - noting it must never fail a read
                        logger.exception("row read: could not note the turn for %s",
                                         image_paths[0])
                    logger.info(
                        "row read: %s read again turned %d - %d row(s) with numbers on %.0f%% "
                        "of them, instead of %d row(s) on %.0f%%", image_paths[0].name,
                        degrees, len(other), 100 * _numeric_share(other, labels),
                        len(out), 100 * _numeric_share(out, labels))
                    return other
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("Vision row extraction failed: %s", exc)
        return []


def field_spec(mark, inline_format: bool = True) -> dict:
    """Everything the model is told about ONE field, from its mark. ONE implementation.

    There were three: the real job run, the wizard's demo, and its test-extract. Only the job
    run passed `example` and `anchor_text` - the evidence captured when the Super Admin drew
    the box - so the wizard's own "test this against another document" measured something the
    live system does not do. A template could look right in the wizard and read the wrong field
    in production, and nothing in either screen would say why.

    `inline_format` folds a tenant's formatting note into the instruction. Row extraction wants
    it as a per-column hint instead: its reply must keep the {"rows": [...]} shape, and a note
    like "show them separately" appended to the instruction reshapes the whole answer into
    per-column arrays, losing every row.
    """
    prompt = mark.extraction_prompt or ""
    fmt = getattr(mark, "tenant_format_prompt", None)
    if fmt and inline_format:
        prompt = f"{prompt}\nThen format the value as follows: {fmt}"
    spec = {
        "label": mark.label_name,
        "prompt": prompt,
        "variations": mark.anchor_variations or [],
        "description": mark.semantic_description,
        # Evidence from the crop. Passing it is what makes drawing a box worth more than a bare
        # text instruction: the model gets a reference for where the field sits and what its
        # value looks like, and can still reason from meaning when a new layout differs.
        "example": (mark.example_value or "")[:120],
        "anchor_text": (mark.detected_anchor or "")[:160],
        "format_hint": (getattr(mark, "value_format_hint", None) or "")[:120],
    }
    if fmt and not inline_format:
        spec["format"] = fmt
    return spec
