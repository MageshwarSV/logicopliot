"""The ERP Branch a job is filed under, when the paperwork itself decides it.

A consignment that lands in a Free Trade Warehousing Zone is entered under the FTWZ branch,
not the plain city branch: the goods go into a bonded FTWZ unit and are cleared from there,
so filing them under "Chennai" files an in-bond movement as an ordinary home-consumption
import. The operator has been changing it by hand on every such job.

Two marks on the paperwork say a shipment is FTWZ, and EITHER is enough:

  1. the consignee's address names a free trade zone -
     "ADD:J.MATADEE FREE TRADE ZONE, UNIT NO SG12 01ST FLOOR, MANNUR VALARPURAM VILLAGE..."

  2. the consignee is a forwarder's account line -
     "4S LOGISTIC SOLUTIONS PVT LTD / A/C ASCENTRADE INDIA PRIVATE LIMITED"
     which is how 4S consigns to its OWN FTWZ unit on a customer's behalf. The customer's
     own registered address is somewhere else entirely, so rule 1 alone misses these: the
     extracted Consignee Address on MAA/AI/36158/26-27 reads "S.V. Chathiram Main Road,
     Karanai Village, Tiruvallur" while the air waybill plainly says J.Matadee FTWZ.

Both are read off the documents' OWN TEXT rather than the extracted consignee fields, for
that same reason - extraction resolves the consignee to the party, and the party's address is
not where the goods went.

Nothing here is tied to a template or a customer. The branch is only ever set to a value the
field's own option list already offers (CustomField.fixed_options), so a template whose ERP
Branch has no FTWZ option is left exactly as it was, and the wording of the option is the
template's to choose - "Chennai FTWZ" today.
"""
from __future__ import annotations

import re
from typing import Any

#: An option counts as the FTWZ one when its name carries this word. Matched on the option
#: rather than written out here, so renaming it in the template needs no code change.
FTWZ_MARK = "ftwz"

#: "FREE TRADE ZONE", "FREE TRADE WAREHOUSING ZONE", and the same with odd OCR spacing.
_FREE_TRADE_ZONE = re.compile(r"free\s*trade\s*(?:ware\s*housing\s*)?zone", re.I)

#: "4S LOGISTIC SOLUTIONS PVT LTD ... A/C <customer>". The name is printed "4S LOGISTIC
#: SOLUTIONS" and "4S Logistic solutions Pvt Ltd" on the two documents of one job, and the
#: A/C can sit on the next line, so the gap is allowed to span a newline but is kept short
#: enough that an unrelated "A/C" further down the page cannot reach back to it.
_FORWARDER_ACCOUNT = re.compile(
    r"4\s*s\s+logistic\s*solutions?[^\n]{0,60}(?:\n[^\n]{0,20})?\s*\ba\s*/\s*c\b", re.I)


def ftwz_reason(doc_text: str | None) -> str | None:
    """Why this job is an FTWZ one, in plain words - or None when it is not.

    Returned rather than a bare True so the reason can be logged and shown: an operator who
    sees the branch already changed should be able to find out what changed it.
    """
    text = doc_text or ""
    if not text.strip():
        return None
    if _FORWARDER_ACCOUNT.search(text):
        return "the consignee is a 4S Logistics A/C line"
    if _FREE_TRADE_ZONE.search(text):
        return "the consignee address names a free trade zone"
    return None


def ftwz_option(options: Any) -> str | None:
    """The field's own FTWZ option, exactly as the template spells it."""
    if not isinstance(options, (list, tuple)):
        return None
    for option in options:
        if isinstance(option, str) and FTWZ_MARK in option.casefold():
            return option
    return None


def branch_for(custom_field, doc_text: str | None) -> tuple[str, str] | None:
    """(option, reason) when this field's value should become the FTWZ branch, else None.

    Returns None - changing nothing - for every field that has no FTWZ option to offer, which
    is every field but the ERP Branch dropdown.
    """
    option = ftwz_option(getattr(custom_field, "fixed_options", None))
    if not option:
        return None
    reason = ftwz_reason(doc_text)
    return (option, reason) if reason else None
