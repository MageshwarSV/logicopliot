"""Freight and miscellaneous charges belong on an import only when the invoice price leaves
them out - and the incoterm is what says so.

    EXW, FCA, FOB (and FAS)          price is ex-origin      -> take freight AND misc
    CIF                              price carries freight   -> take misc only
    CFR, CPT, CIP, DAP, DPU, DDP     price carries freight   -> take neither
    anything else, or nothing        unknown                 -> take both

The last line is deliberate, and it is the customer's own rule: an incoterm nobody has listed
here - a new one, or a term this template has never seen - is treated like EXW/FOB, so the
charges are read and shown rather than silently dropped. An operator deleting a number they
can see is a much smaller problem than one never being read at all.

CIF is the only term that takes one and not the other, confirmed with the customer: the price
already includes the carriage, but the other charges on the freight certificate are still
added to the assessable value.

IMPORTS ONLY (TemplateGroup.mode ends "Import"). An export declaration's freight is a
different question with different fields, and Sea Export has no misc charge at all.

## Why this cannot read the TOI field

`TOI` looks like the incoterm and is not. Its own tenant_format_prompt says "THIS FIELD IS A
MAPPED VALUE - do not return what the invoice printed, return what the declaration takes",
and it collapses eleven incoterms into the three the customs Nature of Contract allows:

    EXW, FCA, FAS, FOB -> FOB        CFR, CPT -> C&F        CIF, CIP, DAP, DPU, DDP -> CIF

So **the TOI field cannot tell CIF from DAP** - and those two are exactly the pair this rule
has to separate. The raw term is taken from the invoice's own text instead, with INCOTERM_RE,
the same closed set and the same exact-text search that the document-requirement rules already
treat as reliable (see jobs.py).

When the text does not settle it - several different terms printed, or none - the mapped TOI
is used as a fallback, and the CIF bucket is read as CIF: misc is taken. That direction is
chosen on purpose. Taking a charge that was not due overstates the value slightly; missing one
that was due is a short payment, and customs treats those very differently.
"""
import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# The same closed set jobs.py matches on, kept here so this module stands on its own.
INCOTERM_RE = re.compile(
    r"\b(EXWORKS?|EX-?WORKS?|EXW|FCA|FOB|FAS|CIF|CFR|C&F|CPT|CIP|DAP|DPU|DDP)\b",
    re.IGNORECASE,
)

#: incoterm -> (take the freight charge, take the miscellaneous charge)
CHARGES_BY_INCOTERM: dict[str, tuple[bool, bool]] = {
    "EXW": (True, True), "EXWORK": (True, True), "EXWORKS": (True, True),
    "EX-WORK": (True, True), "EX-WORKS": (True, True),
    "FCA": (True, True), "FOB": (True, True), "FAS": (True, True),
    "CIF": (False, True),
    "CFR": (False, False), "C&F": (False, False), "CPT": (False, False),
    "CIP": (False, False), "DAP": (False, False), "DPU": (False, False),
    "DDP": (False, False),
}
#: What the MAPPED TOI field can still tell us when the invoice text does not settle it.
#: "CIF" there covers CIF, CIP and every D term, so it is read as the CIF rule - see the
#: module docstring for why that direction rather than the other.
CHARGES_BY_TOI: dict[str, tuple[bool, bool]] = {
    "FOB": (True, True),
    "C&F": (False, False), "C & F": (False, False), "CNF": (False, False),
    "CIF": (False, True),
}
TAKE_BOTH = (True, True)

FREIGHT_LABELS = {"freight amount", "frt_amount", "freight_amount"}
FREIGHT_CURRENCY_LABELS = {"frt_currency", "freight_currency_code", "freight currency"}
MISC_LABELS = {"misc charge amount", "misc_charge_amount", "miscellaneous charge amount"}
MISC_CURRENCY_LABELS = {"misc_charge_currency", "misc charge currency"}
TOI_LABELS = {"toi", "terms of invoice", "terms_of_invoice", "incoterm", "incoterms"}


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().upper()


#: Words that, printed immediately before one of these codes, mean it is not a delivery term.
#: "Trade Mark: DDP" is a brand, and reading it as Delivered Duty Paid would strip the freight
#: and misc charges off a job that is owed them. Measured before adding: across 2,757 import
#: invoices and 2,553 incoterm tokens, this catches exactly ONE - and the genuine contexts are
#: "DELIVERY TERMS", "INCOTERMS", "TERMS OF DELIVERY", "PRICE TERM", "FREIGHT TERMS" or a bare
#: place name, none of which contain any of these.
NOT_A_TERM_CUES = ("TRADE MARK", "TRADEMARK", "BRAND", "MODEL")
#: How far back to look for one. Short on purpose: the cue has to be the token's OWN label.
CUE_WINDOW = 24


