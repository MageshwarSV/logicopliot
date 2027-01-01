"""A forwarder's freight bill is a freight document, never the shipment's invoice (template switch, off).

The forwarder's own charges come as an invoice too: "PRO FORMA TAX INVOICE" with International Freight, CC Fees and
Delivery Order Fee. Its invoice words put it in the Invoice slot as well as the Freight slot (5WAY, JOB-CE90FC and
JOB-BC0C84, Dec 2026). There it reads as a goods invoice, and a mail that brought only the BL and this bill looks
as if its invoice had come.

On a template with the switch on (TemplateGroup.freight_bills_apart) such a page leaves the Invoice slot and is
filed as Freight only. What the page SAYS decides, not its title: a pro forma for goods stays an invoice. Without a
freight slot on the template nothing moves.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# What a forwarder charges for. Several different ones on a page are needed: a goods invoice prints freight and
# insurance as two lines of its own total.
_FREIGHT = re.compile(r"\b(?:international|ocean|sea|air)\s*freight\b(?!\s*(?:import|export))|\bfreight\s*(?:charges?|amount)\b",
                      re.I)
_CHARGES = [re.compile(p, re.I) for p in (
    r"\bCC\s*fees?\b|\bcollection\s*(?:fees?|charges?)\b",
    r"\bdelivery\s*order\s*(?:fees?|charges?)\b|\bD\.?/?O\.?\s*(?:fees?|charges?)\b",
    r"\bTHC\b|\bterminal\s*handling\b",
    r"\bBAF\b|\b(?:fuel|bunker|security)\s*(?:surcharge|adjustment)\b",
    r"\bCFS\s*(?:fees?|charges?)\b|\bde-?stuffing\b",
    r"\b(?:documentation|B/?L|AWB|airway\s*bill)\s*(?:fees?|charges?)\b",
    r"\b(?:handling|agency|break\s*bulk|destination|origin)\s*(?:fees?|charges?)\b",
    r"\b996[57]\d{2}\b",                     # SAC of transport / transport support services
)]
_MIN_CHARGES = 2                             # besides the freight itself
# Words of an invoice for goods.
_GOODS = re.compile(r"\bcommercial\s*invoice\b|\bunit\s*price\b|\bcountry\s*of\s*origin\b|\bpart\s*(?:no|number)\b"
                    r"|\bpacking\s*list\b|\bH\.?S\.?\s*code\b", re.I)
_BILL_TITLE = re.compile(r"\bpro\s*-?\s*forma\b|\bfreight\s*(?:invoice|bill)\b", re.I)


def is_freight_bill(text: str | None) -> bool:
    """Does this page bill freight and the forwarder's services, and no goods?"""
    t = text or ""
    if not _FREIGHT.search(t) or _GOODS.search(t):
        return False
    return sum(1 for p in _CHARGES if p.search(t)) >= _MIN_CHARGES


def _first_line(text: str | None) -> str:
    return next((" ".join(ln.upper().split()) for ln in (text or "").splitlines() if ln.strip()), "")


def _bill_pages(f: dict, claimed_as_freight: set[int]) -> set[int]:
    from app.core.classifier_common import _page_title_read

    texts, images = f.get("kept_pages") or ([f["text"]] if f.get("text") else []), dict(f.get("page_images") or [])
    out, heads = set(), set()
    for n in range(1, max([len(texts), *images]) + 1):
        text = (texts[n - 1] or "") if n <= len(texts) else ""
        if text.strip():
            hit = is_freight_bill(text)
            # its next page repeats the heading and may hold no charge ("DRAFT")
            if not hit and _first_line(text) in heads and not _GOODS.search(text):
                hit = True
            if hit:
                heads.add(_first_line(text))
        else:       # a scan: the title the page reader saw, and it read the page as freight too
            hit = n in claimed_as_freight and bool(_BILL_TITLE.search(_page_title_read(images.get(n)) or ""))
        if hit:
            out.add(n)
    return out


def keep_out_of_invoice(files: list[dict], claims: list[list[dict]], candidates: list[dict], on: bool) -> None:
    """Move every freight bill page claimed as an invoice to the freight slot. Changes `claims` in place;
    runs before the files compete for a slot, so a bill never pushes the real invoice out. Never raises."""
    if not on:
        return
    invoice = {c["key"] for c in candidates if c.get("doc_type") == "Invoice"}
    freight = [c["key"] for c in candidates if c["key"] not in invoice and (
        c.get("doc_type") == "Freight" or re.search(r"fr(?:ei|ie|i)ght", c.get("name") or "", re.I))]
    if not invoice or not freight:
        return
    for i, f in enumerate(files):
        try:
            if i >= len(claims) or not any(m["key"] in invoice for m in claims[i]):
                continue
            as_freight = {p for m in claims[i] if m["key"] in freight and m.get("source") != "ai_second"
                          for p in m.get("pages") or []}
            bill = _bill_pages(f, as_freight)
            moved = {p for m in claims[i] if m["key"] in invoice for p in m.get("pages") or []} & bill
            if not moved:
                continue
            kept = []
            for m in claims[i]:
                if m["key"] in invoice:
                    m = {**m, "pages": [p for p in m.get("pages") or [] if p not in bill]}
                    if not m["pages"]:
                        continue
                kept.append(m)
            missing = sorted(moved - as_freight)
            if missing:
                own = next((m for m in kept if m["key"] in freight and m.get("source") != "ai_second"), None)
                if own is not None:
                    own["pages"] = sorted({*own["pages"], *missing})
                else:
                    kept.append({"key": freight[0], "pages": missing, "source": "signature",
                                 "evidence": "freight and forwarder's charges billed on the page"})
            claims[i] = kept
            logger.info("classify %s: page(s) %s bill freight - filed as freight, not as an invoice",
                        f.get("name"), sorted(moved))
        except Exception:  # noqa: BLE001 - a check, never a reason a file is not sorted
            logger.exception("classify: %s: freight bill not checked", f.get("name"))
