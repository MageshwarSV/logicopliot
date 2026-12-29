"""An invoice whose number is on no other invoice of the shipment never loses the Invoice slot.

When several files claim one slot, the files that claimed only that slot win and a file that claimed two
(an "INVOICE & PACKING LIST") is taken out of it. That rule keeps ONE invoice from being filed twice. It also
dropped real invoices: MAA/AI/39703 (production, 29 Dec 2026) went into the ERP without three of its fifty -
KOA Denko 2026039419 and 2026040749, TDK 852502256 - because each was one page that is invoice and packing
list at once, beside 47 invoice-only files. JOB-C0439F (Sea Import, 17 Dec) kept one invoice of eight.

The number tells the two cases apart. The invoice is kept when the number read on its own pages stands on no
other file that is taken as an invoice; with the same number elsewhere, or none to be read, the slot is
contested exactly as before. Only for a file claimed as nothing but invoice and packing list: a waybill or an
arrival notice that also looked like an invoice still loses. So does a pro forma beside a real invoice, and a
page headed PACKING LIST that only names an invoice.
"""
from __future__ import annotations

import logging
import re

from app.core import doc_sets
from app.core.scanned_invoice_numbers import recall

logger = logging.getLogger(__name__)

_MIN = 5            # a shorter number stands by chance in other papers
_PRO_FORMA = re.compile(r"\bpro\s*-?\s*forma\b", re.I)
_HEAD_LINES = 6
_HEADED_INVOICE = re.compile(
    r"\b(?:COMMERCIAL|TAX|EXPORT|SHIPPING|SALES|CUSTOMS)\s+INVOICE\b(?!\s*(?:NO|NUMBER|DATE|#))"
    r"|\bINVOICE\s*(?:&|AND|CUM|/|-|WITH)\s*(?:DETAILED\s+)?PACKING"
    r"|\bPACKING\s*(?:LIST|SLIP)?\s*(?:&|AND|CUM|/|-)\s*(?:COMMERCIAL\s+)?INVOICE"
    r"|^[\W_]*INVOICE[\W_]*$", re.I | re.M)


def _pages(f: dict) -> int:
    return max([len(f.get("kept_pages") or [])] + [n for n, _ in (f.get("page_images") or [])])


def _numbers(f: dict, pages=None) -> set[str]:
    """The invoice numbers read on these pages: what the page reader saw, else what the text prints."""
    texts, tokens = f.get("kept_pages") or [], f.get("kept_tokens") or []
    images = dict(f.get("page_images") or [])
    out = set()
    for n in pages or range(1, _pages(f) + 1):
        number = recall(images[n]) if images.get(n) else None
        if not number and n <= len(texts):
            number = doc_sets.page_invoice_number("Invoice", texts[n - 1] or "",
                                                  tokens[n - 1] if n <= len(tokens) else None)
        key = doc_sets.normalise_key(number)
        if len(key) >= _MIN and sum(c.isdigit() for c in key) >= 3:
            out.add(key)
    return out


def _number_in_its_name(f: dict, pages: list[int]) -> set[str]:
    """The file is named after its number and prints it: "2026039419_FLX+016.pdf". For a layout whose label the
    text reading does not know (KOA Denko prints the value above "INVOICE NO.")."""
    texts = f.get("kept_pages") or []
    printed = doc_sets.normalise_key(" ".join(texts[n - 1] or "" for n in pages if n <= len(texts)))
    stem = re.sub(r"\.[A-Za-z]{3,4}$", "", str(f.get("name") or ""))
    return {t.upper() for t in re.findall(r"[A-Za-z0-9]+", stem)
            if sum(c.isdigit() for c in t) >= 6 and t.upper() in printed}


def _headed_invoice(f: dict, pages: list[int]) -> bool:
    """Is one of these pages headed INVOICE, by the title the page reader saw or by its own text?"""
    from app.core.classifier_common import _page_title_read, headed_packing_list_only

    texts, images = f.get("kept_pages") or [], dict(f.get("page_images") or [])
    for n in pages:
        title = _page_title_read(images.get(n)) or ""
        text = (texts[n - 1] or "") if n <= len(texts) else ""
        if title:
            if "INVOICE" in title.upper():
                return True
        elif not headed_packing_list_only(text) and _HEADED_INVOICE.search(text):
            return True
    return False


def _stands_in(number: str, f: dict) -> bool:
    """Is this invoice number anywhere on another file - read off a page, printed, or in its name?"""
    if any(doc_sets.same_number(number, other) for other in _numbers(f)):
        return True
    if number in doc_sets.normalise_key(" ".join(f.get("kept_pages") or [f.get("text") or ""])):
        return True
    name = str(f.get("name") or "")
    return number in doc_sets.normalise_key(name) or any(
        number.endswith(part) for part in re.findall(r"\d{4,}", name))


def _pro_forma(f: dict) -> bool:
    from app.core.classifier_common import _page_title_read

    first = ((f.get("kept_pages") or [f.get("text") or ""]) or [""])[0] or ""
    head = " ".join([ln for ln in first.splitlines() if ln.strip()][:_HEAD_LINES])
    title = _page_title_read(dict(f.get("page_images") or []).get(1)) or ""
    return bool(_PRO_FORMA.search(f"{title} {head} {f.get('name') or ''}"))


def _kind(cand: dict) -> str:
    if cand.get("doc_type") == "Invoice":
        return "invoice"
    name = f"{cand.get('doc_type') or ''} {cand.get('name') or ''}".lower().replace(" ", "")
    return "packing" if "packinglist" in name else "other"


def own_invoice_number(files: list[dict], i: int, claims: list[list[dict]], key: str,
                       by_key: dict[str, dict]) -> str | None:
    """The number that keeps file `i` in the Invoice slot `key`, or None: contested as before. Never raises."""
    try:
        if _kind(by_key.get(key) or {}) != "invoice":
            return None
        if any(_kind(by_key.get(m["key"]) or {}) == "other" for m in claims[i]):
            return None
        pages = sorted({p for m in claims[i] if m["key"] == key for p in m.get("pages") or []})
        mine = _numbers(files[i], pages) or _number_in_its_name(files[i], pages)
        if not mine or not _headed_invoice(files[i], pages):
            return None
        others = [f for n, f in enumerate(files) if n != i and any(m["key"] == key for m in claims[n])]
        if _pro_forma(files[i]) and not all(_pro_forma(f) for f in others):
            return None
        if any(_stands_in(number, f) for number in mine for f in others):
            return None
        return sorted(mine)[0]
    except Exception:  # noqa: BLE001 - a check, never a reason a file is not sorted
        logger.exception("classify: %s: own invoice number not checked", files[i].get("name"))
        return None