def incoterms_in(text: str) -> list[str]:
    """Every DISTINCT incoterm printed in this text, in the order they first appear.

    EX WORKS / EXWORKS / EX-WORKS all fold to EXW - they are one term written three ways, and
    an invoice printing two of them is not an invoice with two incoterms.

    A code labelled as a trade mark, brand or model is skipped - see NOT_A_TERM_CUES."""
    body = text or ""
    out: list[str] = []
    for m in INCOTERM_RE.finditer(body):
        before = " ".join(body[max(0, m.start() - CUE_WINDOW):m.start()].split()).upper()
        if any(cue in before for cue in NOT_A_TERM_CUES):
            continue
        token = m.group(0).upper().replace("-", "").replace(" ", "")
        if token.startswith("EXWORK"):
            token = "EXW"
        if token not in out:
            out.append(token)
    return out


def charges_for(incoterm: str) -> tuple[bool, bool]:
    """(take freight, take misc) for one incoterm. An unknown term takes both - see the
    module docstring."""
    return CHARGES_BY_INCOTERM.get(_norm(incoterm).replace("-", "").replace(" ", ""), TAKE_BOTH)


def decide(invoice_text: str, toi_value: str) -> tuple[bool, bool, str]:
    """(take freight, take misc, why) for this job.

    The invoice's own printed term decides when it prints exactly one. Several different terms
    on one invoice settle nothing - that is a document to read, not a rule to apply - so the
    mapped TOI answers instead, and failing that both charges are taken."""
    found = incoterms_in(invoice_text)
    if len(found) == 1:
        take_f, take_m = charges_for(found[0])
        return take_f, take_m, f"the invoice prints {found[0]}"
    toi = _norm(toi_value)
    if toi in CHARGES_BY_TOI:
        take_f, take_m = CHARGES_BY_TOI[toi]
        why = f"Terms of Invoice {toi}"
        if len(found) > 1:
            why = f"the invoice prints {', '.join(found)} - going by Terms of Invoice {toi}"
        return take_f, take_m, why
    if len(found) > 1:
        return TAKE_BOTH[0], TAKE_BOTH[1], f"the invoice prints {', '.join(found)} - no single term"
    return TAKE_BOTH[0], TAKE_BOTH[1], "no incoterm found"


def clear_charges_by_incoterm(db: Session, job) -> list[str]:
    """Empty the charge boxes the incoterm says do not belong on this import. Does not commit.

    Returns the labels emptied, for the log.

    Only ever empties what the DOCUMENTS read. A value an operator typed (corrected_value) is
    never touched - they are looking at the paperwork and this is not. The currency is emptied
    with its amount so the pair stays consistent: an amount with no currency, or the reverse,
    is a state no job reaches on its own, while both empty is exactly how the hundreds of
    jobs with no freight certificate already look.

    A completed job is never touched: it is the record of what was filed.
    """
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    if job is None or job.status == "completed":
        return []
    group = db.get(TemplateGroup, job.group_id)
    if group is None or not _norm(getattr(group, "mode", "")).endswith("IMPORT"):
        return []

    values = (db.query(JobFieldValue)
              .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all())
    buckets: dict[str, list] = {"freight": [], "freight_ccy": [], "misc": [], "misc_ccy": [], "toi": []}
    for fv in values:
        label = (fv.label_name or "").strip().lower()
        if label in FREIGHT_LABELS:
            buckets["freight"].append(fv)
        elif label in FREIGHT_CURRENCY_LABELS:
            buckets["freight_ccy"].append(fv)
        elif label in MISC_LABELS:
            buckets["misc"].append(fv)
        elif label in MISC_CURRENCY_LABELS:
            buckets["misc_ccy"].append(fv)
        elif label in TOI_LABELS:
            buckets["toi"].append(fv)
    if not buckets["freight"] and not buckets["misc"]:
        return []

    invoice_text = _invoice_text(db, job)
    toi_value = next((fv.value for fv in buckets["toi"] if (fv.value or "").strip()), "")
    take_freight, take_misc, why = decide(invoice_text, toi_value)

    emptied: list[str] = []
    drop = []
    if not take_freight:
        drop += buckets["freight"] + buckets["freight_ccy"]
    if not take_misc:
        drop += buckets["misc"] + buckets["misc_ccy"]
    for fv in drop:
        # Typed by hand - theirs, not ours.
        if (fv.corrected_value or "").strip():
            continue
        if not (fv.extracted_value or "").strip():
            continue
        fv.extracted_value = ""
        fv.corrected_value = None
        emptied.append(fv.label_name)
    if emptied:
        logger.info("job %s: %s emptied - %s, so %s not added",
                    getattr(job, "reference", job.id), ", ".join(sorted(set(emptied))), why,
                    " and ".join(x for x in (None if take_freight else "freight",
                                             None if take_misc else "misc charges") if x))
    return emptied


def _invoice_text(db: Session, job) -> str:
    """Every INVOICE document's text on this job, joined. The incoterm is printed on the
    invoice; a freight certificate names terms of its own that are not this shipment's."""
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    parts: list[str] = []
    rows = (db.query(JobDocument, TemplateDocument)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id).all())
    for jd, tdoc in rows:
        if "INVOICE" not in (tdoc.name or "").upper():
            continue
        blob = (jd.extracted_json or {}).get("text") if isinstance(jd.extracted_json, dict) else None
        if blob:
            parts.append(str(blob))
    return "\n".join(parts)
